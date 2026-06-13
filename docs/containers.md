# Containers — Reference Guide

> Eight containers make up the Enterprise RAG stack. This document explains what each one does, why it exists, and how to operate it.

---

## Architecture Overview

```
Browser
  └── rag-frontend (Nginx :5173)
        └── rag-backend (FastAPI :8000)
              ├── rag-postgres   (metadata DB)
              ├── rag-minio      (object storage)
              │     └── rag-minio-init  (one-shot setup)
              ├── rag-rabbitmq   (message broker)
              │     └── rag-worker  (async ingestion)
              └── rag-chromadb   (vector store)
```

Document flow:
```
UI upload / external drop
  → rag-minio (file stored)
  → rag-backend (webhook received → message published)
  → rag-rabbitmq (message queued)
  → rag-worker (file fetched, parsed, embedded)
  → rag-chromadb (chunks stored)
```

---

## Container Reference

### rag-frontend

| | |
|---|---|
| **Image** | Built from `./frontend` (Nginx + React/Vite) |
| **Port** | `5173` → Nginx :80 |
| **Role** | Serves the React SPA. All API calls are proxied to `rag-backend` via `/api/v1` — no CORS issues in production. |
| **Depends on** | `rag-backend` |

**What it does:**
- Serves the compiled frontend bundle over HTTP
- Proxies `/api/v1/*` requests to `http://backend:8000` (configured in nginx.conf)
- Stateless — no volumes, no persistent data

**Useful commands:**
```bash
# View Nginx access logs
docker logs rag-frontend --follow

# Rebuild after frontend code changes
docker compose build frontend && docker compose up -d --no-deps frontend
```

---

### rag-backend

| | |
|---|---|
| **Image** | Built from `./backend` (Python 3.12, FastAPI, Uvicorn) |
| **Port** | `8000` |
| **Role** | HTTP API server — handles uploads, chat queries, and MinIO webhooks. Publisher to RabbitMQ. |
| **Depends on** | `rag-postgres`, `rag-minio` (healthy), `rag-rabbitmq` (healthy), `rag-chromadb`, `rag-minio-init` (completed) |

**What it does:**
- Exposes REST API: `/api/v1/documents/upload`, `/api/v1/chat`, `/api/v1/health`, `/api/v1/sync/minio`
- On file upload: saves file to the correct MinIO department bucket, creates a `DocumentRecord` in PostgreSQL with `status=queued`, returns immediately — does NOT parse or embed
- Receives MinIO event webhooks at `POST /api/v1/sync/minio` and publishes a `DocumentEvent` to `rag.queue.high` (manual uploads) or `rag.queue.normal` (auto-sync)
- Answers chat queries: embeds the question, searches ChromaDB, calls the LLM, returns the response
- At startup: connects to RabbitMQ with auto-reconnect (`aio_pika.connect_robust`); degrades gracefully to 503 on the webhook endpoint if RabbitMQ is temporarily unavailable

**Key env vars:**
```
DATABASE_URL      postgresql+psycopg://rag_user:rag_password@postgres:5432/rag_db
MINIO_ENDPOINT    http://minio:9000
RABBITMQ_URL      amqp://rag_user:rag_pass@rabbitmq:5672/
CHROMA_HOST       chromadb
CORS_ORIGINS      http://localhost:5173
```

**Volume:** `./backend/data:/app/data` — debug logs and temp files

**Useful commands:**
```bash
# Stream logs
docker logs rag-backend --follow

# Check if RabbitMQ connected
docker logs rag-backend | grep -i rabbit

# Restart after code changes (no rebuild needed if image is current)
docker compose restart backend

# Rebuild and restart after code changes
docker compose build backend && docker compose up -d --no-deps backend
```

---

### rag-worker

| | |
|---|---|
| **Image** | Same image as `rag-backend` (built from `./backend`) |
| **Command** | `python -m app.workers.ingestion_worker` |
| **Role** | Async document ingestion processor — the only service that reads from RabbitMQ queues and writes to ChromaDB. |
| **Depends on** | `rag-rabbitmq` (healthy), `rag-minio` (healthy), `rag-postgres`, `rag-chromadb` |

