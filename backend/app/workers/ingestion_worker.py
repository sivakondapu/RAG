"""Standalone ingestion worker — consumes DocumentEvents from RabbitMQ,
fetches files from MinIO, and indexes them into the correct ChromaDB collection.

Run:
    python -m app.workers.ingestion_worker

The worker handles:
  - create / update  → download from MinIO → parse → chunk → embed → upsert to {dept}_docs
  - delete           → remove chunks from {dept}_docs, mark DB record deleted
"""

from __future__ import annotations

import asyncio
import logging
import tempfile
from pathlib import Path
from urllib.parse import urlparse

import aio_pika
from minio import Minio

from app.connectors.base import DocumentEvent
from app.connectors.minio_connector import bucket_to_department
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import get_db_session, init_db
from app.queue.topology import declare_topology, PRIORITY_QUEUES
from app.rag.chunking import DocumentChunker
from app.rag.document_parser import MultimodalDocumentParser
from app.rag.vector_store import ChromaVectorStore
from app.services.document_repository import DocumentRepository

logger = logging.getLogger(__name__)

# Cache of ChromaVectorStore per collection name — created once, reused
_store_cache: dict[str, ChromaVectorStore] = {}


def get_dept_store(department: str) -> ChromaVectorStore:
    settings = get_settings()
    collection = f"{department}_docs" if department != "general" else settings.chroma_collection_name
    if collection not in _store_cache:
        _store_cache[collection] = ChromaVectorStore(settings, collection_name=collection)
        logger.info("ChromaVectorStore initialised: collection=%s", collection)
    return _store_cache[collection]


def build_minio_client() -> Minio:
    settings = get_settings()
    parsed = urlparse(settings.minio_endpoint or "")
    endpoint = parsed.netloc if parsed.scheme in {"http", "https"} else settings.minio_endpoint or ""
    secure = parsed.scheme == "https"
    if settings.minio_secure is not None:
        secure = settings.minio_secure
    return Minio(
        endpoint=endpoint,
        access_key=settings.minio_access_key or "",
        secret_key=settings.minio_secret_key or "",
        secure=secure,
    )


async def process_event(event: DocumentEvent, minio: Minio, parser: MultimodalDocumentParser, chunker: DocumentChunker) -> None:
    department = event.department or bucket_to_department(event.bucket)
    store = get_dept_store(department)

    logger.info(
        "[worker] Processing event: document_id=%s event_type=%s bucket=%s key=%s department=%s collection=%s",
        event.document_id, event.event_type, event.bucket, event.object_key, department, store.collection_name,
    )

    if event.event_type == "delete":
        logger.info("[worker] DELETE: removing chunks for document_id=%s from collection=%s", event.document_id, store.collection_name)
        deleted = store.delete_by_document_id(event.document_id)
        logger.info("[worker] DELETE: removed %s chunks for document_id=%s", deleted, event.document_id)
        with get_db_session() as session:
            DocumentRepository(session).mark_deleted(event.document_id)
        logger.info("[worker] DELETE: marked document_id=%s as deleted in DB", event.document_id)
        return

    # ── Stage 1: Download from MinIO ────────────────────────────────────────
    suffix = Path(event.object_key).suffix or ".bin"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp_path = Path(tmp.name)

    try:
        logger.info(
            "[worker] Stage 1/4 DOWNLOAD: bucket=%s key=%s → %s",
            event.bucket, event.object_key, tmp_path,
        )
        minio.fget_object(event.bucket, event.object_key, str(tmp_path))
        file_size = tmp_path.stat().st_size
        logger.info("[worker] Stage 1/4 DOWNLOAD complete: local_path=%s size=%s bytes", tmp_path, file_size)

        # Read allowed_groups from object metadata
        try:
            stat = minio.stat_object(event.bucket, event.object_key)
            meta = stat.metadata or {}
            allowed_groups = (
                meta.get("x-amz-meta-allowed-groups")
                or meta.get("X-Amz-Meta-Allowed-Groups")
                or "*"
            )
            logger.info("[worker] Object metadata: allowed_groups=%s all_meta_keys=%s", allowed_groups, list(meta.keys()))
        except Exception:
            logger.warning(
                "[worker] Could not read object metadata for %s/%s — defaulting allowed_groups='*'",
                event.bucket, event.object_key,
            )
            allowed_groups = "*"

        with get_db_session() as session:
            DocumentRepository(session).update_allowed_groups(event.document_id, allowed_groups)

        # ── Stage 2: Parse ────────────────────────────────────────────────
        logger.info("[worker] Stage 2/4 PARSE: file=%s", tmp_path.name)
        docs = parser.parse_file(tmp_path)
        logger.info("[worker] Stage 2/4 PARSE complete: parsed=%s document(s)", len(docs))

        for doc in docs:
            doc.metadata.update({
                "document_id": event.document_id,
                "object_key": event.object_key,
                "source": Path(event.object_key).name,
                "source_path": event.object_key,
                "department": department,
                "source_system": event.source_system,
                "minio_bucket": event.bucket,
                "allowed_groups": allowed_groups,
            })

        # ── Stage 3: Chunk ────────────────────────────────────────────────
        logger.info("[worker] Stage 3/4 CHUNK: input_docs=%s", len(docs))
        chunks = chunker.chunk_documents(docs)
        logger.info("[worker] Stage 3/4 CHUNK complete: chunks=%s", len(chunks))

        # Remove stale chunks before upserting (handles re-uploads)
        logger.info("[worker] Removing stale chunks for document_id=%s from collection=%s", event.document_id, store.collection_name)
        store.delete_by_document_id(event.document_id)

        # ── Stage 4: Embed + index into ChromaDB ─────────────────────────
        logger.info("[worker] Stage 4/4 EMBED+INDEX: chunks=%s → collection=%s", len(chunks), store.collection_name)
        added = store.add_documents(chunks)
        logger.info("[worker] Stage 4/4 EMBED+INDEX complete: indexed=%s chunks in collection=%s", added, store.collection_name)

        with get_db_session() as session:
            DocumentRepository(session).mark_indexed(event.document_id, len(docs), added)

        logger.info(
            "[worker] SUCCESS: document_id=%s collection=%s parsed=%s chunks=%s",
            event.document_id, store.collection_name, len(docs), added,
        )
    except Exception:
        logger.exception(
            "[worker] FAILED: document_id=%s key=%s — marking as failed in DB",
            event.document_id, event.object_key,
        )
        with get_db_session() as session:
            DocumentRepository(session).mark_failed(event.document_id, "Worker processing failed")
        raise
    finally:
        tmp_path.unlink(missing_ok=True)
        logger.debug("[worker] Cleaned up temp file: %s", tmp_path)


