"""Publish DocumentEvent messages to RabbitMQ."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

import aio_pika

from app.connectors.base import DocumentEvent
from app.queue.topology import PRIORITY_QUEUES

logger = logging.getLogger(__name__)


async def publish_ingestion_event(
    exchange: aio_pika.abc.AbstractExchange,
    event: DocumentEvent,
) -> None:
    """Publish a DocumentEvent to the correct priority queue via the topic exchange."""
    event.enqueued_at = datetime.now(timezone.utc).isoformat()
    routing_key = PRIORITY_QUEUES.get(event.priority, PRIORITY_QUEUES["normal"])

    logger.info(
        "[publisher] Publishing: document_id=%s event_type=%s priority=%s routing_key=%s bucket=%s key=%s",
        event.document_id, event.event_type, event.priority, routing_key, event.bucket, event.object_key,
    )

    message = aio_pika.Message(
        body=event.to_json(),
        delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
        content_type="application/json",
    )

    await exchange.publish(message, routing_key=routing_key)
    logger.info(
        "[publisher] Published OK: document_id=%s routing_key=%s exchange=%s",
        event.document_id, routing_key, exchange.name,
    )
