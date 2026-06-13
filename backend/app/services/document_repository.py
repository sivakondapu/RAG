from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import DocumentRecord


class DocumentRepository:
    """Data-access layer for the 'documents' PostgreSQL table.

    All create/read/update operations on DocumentRecord rows go through this
    class.  No raw SQL or ORM queries should appear in routes or services —
    only calls to these methods.

    The repository pattern keeps database logic in one place, making it easy
    to swap the storage backend (e.g. move to async SQLAlchemy) without
    touching business logic.
    """

    def __init__(self, session: Session) -> None:
        """Accept an injected SQLAlchemy session.

        The session is managed by the caller (usually a context manager in the
        service layer), so this class never commits on its own during __init__.
        """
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
        """Register a new document in the database with status='uploaded'.

        Called immediately after a file is received (either from the upload
        API or from a MinIO webhook).  The document starts in 'uploaded' state
        and transitions to 'queued' once the ingestion message is published.

        Args:
            file_name: Original file name shown in the UI (e.g. 'HR-Policy.pdf').
            object_key: MinIO object path (e.g. 'hr/20241201T120000_abc_HR-Policy.pdf').
            content_type: MIME type from the HTTP upload (may be None for webhook events).
            size_bytes: File size used for UI display.
            is_synthetic: True for demo/seed data created by scripts.
            minio_bucket: Which MinIO bucket holds the file (e.g. 'hr-documents').
            department: Department code used for collection routing (e.g. 'hr').
            allowed_groups: Pipe-delimited access control string ('*' = all users).

        Returns:
            The newly created and committed DocumentRecord with a generated UUID id.
        """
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
        """Transition a document to status='indexed' after successful embedding.

        Called by the ingestion worker after it has parsed the file, created
        chunks, and added them to ChromaDB.  Also records how many sub-documents
        were extracted (e.g. PDF pages) and how many chunks were indexed.

        Returns None if the document_id doesn't exist in the database.
        """
        record = self.get_document(document_id)
        if record is None:
            return None
        record.status = "indexed"
        record.parsed_documents = parsed_documents
        record.chunked_documents = chunked_documents
        record.error_message = None          # clear any previous error
        record.indexed_at = datetime.now(timezone.utc)
        self.session.commit()
        self.session.refresh(record)
        return record

    def mark_failed(self, document_id: str, error_message: str) -> DocumentRecord | None:
        """Transition a document to status='failed' with the error message.

        Called when parsing, embedding, or MinIO upload raises an exception.
        The error_message is shown in the admin UI so the operator knows what
        went wrong without digging through logs.

        Returns None if the document_id doesn't exist.
        """
        record = self.get_document(document_id)
        if record is None:
            return None
        record.status = "failed"
        record.error_message = error_message
        self.session.commit()
        self.session.refresh(record)
        return record

    def mark_deleted(self, document_id: str) -> DocumentRecord | None:
        """Soft-delete a document by setting status='deleted'.

        The row is kept in the database for audit trail purposes.  Actual
        deletion of chunks from ChromaDB and the file from MinIO is handled
        by the caller (IngestionService.delete_document) before calling this.

        Returns None if the document_id doesn't exist.
        """
        record = self.get_document(document_id)
        if record is None:
            return None
        record.status = "deleted"
        self.session.commit()
        self.session.refresh(record)
        return record

    def update_allowed_groups(self, document_id: str, allowed_groups: str) -> None:
        """Update the access-control groups for an already-indexed document.

        Used by admins to change who can see a document without re-indexing.
        Note: this only updates the PostgreSQL record — the ChromaDB metadata
        for existing chunks is NOT updated here.  A re-index is needed to
        propagate access changes to the vector store.
        """
        record = self.get_document(document_id)
        if record is not None:
            record.allowed_groups = allowed_groups
            self.session.commit()

    def mark_queued(self, document_id: str) -> DocumentRecord | None:
        """Transition a document to status='queued' when the worker dequeues it.

        This is the second step of the upload flow: 'uploaded' → 'queued'.
        It signals that the ingestion worker has picked up this document from
        RabbitMQ and is actively parsing/embedding it.

        Documents stuck in 'queued' for more than ~10 minutes indicate a
        crashed worker and should be retried manually.

        Returns None if the document_id doesn't exist.
        """
        record = self.get_document(document_id)
        if record is None:
            return None
        record.status = "queued"
        self.session.commit()
        self.session.refresh(record)
        return record

    def get_document(self, document_id: str) -> DocumentRecord | None:
        """Fetch a single document by its UUID primary key.

        Returns None (not an exception) if not found, so callers can handle
        missing documents gracefully (e.g. webhook dedup check).
        """
        statement = select(DocumentRecord).where(DocumentRecord.id == document_id)
        return self.session.scalar(statement)

    def get_by_bucket_and_key(self, bucket: str, key: str) -> DocumentRecord | None:
        """Look up a document by its MinIO bucket + object key combination.

        Used by the MinIO webhook handler to detect duplicate webhook events:
        if a record already exists for this (bucket, key) pair, the webhook
        is a re-delivery and should be skipped.

        Returns None if no matching record exists.
        """
        statement = select(DocumentRecord).where(
            DocumentRecord.minio_bucket == bucket,
            DocumentRecord.object_key == key,
        )
        return self.session.scalar(statement)

    def list_documents(self, include_deleted: bool = False) -> list[DocumentRecord]:
        """Return all documents sorted newest-first.

        By default excludes soft-deleted records so the UI only shows active
        documents.  Pass include_deleted=True for admin audit views.
        """
        statement = select(DocumentRecord).order_by(DocumentRecord.created_at.desc())
        if not include_deleted:
            statement = statement.where(DocumentRecord.status != "deleted")
        rows = self.session.scalars(statement)
        return list(rows)