async def handle_message(
    message: aio_pika.abc.AbstractIncomingMessage,
    minio: Minio,
    parser: MultimodalDocumentParser,
    chunker: DocumentChunker,
) -> None:
    async with message.process(requeue=False):
        try:
            event = DocumentEvent.from_json(message.body)
            logger.info(
                "[worker] Message dequeued: document_id=%s event_type=%s priority=%s routing_key=%s",
                event.document_id, event.event_type, event.priority, message.routing_key,
            )
            await process_event(event, minio, parser, chunker)
        except Exception:
            logger.exception(
                "[worker] Unhandled error processing message routing_key=%s — message sent to DLQ",
                message.routing_key,
            )
            raise


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.debug, settings.log_file_path)

    logger.info("=" * 60)
    logger.info("[worker] Ingestion worker starting...")
    logger.info("[worker] rabbitmq_url=%s", settings.rabbitmq_url)
    logger.info("[worker] chroma_host=%s chroma_port=%s", settings.chroma_host, settings.chroma_port)
    logger.info("[worker] minio_endpoint=%s", settings.minio_endpoint)
    logger.info("[worker] prefetch_count=%s", settings.rabbitmq_prefetch_count)

    init_db()
    logger.info("[worker] PostgreSQL: DB initialised")

    minio = build_minio_client()
    logger.info("[worker] MinIO client built")

    parser = MultimodalDocumentParser(settings)
    chunker = DocumentChunker(settings)
    logger.info("[worker] Parser and chunker initialised (chunk_size=%s overlap=%s)", settings.chunk_size, settings.chunk_overlap)

    # Retry connecting to RabbitMQ on startup (broker may not be ready yet)
    logger.info("[worker] RabbitMQ: connecting to %s ...", settings.rabbitmq_url)
    connection: aio_pika.abc.AbstractRobustConnection = await aio_pika.connect_robust(
        settings.rabbitmq_url,
        reconnect_interval=5,
    )
    logger.info("[worker] RabbitMQ: connected")

    async with connection:
        channel = await connection.channel()
        await channel.set_qos(prefetch_count=settings.rabbitmq_prefetch_count)
        logger.info("[worker] RabbitMQ: channel open, prefetch=%s", settings.rabbitmq_prefetch_count)

        await declare_topology(channel, settings)
        logger.info("[worker] RabbitMQ: topology declared")

        # Consume from all three priority queues
        for level, queue_name in [
            ("high",   settings.rabbitmq_queue_high),
            ("normal", settings.rabbitmq_queue_normal),
            ("low",    settings.rabbitmq_queue_low),
        ]:
            queue = await channel.get_queue(queue_name)
            await queue.consume(
                lambda msg, m=minio, p=parser, c=chunker: handle_message(msg, m, p, c)
            )
            logger.info("[worker] Consuming from queue: %s (priority=%s)", queue_name, level)

        logger.info("[worker] READY — waiting for messages on all queues")
        logger.info("=" * 60)
        await asyncio.Future()  # run forever


if __name__ == "__main__":
    asyncio.run(main())
