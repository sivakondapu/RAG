import logging
import mimetypes
from pathlib import Path
from urllib.parse import urlparse

from app.core.config import Settings

logger = logging.getLogger(__name__)


GROUPS_META_KEY = "X-Amz-Meta-Allowed-Groups"
GROUPS_META_KEY_LOWER = "x-amz-meta-allowed-groups"


class ObjectStorageService:
    def upload_path(
        self,
        *,
        local_path: Path,
        object_key: str,
        content_type: str | None = None,
        bucket: str | None = None,
        allowed_groups: str = "*",
    ) -> None:
        raise NotImplementedError

    def get_allowed_groups(self, *, object_key: str, bucket: str | None = None) -> str:
        return "*"

    def download_bytes(self, *, object_key: str, bucket: str | None = None) -> bytes:
        raise NotImplementedError

    def delete_object(self, *, object_key: str, bucket: str | None = None) -> None:
        raise NotImplementedError


class LocalObjectStorageService(ObjectStorageService):
    def __init__(self, root_dir: Path) -> None:
        self.root_dir = root_dir
        self.root_dir.mkdir(parents=True, exist_ok=True)

    def _target_path(self, object_key: str) -> Path:
        cleaned = object_key.replace("\\", "/").strip("/")
        return self.root_dir / cleaned

    def upload_path(
        self,
        *,
        local_path: Path,
        object_key: str,
        content_type: str | None = None,
        bucket: str | None = None,
        allowed_groups: str = "*",
    ) -> None:
        target = self._target_path(object_key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(local_path.read_bytes())

    def download_bytes(self, *, object_key: str, bucket: str | None = None) -> bytes:
        target = self._target_path(object_key)
        if not target.exists():
            raise FileNotFoundError(f"Object not found in local storage: {object_key}")
        return target.read_bytes()

    def delete_object(self, *, object_key: str, bucket: str | None = None) -> None:
        target = self._target_path(object_key)
        if target.exists():
            target.unlink()


class MinioObjectStorageService(ObjectStorageService):
    def __init__(self, settings: Settings) -> None:
        from minio import Minio

        parsed = urlparse(settings.minio_endpoint or "")
        if parsed.scheme in {"http", "https"}:
            endpoint = parsed.netloc
            secure = parsed.scheme == "https"
        else:
            endpoint = settings.minio_endpoint or ""
            secure = bool(settings.minio_secure)

        if settings.minio_secure is not None:
            secure = settings.minio_secure

        self.bucket = settings.minio_bucket
        self.client = Minio(
            endpoint=endpoint,
            access_key=settings.minio_access_key or "",
            secret_key=settings.minio_secret_key or "",
            secure=secure,
            region=settings.minio_region,
        )
        if not self.client.bucket_exists(self.bucket):
            self.client.make_bucket(self.bucket)
            logger.info("Created MinIO bucket: %s", self.bucket)

    def upload_path(
        self,
        *,
        local_path: Path,
        object_key: str,
        content_type: str | None = None,
        bucket: str | None = None,
        allowed_groups: str = "*",
    ) -> None:
        resolved_type = content_type or mimetypes.guess_type(local_path.name)[0] or "application/octet-stream"
        self.client.fput_object(
            bucket_name=bucket or self.bucket,
            object_name=object_key,
            file_path=str(local_path),
            content_type=resolved_type,
            metadata={GROUPS_META_KEY: allowed_groups},
        )

    def get_allowed_groups(self, *, object_key: str, bucket: str | None = None) -> str:
        try:
            stat = self.client.stat_object(bucket or self.bucket, object_key)
            meta = stat.metadata or {}
            return (
                meta.get(GROUPS_META_KEY_LOWER)
                or meta.get(GROUPS_META_KEY)
                or "*"
            )
        except Exception:
            logger.warning("Could not read metadata for %s/%s — defaulting to '*'", bucket or self.bucket, object_key)
            return "*"

    def download_bytes(self, *, object_key: str, bucket: str | None = None) -> bytes:
        response = self.client.get_object(bucket or self.bucket, object_key)
        try:
            return response.read()
        finally:
            response.close()
            response.release_conn()

    def delete_object(self, *, object_key: str, bucket: str | None = None) -> None:
        self.client.remove_object(bucket or self.bucket, object_key)


def build_object_storage(settings: Settings) -> ObjectStorageService:
    if settings.minio_enabled:
        logger.info("Object storage backend: minio bucket=%s endpoint=%s", settings.minio_bucket, settings.minio_endpoint)
        return MinioObjectStorageService(settings)

    logger.warning("Object storage backend: local filesystem fallback (MinIO not configured).")
    return LocalObjectStorageService(settings.local_object_dir)
