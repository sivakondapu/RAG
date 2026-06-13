import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class DocumentRecord(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    file_name: Mapped[str] = mapped_column(String(255), index=True)
    object_key: Mapped[str] = mapped_column(String(512), unique=True, index=True)
    content_type: Mapped[str | None] = mapped_column(String(255), nullable=True)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(32), default="uploaded", index=True)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    parsed_documents: Mapped[int] = mapped_column(Integer, default=0)
    chunked_documents: Mapped[int] = mapped_column(Integer, default=0)
    minio_bucket: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    department: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    allowed_groups: Mapped[str] = mapped_column(String(512), nullable=False, default="*")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class QueryAuditLog(Base):
    __tablename__ = "query_audit_log"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)

    # Who
    user_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    user_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    user_groups: Mapped[str] = mapped_column(Text, default="[]")   # JSON list e.g. '["hr","finance"]'
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)

    # What
    question: Mapped[str] = mapped_column(Text, nullable=False)
    collection: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # Retrieval
    chunks_count: Mapped[int] = mapped_column(Integer, default=0)
    document_sources: Mapped[str] = mapped_column(Text, default="[]")  # JSON list of unique source filenames

    # Permission
    permission_denied: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    permission_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Response
    llm_mode: Mapped[str | None] = mapped_column(String(100), nullable=True)
    answer_length: Mapped[int] = mapped_column(Integer, default=0)
    duration_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
