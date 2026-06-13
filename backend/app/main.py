import logging
from contextlib import asynccontextmanager

import aio_pika
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes.audit import router as audit_router
from app.api.routes.chat import router as chat_router
from app.api.routes.collections import router as collections_router
from app.api.routes.health import router as health_router
from app.api.routes.ingestion import router as ingestion_router
from app.api.routes.sync import router as sync_router
from app.core.audit import configure_audit_dir
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import init_db
from app.queue.topology import declare_topology

settings = get_settings()
configure_logging(settings.debug, settings.log_file_path)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("=" * 60)
    logger.info("[backend] Starting %s v%s", settings.api_title, settings.api_version)
    logger.info("[backend] debug=%s", settings.debug)
    logger.info("[backend] chroma_host=%s chroma_port=%s", settings.chroma_host, settings.chroma_port)
    logger.info("[backend] minio_endpoint=%s bucket=%s", settings.minio_endpoint, settings.minio_bucket)
    logger.info("[backend] rabbitmq_url=%s", settings.rabbitmq_url)
    logger.info("[backend] database_url=%s", settings.database_url)

    init_db()
    logger.info("[backend] PostgreSQL: database initialised")
    configure_audit_dir(settings.audit_log_dir)
    logger.info("[backend] Audit log directory configured: %s", settings.audit_log_dir)

    # RabbitMQ — connect with auto-reconnect; degrade gracefully if unavailable
    logger.info("[backend] RabbitMQ: connecting to %s ...", settings.rabbitmq_url)
    try:
        connection = await aio_pika.connect_robust(settings.rabbitmq_url)
        channel = await connection.channel()
        exchange = await declare_topology(channel, settings)
        app.state.rabbitmq_connection = connection
        app.state.rabbitmq_channel = channel
        app.state.rabbitmq_exchange = exchange
        logger.info("[backend] RabbitMQ: connected — exchange=%s", settings.rabbitmq_exchange)
        logger.info("[backend] RabbitMQ: queues high=%s normal=%s low=%s dlq=%s",
                    settings.rabbitmq_queue_high, settings.rabbitmq_queue_normal,
                    settings.rabbitmq_queue_low, settings.rabbitmq_queue_dlq)
    except Exception as exc:
        logger.error(
            "[backend] RabbitMQ: FAILED to connect — %s\n"
            "  >>> MinIO webhooks will return 503 until RabbitMQ is reachable.\n"
            "  >>> Check credentials: RABBITMQ_URL=%s",
            exc, settings.rabbitmq_url,
        )
        app.state.rabbitmq_connection = None
        app.state.rabbitmq_channel = None
        app.state.rabbitmq_exchange = None

    logger.info("[backend] All services initialised — ready to accept requests")
    logger.info("=" * 60)

    yield

    if getattr(app.state, "rabbitmq_connection", None):
        await app.state.rabbitmq_connection.close()
        logger.info("[backend] RabbitMQ connection closed")


app = FastAPI(
    title=settings.api_title,
    version=settings.api_version,
    debug=settings.debug,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health_router, prefix="/api/v1")
app.include_router(ingestion_router, prefix="/api/v1")
app.include_router(chat_router, prefix="/api/v1")
app.include_router(audit_router, prefix="/api/v1")
app.include_router(sync_router, prefix="/api/v1")
app.include_router(collections_router, prefix="/api/v1")
