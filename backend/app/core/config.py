import json
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    api_title: str = "Enterprise Multimodal RAG API"
    api_version: str = "1.0.0"
    debug: bool = False

    host: str = "0.0.0.0"
    port: int = 8000

    data_dir: Path = Path("data")
    upload_dir: Path = Path("data/uploads")
    chroma_dir: Path = Path("data/chroma")
    synthetic_data_dir: Path = Path("data/synthetic")
    log_dir: Path = Path("data/logs")
    log_file_name: str = "rag_debug.log"
    local_object_dir: Path = Path("data/objects")
    audit_log_dir: Path = Path("../responses")

    chroma_collection_name: str = "enterprise_rag_docs"
    chroma_host: str | None = None
    chroma_port: int = 8000
    chroma_ssl: bool = False

    database_url: str = "sqlite:///data/rag_app.db"

    minio_endpoint: str | None = None
    minio_access_key: str | None = None
    minio_secret_key: str | None = None
    minio_bucket: str = "rag-documents"
    minio_region: str | None = None
    minio_secure: bool | None = None

    chunk_size: int = 900
    chunk_overlap: int = 180
    max_retrieval_k: int = 8

    openai_api_key: str | None = None
    openai_chat_model: str = "gpt-4o-mini"
    openai_embedding_model: str = "text-embedding-3-small"

    anthropic_api_key: str | None = None
    anthropic_chat_model: str = "claude-sonnet-4-6"

    ollama_base_url: str = "http://localhost:11434"
    ollama_chat_model: str = "llama3.1:8b"

    fastembed_model: str = "BAAI/bge-small-en-v1.5"
    use_fastembed_by_default: bool = True

    ocr_languages: str = "eng"
    enable_ocr_fallback: bool = True

    cors_origins: str = "http://localhost:5173"

    rabbitmq_url: str = "amqp://rag_user:rag_pass@localhost:5672/"
    rabbitmq_exchange: str = "rag.ingestion"
    rabbitmq_dlx: str = "rag.dlx"
    rabbitmq_queue_high: str = "rag.queue.high"
    rabbitmq_queue_normal: str = "rag.queue.normal"
    rabbitmq_queue_low: str = "rag.queue.low"
    rabbitmq_queue_dlq: str = "rag.queue.dlq"
    rabbitmq_prefetch_count: int = 4

    # Clerk authentication
    clerk_secret_key: str | None = None
    clerk_publishable_key: str | None = None
    clerk_jwks_url: str | None = None      # https://<your-instance>.clerk.accounts.dev/.well-known/jwks.json
    clerk_jwt_audience: str | None = None  # only needed if using JWT templates with a custom audience
    clerk_issuer: str | None = None        # e.g. https://moving-iguana-0.clerk.accounts.dev (optional but recommended)
    auth_enabled: bool = True

    @field_validator("debug", mode="before")
    @classmethod
    def parse_debug_flag(cls, value: object) -> object:
        if isinstance(value, str):
            lowered = value.strip().lower()
            if lowered in {"release", "prod", "production", "false", "0", "no"}:
                return False
            if lowered in {"debug", "dev", "development", "true", "1", "yes"}:
                return True
        return value

    def cors_origins_list(self) -> list[str]:
        raw = self.cors_origins.strip()
        if not raw:
            return ["http://localhost:5173"]
        if raw.startswith("["):
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    return [str(item).strip() for item in parsed if str(item).strip()]
            except json.JSONDecodeError:
                pass
        if "," in raw:
            return [part.strip() for part in raw.split(",") if part.strip()]
        return [raw]

    @property
    def log_file_path(self) -> Path:
        return self.log_dir / self.log_file_name

    @property
    def minio_enabled(self) -> bool:
        return bool(self.minio_endpoint and self.minio_access_key and self.minio_secret_key)


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    for path in [
        settings.data_dir,
        settings.upload_dir,
        settings.chroma_dir,
        settings.synthetic_data_dir,
        settings.log_dir,
        settings.local_object_dir,
    ]:
        path.mkdir(parents=True, exist_ok=True)

    if settings.database_url.startswith("sqlite:///"):
        sqlite_path = settings.database_url.replace("sqlite:///", "", 1)
        parsed = urlparse(sqlite_path)
        resolved = Path(parsed.path or sqlite_path)
        if resolved.parent:
            resolved.parent.mkdir(parents=True, exist_ok=True)

    return settings