**What it does:**
- Connects to RabbitMQ and listens on three queues simultaneously: `rag.queue.high`, `rag.queue.normal`, `rag.queue.low`
- For each `DocumentEvent` message:
  1. Downloads the file from MinIO using `bucket` + `object_key` from the event
  2. Parses the file (PDF, DOCX, TXT, etc.)
  3. Chunks the parsed text
  4. Embeds each chunk
  5. Upserts into the department-specific ChromaDB collection (`hr_docs`, `finance_docs`, etc.)
  6. Updates the `DocumentRecord` in PostgreSQL to `status=indexed`
- On failure: message is rejected and routed to `rag.queue.dlq` (dead-letter queue) — never silently dropped
- Sets `prefetch_count=4` — processes up to 4 documents concurrently

**Why separate from the backend?**
The backend needs to respond to HTTP requests in milliseconds. Parsing a 100-page PDF and embedding 500 chunks can take 30–60 seconds. Keeping this in a separate process means uploads feel instant to the user and slow documents don't block the API.

**Volume:** `./backend/data:/app/data` — temp files during processing

**Useful commands:**
```bash
# Stream worker logs
docker logs rag-worker --follow

# Scale to 3 parallel workers (no code change needed)
docker compose up -d --scale rag-worker=3

# Restart worker
docker compose restart rag-worker
```

---

### rag-rabbitmq

| | |
|---|---|
| **Image** | `rabbitmq:3.13-management-alpine` |
| **Ports** | `5672` (AMQP), `15672` (Management UI) |
| **Role** | Message broker — decouples document upload from ingestion processing. |
| **Credentials** | `rag_user` / `rag_pass` |

**What it does:**
- Hosts the `rag.ingestion` topic exchange and three priority queues (`rag.queue.high`, `rag.queue.normal`, `rag.queue.low`)
- Routes messages to a dead-letter exchange (`rag.dlx`) and dead-letter queue (`rag.queue.dlq`) when processing fails
- Persists queue state and messages to the `rabbitmq_data` volume — survives container restarts
- Exposes a management web UI for monitoring queue depths, rates, and connections

