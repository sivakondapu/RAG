from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import DocumentRecord


class DocumentRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create_document(
        self,
        *,
        file_name: str,
        object_key: str,
        content_type: str | None,
        size_bytes: int,
        is_synthetic: bool,
        minio_bucket: str | None = None,
        department: str | None = None,
        allowed_groups: str = "*",
    ) -> DocumentRecord:
        record = DocumentRecord(
            file_name=file_name,
            object_key=object_key,
            content_type=content_type,
            size_bytes=size_bytes,
            is_synthetic=is_synthetic,
            minio_bucket=minio_bucket,
            department=department,
            allowed_groups=allowed_groups,
            status="uploaded",
        )
        self.session.add(record)
        self.session.commit()
        self.session.refresh(record)
        return record

    def mark_indexed(self, document_id: str, parsed_documents: int, chunked_documents: int) -> DocumentRecord | None:
        record = self.get_document(document_id)
        if record is None:
            return None
        record.status = "indexed"
        record.parsed_documents = parsed_documents
        record.chunked_documents = chunked_documents
        record.error_message = None
        record.indexed_at = datetime.now(timezone.utc)
        self.session.commit()
        self.session.refresh(record)
        return record

    def mark_failed(self, document_id: str, error_message: str) -> DocumentRecord | None:
        record = self.get_document(document_id)
        if record is None:
            return None
        record.status = "failed"
        record.error_message = error_message
        self.session.commit()
        self.session.refresh(record)
        return record

    def mark_deleted(self, document_id: str) -> DocumentRecord | None:
        record = self.get_document(document_id)
        if record is None:
            return None
        record.status = "deleted"
        self.session.commit()
        self.session.refresh(record)
        return record

    def update_allowed_groups(self, document_id: str, allowed_groups: str) -> None:
        record = self.get_document(document_id)
        if record is not None:
            record.allowed_groups = allowed_groups
            self.session.commit()

    def mark_queued(self, document_id: str) -> DocumentRecord | None:
        record = self.get_document(document_id)
        if record is None:
            return None
        record.status = "queued"
        self.session.commit()
        self.session.refresh(record)
        return record

    def get_document(self, document_id: str) -> DocumentRecord | None:
        statement = select(DocumentRecord).where(DocumentRecord.id == document_id)
        return self.session.scalar(statement)

    def get_by_bucket_and_key(self, bucket: str, key: str) -> DocumentRecord | None:
        statement = select(DocumentRecord).where(
            DocumentRecord.minio_bucket == bucket,
            DocumentRecord.object_key == key,
        )
        return self.session.scalar(statement)

    def list_documents(self, include_deleted: bool = False) -> list[DocumentRecord]:
        statement = select(DocumentRecord).order_by(DocumentRecord.created_at.desc())
        if not include_deleted:
            statement = statement.where(DocumentRecord.status != "deleted")
        rows = self.session.scalars(statement)
        return list(rows)
