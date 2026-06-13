# MinIO — Setup, Buckets & Webhook Integration

> S3-compatible object storage and the event source that triggers async ingestion.

---

## Role in the Architecture

MinIO is the **first stop for every document** — whether uploaded manually via the UI or dropped in by an external connector. Once a file lands in a MinIO bucket, MinIO fires a webhook to the backend, which publishes a lightweight event to RabbitMQ. The actual parsing and indexing happens in the worker.

```
Any document source
  → file lands in MinIO bucket
  → MinIO fires webhook POST /api/v1/sync/minio
  → Backend publishes DocumentEvent to RabbitMQ
  → Worker fetches file from MinIO, ingests to ChromaDB
```

---

## Docker Compose Service

```yaml
minio:
  image: minio/minio:latest
  container_name: rag-minio
  command: server /data --console-address ":9001"
  environment:
    MINIO_ROOT_USER: minioadmin
    MINIO_ROOT_PASSWORD: minioadmin
    # Webhook target — ARN: arn:minio:sqs::1:webhook
    MINIO_NOTIFY_WEBHOOK_ENABLE_1: "on"
    MINIO_NOTIFY_WEBHOOK_ENDPOINT_1: "http://rag-backend:8000/api/v1/sync/minio"
    MINIO_NOTIFY_WEBHOOK_QUEUE_LIMIT_1: "10000"
  ports:
    - "9000:9000"   # S3 API
    - "9001:9001"   # Console UI
```

The `MINIO_NOTIFY_WEBHOOK_*_1` env vars configure a webhook notification target at startup. The `1` suffix is the target identifier. The ARN `arn:minio:sqs::1:webhook` is used when registering events on buckets.

---

## Department Buckets

One bucket per department. Each bucket maps to a ChromaDB collection of the same name prefix.

| Bucket | Department | ChromaDB Collection |
|---|---|---|
| `rag-documents` | general (default) | `enterprise_rag_docs` |
| `hr-documents` | hr | `hr_docs` |
| `finance-documents` | finance | `finance_docs` |
| `legal-documents` | legal | `legal_docs` |
| `it-documents` | it | `it_docs` |
| `compliance-documents` | compliance | `compliance_docs` |
| `travel-documents` | travel | `travel_docs` |
| `procurement-documents` | procurement | `procurement_docs` |
| `admin-documents` | admin | `admin_docs` |

Buckets are created automatically by `minio-init` on first `docker compose up`.

---

## Webhook Configuration

Webhooks are configured in two steps:

### Step 1 — Enable the target (done via env vars in docker-compose.yml)
```
MINIO_NOTIFY_WEBHOOK_ENABLE_1=on
MINIO_NOTIFY_WEBHOOK_ENDPOINT_1=http://rag-backend:8000/api/v1/sync/minio
```
This registers `arn:minio:sqs::1:webhook` as a valid notification destination.

### Step 2 — Register events on each bucket (done by minio-init)
```bash
mc event add local/hr-documents arn:minio:sqs::1:webhook --event put,delete
```
This tells MinIO: "when a file is PUT or DELETE'd in `hr-documents`, call the webhook."

---

## Connection Settings

| Setting | Value |
|---|---|
| S3 API (in Docker network) | `http://minio:9000` |
| S3 API (from host machine) | `http://localhost:9000` |
| Console UI | `http://localhost:9001` |
| Root user | `minioadmin` |
| Root password | `minioadmin` |

---

## Console UI

Open in browser: **http://localhost:9001**
Login: `minioadmin` / `minioadmin`

Key views:
- **Buckets** → see all department buckets and their objects
- **Events** (bucket settings) → verify webhook is registered
- **Monitoring** → see event delivery status

---

## Important Commands

**Alias setup (run once per terminal session):**
```bash
docker run --rm --network rag_default minio/mc \
  alias set local http://minio:9000 minioadmin minioadmin
```

Or from host (if mc is installed locally):
```bash
mc alias set local http://localhost:9000 minioadmin minioadmin
```

**List all buckets:**
```bash
docker exec rag-minio mc ls local/
# or
mc ls local/
```

**List objects in a bucket:**
```bash
mc ls local/hr-documents --recursive
```

**Upload a file manually (for testing):**
```bash
mc cp ./my-policy.pdf local/hr-documents/policies/my-policy.pdf
```

**Check registered events on a bucket:**
```bash
mc event list local/hr-documents
```

**Register webhook events on a bucket (if missed by minio-init):**
```bash
mc event add local/hr-documents arn:minio:sqs::1:webhook --event put,delete
```

**Remove events from a bucket:**
```bash
mc event remove local/hr-documents arn:minio:sqs::1:webhook
```

**Get object metadata:**
```bash
mc stat local/hr-documents/policies/leave.pdf
```

**Watch live events (useful for debugging webhooks):**
```bash
mc watch local/hr-documents
```

**Run the webhook setup script (verifies all buckets + events):**
```bash
# From host
python backend/scripts/setup_minio_webhooks.py

# Inside the backend container
docker exec rag-backend python scripts/setup_minio_webhooks.py
```

---

## Manual Upload Flow (UI → MinIO → Queue)

When a user uploads a document through the UI:

1. `POST /api/v1/documents/upload` with `files=<file>` and optional `department=hr`
2. Backend saves file locally (temp), creates a `DocumentRecord` in PostgreSQL (status: `queued`)
3. File is uploaded to `hr-documents` MinIO bucket
4. MinIO fires `POST /api/v1/sync/minio` with the event payload
5. Backend webhook handler looks up the `DocumentRecord` by bucket+key, publishes to `rag.queue.high`
6. Worker downloads the file from MinIO, parses/chunks/embeds, upserts to `hr_docs` ChromaDB collection
7. `DocumentRecord` updated to status `indexed`

**Requesting a specific department at upload (curl example):**
```bash
curl -X POST http://localhost:8000/api/v1/documents/upload \
  -F "files=@leave_policy.pdf" \
  -F "department=hr"
```

---

## Auto-Sync Flow (External file → MinIO → Queue)

When an external system (connector, script, human) drops a file directly into a MinIO bucket:

1. File appears in `finance-documents` bucket
2. MinIO fires webhook — no existing `DocumentRecord` found
3. Backend creates a new `DocumentRecord` automatically
4. Publishes to `rag.queue.normal`
5. Worker processes → `finance_docs` ChromaDB collection

---

## Troubleshooting

**Webhook not firing:**
```bash
# Check events are registered
mc event list local/hr-documents

# Check MinIO logs
docker logs rag-minio --tail 50

# Test the webhook endpoint manually
curl -X POST http://localhost:8000/api/v1/sync/minio \
  -H "Content-Type: application/json" \
  -d '{"Records": [{"eventName": "s3:ObjectCreated:Put", "s3": {"bucket": {"name": "hr-documents"}, "object": {"key": "test.pdf", "size": 0, "contentType": "application/pdf"}}}]}'
```

**MinIO not starting:**
```bash
docker logs rag-minio
docker compose restart minio
```

**minio-init failed (buckets or events not registered):**
```bash
# Re-run minio-init
docker compose up minio-init

# Or run the setup script
docker exec rag-backend python scripts/setup_minio_webhooks.py
```

**Check MinIO health:**
```bash
curl http://localhost:9000/minio/health/live
```
