import logging
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path

from fastapi import UploadFile

from app.core.config import Settings
from app.db.models import DocumentRecord
from app.rag.chunking import DocumentChunker
from app.rag.document_parser import MultimodalDocumentParser
from app.rag.vector_store import ChromaVectorStore
from app.schemas.ingestion import (
    DocumentDeleteResponse,
    DocumentFileSummary,
    DocumentListResponse,
    FileIngestionResult,
    UploadResponse,
)
from app.services.document_repository import DocumentRepository
from app.services.object_storage import ObjectStorageService

logger = logging.getLogger(__name__)


class IngestionService:
    def __init__(
        self,
        settings: Settings,
        vector_store: ChromaVectorStore,
        object_storage: ObjectStorageService,
        repository_factory,
    ) -> None:
        self.settings = settings
        self.vector_store = vector_store
        self.object_storage = object_storage
        self.repository_factory = repository_factory
        self.parser = MultimodalDocumentParser(settings)
        self.chunker = DocumentChunker(settings)

    @staticmethod
    def _encode_groups(raw: str) -> str:
        """Convert comma-separated group list to |group1|group2| sentinel format."""
        stripped = (raw or "").strip()
        if not stripped or stripped == "*":
            return "*"
        groups = [g.strip() for g in stripped.split(",") if g.strip()]
        if not groups or "*" in groups:
            return "*"
        return "|" + "|".join(groups) + "|"

    async def ingest_upload_files(
        self, files: list[UploadFile], department: str = "general", allowed_groups: str = "*"
    ) -> UploadResponse:
        """Upload files to MinIO and mark as queued.

        Actual parsing/embedding/indexing is performed asynchronously by the
        ingestion worker after MinIO fires a webhook event.
        department maps to the target MinIO bucket:
            "hr" -> "hr-documents", "general" -> "rag-documents", etc.
        """
        from app.connectors.minio_connector import department_to_bucket

        results: list[FileIngestionResult] = []
        target_bucket = department_to_bucket(department)
        encoded_groups = self._encode_groups(allowed_groups)

        for upload in files:
            original_name = Path(upload.filename or "uploaded_file").name
            object_key = self._build_object_key(original_name)
            local_path = self._persist_upload(upload, object_key)
            content_type = upload.content_type
            size_bytes = local_path.stat().st_size

            with self.repository_factory() as session:
                repository = DocumentRepository(session)
                record = repository.create_document(
                    file_name=original_name,
                    object_key=object_key,
                    content_type=content_type,
                    size_bytes=size_bytes,
                    is_synthetic=False,
                    minio_bucket=target_bucket,
                    department=department,
                    allowed_groups=encoded_groups,
                )
                try:
                    # Upload to the department bucket — MinIO webhook fires automatically
                    self.object_storage.upload_path(
                        local_path=local_path,
                        object_key=object_key,
                        content_type=content_type,
                        bucket=target_bucket,
                        allowed_groups=encoded_groups,
                    )
                    repository.mark_queued(record.id)
                    result = FileIngestionResult(
                        document_id=record.id,
                        file_name=original_name,
                        status="queued",
                        parsed_documents=0,
                        chunked_documents=0,
                        message=f"Queued for ingestion — bucket: {target_bucket}",
                    )
                    logger.info(
                        "Upload queued: file=%s document_id=%s bucket=%s",
                        original_name, record.id, target_bucket,
                    )
                except Exception as exc:
                    repository.mark_failed(record.id, str(exc))
                    logger.exception("Upload failed: file=%s document_id=%s", original_name, record.id)
                    result = FileIngestionResult(
                        document_id=record.id,
                        file_name=original_name,
                        status="failed",
                        parsed_documents=0,
                        chunked_documents=0,
                        message=str(exc),
                    )
                finally:
                    self._safe_unlink(local_path)

            results.append(result)

        return UploadResponse(status="queued", files=results, total_chunks_added=0)

    def ingest_file_paths(self, file_paths: list[Path], *, is_synthetic: bool = False) -> UploadResponse:
        results: list[FileIngestionResult] = []
        total_chunks = 0

        for file_path in file_paths:
            with self.repository_factory() as session:
                repository = DocumentRepository(session)
                object_key = self._build_object_key(
                    file_path.name,
                    prefix="synthetic" if is_synthetic else "documents",
                )
                record = repository.create_document(
                    file_name=file_path.name,
                    object_key=object_key,
                    content_type=None,
                    size_bytes=file_path.stat().st_size,
                    is_synthetic=is_synthetic,
                )
                try:
                    self.object_storage.upload_path(local_path=file_path, object_key=object_key)
                    result = self._index_document(record=record, file_path=file_path, repository=repository)
                except Exception as exc:
                    repository.mark_failed(record.id, str(exc))
                    logger.exception("Failed to ingest file=%s document_id=%s", file_path.name, record.id)
                    result = FileIngestionResult(
                        document_id=record.id,
                        file_name=file_path.name,
                        status="failed",
                        parsed_documents=0,
                        chunked_documents=0,
                        message=str(exc),
                    )

            total_chunks += result.chunked_documents
            results.append(result)

        return UploadResponse(status="success", files=results, total_chunks_added=total_chunks)

    def list_documents(self) -> DocumentListResponse:
        with self.repository_factory() as session:
            repository = DocumentRepository(session)
            records = repository.list_documents()
        return DocumentListResponse(documents=[self._record_to_summary(record) for record in records])

    def delete_document(self, document_id: str) -> DocumentDeleteResponse:
        with self.repository_factory() as session:
            repository = DocumentRepository(session)
            record = repository.get_document(document_id)
            if record is None or record.status == "deleted":
                raise KeyError(f"Document not found: {document_id}")

            # Resolve the correct collection — chunks live in {department}_docs,
            # not the default enterprise_rag_docs store.
            department = record.department or "general"
            if department != "general":
                target_store = ChromaVectorStore(self.settings, collection_name=f"{department}_docs")
            else:
                target_store = self.vector_store

            deleted_chunks = target_store.delete_by_document_id(document_id)
            logger.info(
                "Deleted %s chunks for document_id=%s from collection=%s",
                deleted_chunks, document_id, target_store.collection_name,
            )
            try:
                self.object_storage.delete_object(
                    object_key=record.object_key,
                    bucket=record.minio_bucket or None,
                )
            except Exception:
                logger.exception("Object delete failed for object_key=%s", record.object_key)

            repository.mark_deleted(document_id)

        return DocumentDeleteResponse(
            document_id=document_id,
            file_name=record.file_name,
            deleted_chunks=deleted_chunks,
            status="deleted",
        )

    def download_document_bytes(self, document_id: str) -> tuple[DocumentRecord, bytes]:
        with self.repository_factory() as session:
            repository = DocumentRepository(session)
            record = repository.get_document(document_id)
            if record is None or record.status == "deleted":
                raise KeyError(f"Document not found: {document_id}")
        payload = self.object_storage.download_bytes(object_key=record.object_key)
        return record, payload

    def _index_document(
        self,
        *,
        record: DocumentRecord,
        file_path: Path,
        repository: DocumentRepository,
    ) -> FileIngestionResult:
        try:
            logger.info(
                "Ingestion started: file=%s document_id=%s object_key=%s",
                file_path.name,
                record.id,
                record.object_key,
            )
            docs = self.parser.parse_file(file_path)
            allowed_groups = record.allowed_groups or "*"
            for doc in docs:
                doc.metadata["document_id"] = record.id
                doc.metadata["object_key"] = record.object_key
                doc.metadata["source"] = record.file_name
                doc.metadata["source_path"] = record.object_key
                doc.metadata["allowed_groups"] = allowed_groups
            logger.info(
                "Parsing completed: file=%s document_id=%s parsed_documents=%s",
                file_path.name,
                record.id,
                len(docs),
            )
            chunked = self.chunker.chunk_documents(docs)
            added = self.vector_store.add_documents(chunked)
            repository.mark_indexed(record.id, len(docs), added)
            logger.info(
                "Ingestion completed: file=%s document_id=%s indexed_chunks=%s",
                file_path.name,
                record.id,
                added,
            )

            return FileIngestionResult(
                document_id=record.id,
                file_name=record.file_name,
                status="indexed",
                parsed_documents=len(docs),
                chunked_documents=added,
                message=f"Indexed {added} chunks.",
            )
        except Exception as exc:
            logger.exception("Failed to ingest file %s", file_path.name)
            repository.mark_failed(record.id, str(exc))
            return FileIngestionResult(
                document_id=record.id,
                file_name=record.file_name,
                status="failed",
                parsed_documents=0,
                chunked_documents=0,
                message=str(exc),
            )

    def _persist_upload(self, upload: UploadFile, object_key: str) -> Path:
        destination = self.settings.upload_dir / object_key.replace("/", "_")
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("wb") as target:
            shutil.copyfileobj(upload.file, target)
        return destination

    def _build_object_key(self, file_name: str, prefix: str = "documents") -> str:
        cleaned = Path(file_name).name.replace(" ", "_")
        timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
        token = uuid.uuid4().hex
        return f"{prefix}/{timestamp}_{token}_{cleaned}"

    @staticmethod
    def _safe_unlink(path: Path) -> None:
        try:
            if path.exists():
                path.unlink()
        except Exception:
            logger.exception("Could not clean up temp file: %s", path)

    @staticmethod
    def _record_to_summary(record: DocumentRecord) -> DocumentFileSummary:
        return DocumentFileSummary(
            document_id=record.id,
            file_name=record.file_name,
            content_type=record.content_type,
            size_bytes=record.size_bytes,
            status=record.status,
            is_synthetic=record.is_synthetic,
            parsed_documents=record.parsed_documents,
            chunked_documents=record.chunked_documents,
            allowed_groups=record.allowed_groups or "*",
            created_at=record.created_at,
            indexed_at=record.indexed_at,
        )
