"""MinIO webhook handler — receives bucket event notifications and publishes
DocumentEvents to RabbitMQ.

MinIO calls POST /api/v1/sync/minio whenever a file is PUT or DELETE'd
in any configured bucket. This handler:
  1. Parses the event payload
  2. Looks up (or creates) the DocumentRecord in PostgreSQL
  3. Publishes a DocumentEvent to the appropriate RabbitMQ priority queue
  4. Returns 200 quickly — actual ingestion happens in the worker

MinIO retries delivery if this endpoint returns 4xx/5xx, so we return 503
if RabbitMQ is temporarily unavailable rather than silently dropping events.
"""

from __future__ import annotations

import logging
from pathlib import Path
from urllib.parse import unquote_plus

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from app.connectors.base import DocumentEvent
from app.connectors.minio_connector import bucket_to_department
from app.db.session import get_db_session
from app.queue.publisher import publish_ingestion_event
from app.services.document_repository import DocumentRepository
from app.services.object_storage import ObjectStorageService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/sync", tags=["sync"])


# ── Pydantic models for MinIO webhook payload ──────────────────────────────

class MinIOBucket(BaseModel):
    name: str


class MinIOObject(BaseModel):
    key: str
    size: int = 0
    contentType: str = "application/octet-stream"
    eTag: str = ""


class MinIOS3(BaseModel):
    bucket: MinIOBucket
    object: MinIOObject


class MinIORecord(BaseModel):
    eventName: str
    s3: MinIOS3


class MinIOWebhookPayload(BaseModel):
    EventName: str = ""
    Records: list[MinIORecord] = []


# ── Dependency — RabbitMQ exchange from app state ──────────────────────────

def get_exchange(request: Request):
    exchange = getattr(request.app.state, "rabbitmq_exchange", None)
    if exchange is None:
        logger.error(
            "[sync/webhook] RabbitMQ exchange is None — backend did not connect at startup. "
            "Check RABBITMQ_URL credentials and that RabbitMQ is healthy."
        )
        raise HTTPException(status_code=503, detail="Message queue unavailable — MinIO will retry.")
    return exchange


def get_object_storage(request: Request) -> ObjectStorageService:
    storage = getattr(request.app.state, "object_storage", None)
    if storage is None:
        from app.api.deps import get_object_storage as _get
        storage = _get()
    return storage


# ── Webhook endpoint ───────────────────────────────────────────────────────

@router.post("/minio", status_code=200)
async def minio_webhook(
    payload: MinIOWebhookPayload,
    exchange=Depends(get_exchange),
    object_storage: ObjectStorageService = Depends(get_object_storage),
) -> dict:
    logger.info(
        "[sync/webhook] Received MinIO notification: EventName=%s records=%s",
        payload.EventName, len(payload.Records),
    )

    if not payload.Records:
        logger.warning("[sync/webhook] Payload has no Records — nothing to process")
        return {"published": 0}

    published = 0

    for idx, record in enumerate(payload.Records):
        event_name = record.eventName
        bucket = record.s3.bucket.name
        # MinIO URL-encodes object keys — decode before DB lookup
        raw_key = unquote_plus(record.s3.object.key)
        size = record.s3.object.size
        content_type = record.s3.object.contentType
        department = bucket_to_department(bucket)
        event_type = "delete" if "ObjectRemoved" in event_name else "create"

        logger.info(
            "[sync/webhook] Record[%s]: event=%s bucket=%s key=%s size=%s content_type=%s department=%s",
            idx, event_name, bucket, raw_key, size, content_type, department,
        )

        with get_db_session() as session:
            repo = DocumentRepository(session)
            doc = repo.get_by_bucket_and_key(bucket, raw_key)

            if doc is None:
                logger.info(
                    "[sync/webhook] No DB record for bucket=%s key=%s — treating as auto-sync",
                    bucket, raw_key,
                )
                if event_type == "delete":
                    logger.info(
                        "[sync/webhook] Delete event for untracked object — skipping: %s/%s",
                        bucket, raw_key,
                    )
                    continue
                # Auto-synced file — read allowed_groups from MinIO object metadata
                try:
                    allowed_groups = object_storage.get_allowed_groups(
                        object_key=raw_key, bucket=bucket
                    )
                except Exception:
                    logger.exception(
                        "[sync/webhook] Could not read allowed_groups from MinIO for %s/%s — defaulting to '*'",
                        bucket, raw_key,
                    )
                    allowed_groups = "*"
                doc = repo.create_document(
                    file_name=Path(raw_key).name,
                    object_key=raw_key,
                    content_type=content_type,
                    size_bytes=size,
                    is_synthetic=False,
                    minio_bucket=bucket,
                    department=department,
                    allowed_groups=allowed_groups,
                )
                logger.info(
                    "[sync/webhook] Auto-sync: created document_id=%s bucket=%s key=%s allowed_groups=%s",
                    doc.id, bucket, raw_key, allowed_groups,
                )
            else:
                logger.info(
                    "[sync/webhook] Found existing document_id=%s status=%s for %s/%s",
                    doc.id, doc.status, bucket, raw_key,
                )

            repo.mark_queued(doc.id)
            document_id = doc.id

        # Documents uploaded via the API already have a DB record → high priority.
        # Auto-synced files (no prior record) → normal priority.
        priority = "high" if doc.status != "uploaded" else "normal"

        logger.info(
            "[sync/webhook] Publishing event: document_id=%s event_type=%s priority=%s",
            document_id, event_type, priority,
        )

        event = DocumentEvent(
            document_id=document_id,
            bucket=bucket,
            object_key=raw_key,
            department=department,
            source_system="minio",
            event_type=event_type,
            content_type=content_type,
            size_bytes=size,
            source_url=f"minio://{bucket}/{raw_key}",
            priority=priority,
        )

        try:
            await publish_ingestion_event(exchange, event)
            published += 1
            logger.info(
                "[sync/webhook] Published successfully: document_id=%s (total_published=%s)",
                document_id, published,
            )
        except Exception:
            logger.exception(
                "[sync/webhook] FAILED to publish event for document_id=%s — MinIO will retry",
                document_id,
            )
            raise HTTPException(status_code=503, detail="Failed to publish event — MinIO will retry.")

    logger.info("[sync/webhook] Done: published=%s/%s records", published, len(payload.Records))
    return {"published": published}
