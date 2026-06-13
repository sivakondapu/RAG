"""RabbitMQ exchange and queue topology declaration.

Layout:
  Exchange  : rag.ingestion  (topic, durable)
  Queues    : rag.queue.high   ← routing key ingestion.high
              rag.queue.normal ← routing key ingestion.normal
              rag.queue.low    ← routing key ingestion.low
  DLX       : rag.dlx         (fanout, durable)
  DLQ       : rag.queue.dlq   (dead-letter sink)

All queues are durable and configured with x-dead-letter-exchange so that
messages rejected after max retries are routed to the DLQ automatically.
"""

from __future__ import annotations

import logging

import aio_pika

logger = logging.getLogger(__name__)

PRIORITY_QUEUES = {
    "high":   "ingestion.high",
    "normal": "ingestion.normal",
    "low":    "ingestion.low",
}


async def declare_topology(channel: aio_pika.abc.AbstractChannel, settings) -> aio_pika.abc.AbstractExchange:
    """Idempotently declare all exchanges and queues. Returns the main exchange."""

    logger.info("[topology] Declaring RabbitMQ topology...")

    # Dead-letter exchange (fanout — everything goes to DLQ)
    dlx = await channel.declare_exchange(
        settings.rabbitmq_dlx,
        aio_pika.ExchangeType.FANOUT,
        durable=True,
    )
    logger.info("[topology] DLX declared: %s (fanout, durable)", settings.rabbitmq_dlx)

    # Dead-letter queue
    dlq = await channel.declare_queue(settings.rabbitmq_queue_dlq, durable=True)
    await dlq.bind(dlx)
    logger.info("[topology] DLQ declared and bound: %s → %s", settings.rabbitmq_queue_dlq, settings.rabbitmq_dlx)

    # Main topic exchange
    exchange = await channel.declare_exchange(
        settings.rabbitmq_exchange,
        aio_pika.ExchangeType.TOPIC,
        durable=True,
    )
    logger.info("[topology] Main exchange declared: %s (topic, durable)", settings.rabbitmq_exchange)

    # Priority queues
    queue_names = {
        "high":   settings.rabbitmq_queue_high,
        "normal": settings.rabbitmq_queue_normal,
        "low":    settings.rabbitmq_queue_low,
    }
    for level, queue_name in queue_names.items():
        q = await channel.declare_queue(
            queue_name,
            durable=True,
            arguments={"x-dead-letter-exchange": settings.rabbitmq_dlx},
        )
        routing_key = PRIORITY_QUEUES[level]
        await q.bind(exchange, routing_key=routing_key)
        logger.info(
            "[topology] Queue declared: %s (priority=%s) bound to exchange=%s routing_key=%s",
            queue_name, level, settings.rabbitmq_exchange, routing_key,
        )

    logger.info("[topology] Topology complete — exchange=%s queues=%s", settings.rabbitmq_exchange, list(queue_names.values()))
    return exchange