**Management UI:** [http://localhost:15672](http://localhost:15672) — login: `rag_user` / `rag_pass`

**Useful commands:**
```bash
# List queues with message counts
docker exec rag-rabbitmq rabbitmqctl list_queues name messages consumers

# Check DLQ (dead-letter queue) depth
docker exec rag-rabbitmq rabbitmqctl list_queues name messages | grep dlq

# Health check
docker exec rag-rabbitmq rabbitmq-diagnostics ping
```

---

### rag-minio

| | |
|---|---|
| **Image** | `minio/minio:latest` |
| **Ports** | `9000` (S3 API), `9001` (Console UI) |
| **Role** | Object storage — the single landing zone for every document before it is indexed. |
| **Credentials** | `minioadmin` / `minioadmin` |

**What it does:**
- Stores all uploaded documents in department-specific buckets (`hr-documents`, `finance-documents`, etc.)
- On every PUT or DELETE event, fires a webhook to `http://rag-backend:8000/api/v1/sync/minio` — configured via `MINIO_NOTIFY_WEBHOOK_ENABLE_1` env vars at startup
- S3-compatible API — any tool that speaks S3 (boto3, aws-cli, mc) works against it
- Persists object data to the `minio_data` volume

**Webhook ARN:** `arn:minio:sqs::1:webhook`

**Console UI:** [http://localhost:9001](http://localhost:9001) — login: `minioadmin` / `minioadmin`

**Department buckets:**

| Bucket | Department |
|---|---|
| `rag-documents` | general |
| `hr-documents` | hr |
| `finance-documents` | finance |
| `legal-documents` | legal |
| `it-documents` | it |
| `compliance-documents` | compliance |
| `travel-documents` | travel |
| `procurement-documents` | procurement |
| `admin-documents` | admin |

**Useful commands:**
```bash
# Check health
curl http://localhost:9000/minio/health/live

# List buckets (using mc inside the container)
docker run --rm --network rag_default minio/mc alias set local http://minio:9000 minioadmin minioadmin && \
docker run --rm --network rag_default minio/mc ls local/
```

---

### rag-minio-init

| | |
|---|---|
| **Image** | `minio/mc:latest` |
| **Role** | One-shot initialisation container — runs once on first `docker compose up`, then exits. |
| **Restart policy** | `no` — never restarts |

**What it does:**
- Waits for `rag-minio` to become healthy
- Creates all 9 department buckets (idempotent — skips if they already exist)
- Registers PUT and DELETE webhook events on every bucket pointing to `arn:minio:sqs::1:webhook`
- Exits with code 0 when done; `rag-backend` waits for this to complete before starting

You will see this container in `docker compose ps` as `Exited (0)` — that is the expected state after first startup.

**Re-run if needed (e.g., after adding a new bucket):**
```bash
docker compose up minio-init
```

---

### rag-postgres

| | |
|---|---|
| **Image** | `postgres:16-alpine` |
| **Port** | `5432` |
| **Role** | Relational metadata store — tracks every document's status, location, and lineage. |
| **Credentials** | `rag_user` / `rag_password`, DB: `rag_db` |

**What it does:**
- Stores `DocumentRecord` rows: file name, MIME type, MinIO bucket, object key, department, status (`queued` → `indexed` or `error`), timestamps
- Status transitions are written by the backend (on upload) and the worker (on completion)
- Schema is initialised automatically by `init_db()` at backend startup — no manual migration needed on first run
- Persists data to the `postgres_data` volume

**Useful commands:**
```bash
# Open a psql shell
docker exec -it rag-postgres psql -U rag_user -d rag_db

# Check document statuses
docker exec rag-postgres psql -U rag_user -d rag_db \
  -c "SELECT status, COUNT(*) FROM documents GROUP BY status;"

# Check recent documents
docker exec rag-postgres psql -U rag_user -d rag_db \
  -c "SELECT id, original_name, department, status, created_at FROM documents ORDER BY created_at DESC LIMIT 10;"
```

---

### rag-chromadb

| | |
|---|---|
| **Image** | `chromadb/chroma:1.5.9` |
| **Port** | `8001` → internal :8000 |
| **Role** | Vector store — stores document chunk embeddings and serves similarity search for RAG queries. |

**What it does:**
- Hosts one collection per department: `hr_docs`, `finance_docs`, `legal_docs`, `it_docs`, `compliance_docs`, `travel_docs`, `procurement_docs`, `admin_docs`, plus `enterprise_rag_docs` for the general bucket
- Workers write chunks + embeddings + metadata (document_id, department, source_system) after processing each document
- Backend queries the relevant collection(s) at chat time using the user's embedded question
- Persists vector data to the `chroma_data` volume with `IS_PERSISTENT=TRUE`

**Useful commands:**
```bash
# Check ChromaDB is up
curl http://localhost:8001/api/v1/heartbeat

# List collections (requires httpie or curl)
curl http://localhost:8001/api/v1/collections
```

---

## Startup Order

Docker Compose enforces this dependency chain:

```
rag-postgres  ──┐
rag-chromadb  ──┤
rag-rabbitmq  ──┼─(healthy)──► rag-backend ──► rag-frontend
rag-minio ──────┤
rag-minio-init ─┘ (after minio healthy, must complete)

rag-rabbitmq ──┐
rag-minio    ──┼─(healthy)──► rag-worker
rag-postgres ──┤
rag-chromadb ──┘
```

---

## Common Operations

**Start everything:**
```bash
docker compose up -d
```

**Stop everything (keep data):**
```bash
docker compose down
```

**Wipe all data and start fresh:**
```bash
docker compose down -v
docker compose up -d
```

**View logs for all containers at once:**
```bash
docker compose logs --follow
```

**Check status at a glance:**
```bash
docker compose ps
```

**Rebuild a single service after code changes:**
```bash
docker compose build backend && docker compose up -d --no-deps backend rag-worker
```
