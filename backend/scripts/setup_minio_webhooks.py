#!/usr/bin/env python3
"""Verify and register MinIO webhook notifications for all department buckets.

Run this script once after the stack is up, or after adding a new bucket.
It is idempotent — safe to run multiple times.

Usage (from the backend directory):
    python scripts/setup_minio_webhooks.py

Linux / Docker:
    docker exec rag-backend python scripts/setup_minio_webhooks.py
"""

import sys
from urllib.parse import urlparse

MINIO_ENDPOINT = "http://localhost:9000"
MINIO_ACCESS_KEY = "minioadmin"
MINIO_SECRET_KEY = "minioadmin"
WEBHOOK_ARN = "arn:minio:sqs::1:webhook"

BUCKETS = [
    "rag-documents",
    "hr-documents",
    "finance-documents",
    "legal-documents",
    "it-documents",
    "compliance-documents",
    "travel-documents",
    "procurement-documents",
    "admin-documents",
]

try:
    from minio import Minio
    from minio.notificationconfig import (
        NotificationConfig,
        QueueConfig,
    )
except ImportError:
    sys.exit("minio SDK not installed. Run: pip install minio")


def build_client() -> Minio:
    parsed = urlparse(MINIO_ENDPOINT)
    endpoint = parsed.netloc
    secure = parsed.scheme == "https"
    return Minio(endpoint, access_key=MINIO_ACCESS_KEY, secret_key=MINIO_SECRET_KEY, secure=secure)


def ensure_bucket(client: Minio, bucket: str) -> None:
    if not client.bucket_exists(bucket):
        client.make_bucket(bucket)
        print(f"  Created bucket: {bucket}")
    else:
        print(f"  Bucket exists:  {bucket}")


def register_events(client: Minio, bucket: str) -> None:
    config = NotificationConfig(
        queue_config_list=[
            QueueConfig(
                WEBHOOK_ARN,
                ["s3:ObjectCreated:*", "s3:ObjectRemoved:*"],
            )
        ]
    )
    client.set_bucket_notification(bucket, config)
    print(f"  Events set:     {bucket}  (PUT + DELETE → {WEBHOOK_ARN})")


def verify_events(client: Minio, bucket: str) -> None:
    config = client.get_bucket_notification(bucket)
    queues = config.queue_config_list or []
    if queues:
        for q in queues:
            print(f"  Verified:       {bucket}  ARN={q.queue}  events={q.events}")
    else:
        print(f"  WARNING:        {bucket} has no notification config")


def main() -> None:
    print(f"Connecting to MinIO at {MINIO_ENDPOINT} ...")
    client = build_client()
    print("Connected.\n")

    print("=== Ensuring buckets exist ===")
    for bucket in BUCKETS:
        ensure_bucket(client, bucket)

    print("\n=== Registering webhook events ===")
    for bucket in BUCKETS:
        try:
            register_events(client, bucket)
        except Exception as exc:
            print(f"  ERROR on {bucket}: {exc}")

    print("\n=== Verifying webhook events ===")
    for bucket in BUCKETS:
        try:
            verify_events(client, bucket)
        except Exception as exc:
            print(f"  ERROR verifying {bucket}: {exc}")

    print("\nDone.")


if __name__ == "__main__":
    main()
