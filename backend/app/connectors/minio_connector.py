from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import AsyncIterator
from urllib.parse import urlparse

from app.connectors.base import BaseConnector, DocumentEvent
from app.core.config import get_settings

logger = logging.getLogger(__name__)

DEPT_BUCKET_MAP: dict[str, str] = {
    "hr": "hr-documents",
    "finance": "finance-documents",
    "legal": "legal-documents",
    "it": "it-documents",
    "compliance": "compliance-documents",
    "travel": "travel-documents",
    "procurement": "procurement-documents",
    "admin": "admin-documents",
    "general": "rag-documents",
}


def bucket_to_department(bucket: str) -> str:
    """Derive department name from MinIO bucket name.

    "hr-documents"  -> "hr"
    "rag-documents" -> "general"
    """
    if bucket == "rag-documents":
        return "general"
    return bucket.replace("-documents", "")


def department_to_bucket(department: str) -> str:
    """Return the MinIO bucket name for a given department."""
    return DEPT_BUCKET_MAP.get(department, "rag-documents")


class MinIOConnector(BaseConnector):
    """Pull-based connector for a single MinIO bucket.

    Used for full-sync and incremental polling.
    Real-time events come via MinIO webhook (push path) — this class
    handles the pull/catch-up path only.
    """

    source_system = "minio"

    def __init__(self, department: str, bucket: str) -> None:
        from minio import Minio

        self.department = department
        self.bucket = bucket
        settings = get_settings()
        parsed = urlparse(settings.minio_endpoint or "")
        endpoint = parsed.netloc if parsed.scheme in {"http", "https"} else settings.minio_endpoint or ""
        secure = parsed.scheme == "https"
        if settings.minio_secure is not None:
            secure = settings.minio_secure
        self.client = Minio(
            endpoint=endpoint,
            access_key=settings.minio_access_key or "",
            secret_key=settings.minio_secret_key or "",
            secure=secure,
        )

    async def get_changes(self, since: datetime | None = None) -> AsyncIterator[DocumentEvent]:
        try:
            objects = self.client.list_objects(self.bucket, recursive=True)
            for obj in objects:
                if since and obj.last_modified and obj.last_modified.replace(tzinfo=timezone.utc) <= since:
                    continue
                yield DocumentEvent(
                    document_id="",  # filled in by webhook handler / worker
                    bucket=self.bucket,
                    object_key=obj.object_name,
                    department=self.department,
                    source_system=self.source_system,
                    event_type="create",
                    content_type=obj.content_type or "application/octet-stream",
                    size_bytes=obj.size or 0,
                    source_url=f"minio://{self.bucket}/{obj.object_name}",
                )
        except Exception:
            logger.exception("MinIOConnector.get_changes failed: bucket=%s", self.bucket)
