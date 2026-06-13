from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings


def _build_engine(settings: Settings) -> Engine:
    connect_args: dict[str, object] = {}
    if settings.database_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
    return create_engine(
        settings.database_url,
        pool_pre_ping=True,
        connect_args=connect_args,
    )


@lru_cache
def _get_engine() -> Engine:
    settings = get_settings()
    return _build_engine(settings)


@lru_cache
def _get_sessionmaker() -> sessionmaker[Session]:
    return sessionmaker(bind=_get_engine(), autoflush=False, autocommit=False)


def init_db() -> None:
    from app.db.models import Base
    from sqlalchemy import text

    engine = _get_engine()
    Base.metadata.create_all(bind=engine)

    # Idempotent column migrations for deployments against existing schemas
    with engine.connect() as conn:
        for table, col, typedef in [
            ("documents", "minio_bucket",  "VARCHAR(255)"),
            ("documents", "department",    "VARCHAR(64)"),
            ("documents", "allowed_groups","VARCHAR(512) NOT NULL DEFAULT '*'"),
        ]:
            try:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {typedef}"))
                conn.commit()
            except Exception:
                conn.rollback()


def get_db_session() -> Session:
    return _get_sessionmaker()()
