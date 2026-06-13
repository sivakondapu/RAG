# Scalable Document Upload & Sync Architecture

> Enterprise Knowledge Platform — Multi-Source Ingestion into ChromaDB

---

## Problem Statement

The platform must ingest documents from multiple departments (HR, Finance, Legal, IT, Compliance, Travel, Procurement, Admin), each with one or more source systems (SharePoint, MinIO, Google Drive, Confluence, file shares, databases). All content must auto-sync into **ChromaDB as the single vector source of truth** for all RAG agents.

**Key requirements:**
- Multi-source per department (e.g. HR uses both SharePoint + MinIO)
- Auto-sync — no manual re-upload when source changes
- Deduplication — same document from two sources must not create duplicate chunks
- Scalable — hundreds of thousands of documents
- Observable — know what synced, when, and what failed
- Metadata-rich — department, source, author, last modified, permissions
- Low query latency — per-department ChromaDB collections keep indexes small

---

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────────┐
│                    ENTERPRISE SOURCES                           │
│  SharePoint │ MinIO │ Google Drive │ Confluence │ File Share   │
└──────┬──────┴───┬───┴──────┬───────┴─────┬──────┴──────┬───────┘
       │          │          │             │             │
       ▼          ▼          ▼             ▼             ▼
┌─────────────────────────────────────────────────────────────────┐
│                   CONNECTOR LAYER                               │
│   Source Adapters (pull/push, delta-aware, permission-aware)   │
└─────────────────────────┬───────────────────────────────────────┘
                          │  Normalised Document Events
                          ▼
┌─────────────────────────────────────────────────────────────────┐
│                  INGESTION QUEUE  (RabbitMQ)                   │
│   rag.queue.high │ rag.queue.normal │ rag.queue.low │ dlq      │
└─────────────────────────┬───────────────────────────────────────┘
                          │
                          ▼
┌─────────────────────────────────────────────────────────────────┐
│                  INGESTION WORKERS (scalable)                   │
│   Parse → OCR → Chunk → Embed → Upsert to dept collection     │
└──────────┬──────────────────────────────────────────┬──────────┘
           │                                          │
           ▼                                          ▼
┌──────────────────────────┐                ┌──────────────────┐
│  ChromaDB (single inst.) │                │   PostgreSQL     │
│  ├── hr_docs             │                │  sync cursors,   │
│  ├── finance_docs        │                │  doc status,     │
│  ├── legal_docs          │                │  audit log,      │
│  ├── it_docs             │                │  permissions     │
│  ├── compliance_docs     │                └──────────────────┘
│  ├── travel_docs         │
│  ├── procurement_docs    │
│  └── admin_docs          │
└──────────────────────────┘
```

**Why one collection per department (not one global collection):**
- Each agent query hits a small per-department HNSW index → lower latency
- HR agent never searches Finance vectors — zero wasted compute
- Cross-department queries fan out to multiple collections in parallel (federated search) — latency = slowest single collection, not the sum
- Scales independently — a busy HR collection doesn't slow down a Legal query

---

## Approach 1 — Manual Upload (Current, Already Implemented)

**How it works:** Users drag-and-drop files via the UI. The backend parses, chunks, embeds, and indexes into ChromaDB.

**Best for:** Quick demos, small teams, ad-hoc uploads.

**Limitations:** No auto-sync, no change detection, requires human action.

```
UI → POST /api/v1/documents/upload → FastAPI → ChromaDB
```

**When to keep it:** Always keep as a fallback / override mechanism even when automated connectors are in place.

### Upload Form Fields

The upload form exposes two configuration fields per upload batch:

#### Field 1 — Department (single select)

Which ChromaDB collection to index the document into.

| Value | Collection | Meaning |
|---|---|---|
| `general` | `enterprise_rag_docs` | Cross-department, visible to all users |
| `hr` | `hr_docs` | HR knowledge base |
| `finance` | `finance_docs` | Finance knowledge base |
| `legal` | `legal_docs` | Legal knowledge base |
| `it` | `it_docs` | IT knowledge base |
| `compliance` | `compliance_docs` | Compliance knowledge base |
| `travel` | `travel_docs` | Travel knowledge base |
| `procurement` | `procurement_docs` | Procurement knowledge base |
| `admin` | `admin_docs` | Admin knowledge base |

**Behaviour when `general` is selected:** The Allowed Departments field is automatically set to "general (all users)" and locked — general documents are always accessible to everyone.

#### Field 2 — Allowed Departments (multi-select pills)

Controls which department groups can access this document at query time. Stored as the `allowed_groups` metadata field on every chunk in ChromaDB.

**UI design:** Toggle pill buttons. Each department is a pill that can be selected or deselected.

| Selection | `allowed_groups` stored | Who can access |
|---|---|---|
| `general (all users)` | `*` | Every authenticated user |
| `hr` + `finance` | `\|hr\|finance\|` | Users in `hr` or `finance` Clerk groups |
| `hr` only | `\|hr\|` | Users in `hr` Clerk group only |

**Interaction rules:**

- Selecting **"general (all users)"** clears all specific department selections — the document is public to all authenticated users.
- Selecting any **specific department** pill deselects "general" and activates per-department access control.
- Deselecting the last specific department automatically reverts to "general (all users)" — an empty selection is not permitted.
- When **Department** changes to `general`, Allowed Departments automatically resets to "general (all users)".

**`allowed_groups` format in ChromaDB metadata:**

```python
# All users
allowed_groups = "*"

# HR only
allowed_groups = "|hr|"

# HR and Finance
allowed_groups = "|hr|finance|"
```

The `$contains` filter used at query time:
```python
where = {
    "$or": [
        {"allowed_groups": {"$eq": "*"}},
        {"allowed_groups": {"$contains": f"|{user_group}|"}},
    ]
}
```

The `|dept|` wrapping ensures `$contains: "|hr|"` does not accidentally match `|procurement|` (which would happen with a bare `hr` substring match).

**Component location:** `frontend/src/components/views/SourcesView.tsx` — `allowedDepts: string[]` state, `toggleAllowedDept()` handler, `computedGroups` derived value passed to `onUpload()`.

---

## Approach 2 — MinIO Event Notifications (Recommended for MinIO sources)

MinIO has native support for publishing bucket events to webhooks, Kafka, RabbitMQ, Redis, and NATS the moment a file is created, updated, or deleted.

**How it works:**

```
MinIO bucket event (PUT/DELETE)
  → MinIO Notification → Webhook POST to /api/v1/sync/minio
  → FastAPI handler queues ingestion job
  → Worker processes file directly from MinIO presigned URL
  → ChromaDB upserted
```

**Setup (MinIO client):**

```bash
mc alias set local http://localhost:9000 minioadmin minioadmin

# Create per-department buckets
mc mb local/hr-documents
mc mb local/finance-documents
mc mb local/legal-documents
mc mb local/it-documents

# Register webhook notification
mc event add local/hr-documents arn:minio:sqs::WEBHOOK:webhook \
  --event put,delete \
  --prefix "" \
  --suffix ".pdf,.docx,.xlsx,.csv,.md"
```

**Backend webhook handler:**

```python
# POST /api/v1/sync/minio
@router.post("/sync/minio")
async def minio_webhook(payload: MinIOEventPayload, background_tasks: BackgroundTasks):
    for record in payload.Records:
        bucket = record.s3.bucket.name
        key = record.s3.object.key
        event_type = record.eventName  # s3:ObjectCreated:Put | s3:ObjectRemoved:Delete
        department = bucket.split("-")[0]  # hr-documents → hr

        if "ObjectCreated" in event_type:
            background_tasks.add_task(ingest_from_minio, bucket, key, department)
        elif "ObjectRemoved" in event_type:
            background_tasks.add_task(delete_from_chroma, bucket, key)
```

**Pros:** Zero polling, real-time, already in your stack (MinIO is running).  
**Cons:** Only covers MinIO sources.

---

## Approach 3 — SharePoint / Microsoft 365 Connector

Two sub-strategies for SharePoint:

### 3a. Delta Polling (Simpler)

Use Microsoft Graph API **delta queries** — only returns documents changed since the last sync token. Run on a schedule (every 5–30 min).

```python
# Microsoft Graph delta query
GET https://graph.microsoft.com/v1.0/sites/{siteId}/drive/root/delta?token={deltaToken}

# Returns only new/modified/deleted items since last token
# Store delta token in PostgreSQL per department
```

**Setup requirements:**
- Azure AD App Registration with `Sites.Read.All` permission
- Service account or certificate-based auth (no user interaction)

```python
class SharePointConnector:
    def __init__(self, tenant_id, client_id, client_secret, site_id, department):
        self.graph_client = GraphServiceClient(credential)
        self.department = department
        self.site_id = site_id

    async def get_changes_since_last_sync(self) -> list[DriveItem]:
        token = await db.get_delta_token(self.department)
        response = await self.graph_client.sites[self.site_id].drive.root.delta(token=token).get()
        await db.save_delta_token(self.department, response.delta_link)
        return response.value

    async def sync(self):
        changes = await self.get_changes_since_last_sync()
        for item in changes:
            if item.deleted:
                await delete_from_chroma(item.id)
            else:
                content = await self.download(item.id)
                await ingest(content, item.name, self.department, source="sharepoint")
```

### 3b. SharePoint Webhooks (Real-time)

Register a webhook on a SharePoint list/library. SharePoint calls your endpoint when content changes.

```python
# Register SharePoint webhook (valid for 180 days max — must renew)
POST https://graph.microsoft.com/v1.0/sites/{siteId}/lists/{listId}/subscriptions
{
  "changeType": "updated",
  "notificationUrl": "https://your-platform.com/api/v1/sync/sharepoint",
  "expirationDateTime": "2026-12-08T00:00:00Z",
  "resource": "sites/{siteId}/lists/{listId}"
}
```

**Limitation:** SharePoint webhooks don't include the changed content — they only send a notification that something changed. You still need to call Graph API to fetch what changed (using delta queries). Combine both.

**Recommended SharePoint flow:**

```
SharePoint webhook notification
  → POST /api/v1/sync/sharepoint  (just a ping)
  → Enqueue delta sync job for that department
  → Worker calls Graph delta query
  → Download changed files
  → Ingest into ChromaDB
```

---

## Approach 4 — Event-Driven Queue Architecture (Recommended for Scale)

Replace direct `background_tasks` with a proper message queue. This decouples ingestion from API response time and allows horizontal scaling of workers.

### Option A: Redis Streams (Lightweight, already in many stacks)

```python
# Producer (any connector or API handler)
import redis.asyncio as aioredis

async def enqueue_ingestion(event: IngestionEvent):
    r = aioredis.from_url("redis://localhost:6379")
    await r.xadd("ingestion:queue", {
        "document_id": event.document_id,
        "source": event.source,       # minio | sharepoint | upload | confluence
        "department": event.department,
        "bucket": event.bucket,
        "key": event.key,
        "event_type": event.event_type,  # create | update | delete
        "priority": event.priority,      # high | normal | low
        "enqueued_at": datetime.utcnow().isoformat(),
    })
```

```python
# Consumer worker (run N replicas)
async def ingestion_worker():
    r = aioredis.from_url("redis://localhost:6379")
    while True:
        events = await r.xreadgroup(
            groupname="ingestion-workers",
            consumername=f"worker-{socket.gethostname()}",
            streams={"ingestion:queue": ">"},
            count=5,
            block=5000,
        )
        for stream, messages in events:
            for msg_id, fields in messages:
                await process_ingestion_event(fields)
                await r.xack("ingestion:queue", "ingestion-workers", msg_id)
```

### Option B: Celery + Redis/RabbitMQ (More mature, Django-style)

```python
# tasks.py
from celery import Celery

app = Celery("ingestion", broker="redis://localhost:6379/0")

@app.task(bind=True, max_retries=3, default_retry_delay=30)
def ingest_document(self, document_id: str, source: str, department: str, file_path: str):
    try:
        content = fetch_from_source(source, file_path)
        chunks = chunk_document(content)
        embeddings = embed_chunks(chunks)
        upsert_to_chroma(document_id, chunks, embeddings, department=department, source=source)
        update_postgres_status(document_id, "indexed")
    except Exception as exc:
        raise self.retry(exc=exc)

# Scale workers
# celery -A tasks worker --concurrency=4 --queues=ingestion
```

### Option C: Apache Kafka (Enterprise-grade, high throughput)

Use when you have 100k+ documents/day or need event replay, audit trails, and cross-system integration.

```
Topics:
  rag.ingestion.raw        # Raw file events from all connectors
  rag.ingestion.parsed     # After parsing/OCR
  rag.ingestion.chunked    # After chunking
  rag.ingestion.embedded   # After embedding
  rag.ingestion.indexed    # After ChromaDB upsert
  rag.sync.status          # Sync status updates for UI

Consumers:
  Parser Consumer Group (2 replicas)
  Embedder Consumer Group (4 replicas — GPU if available)
  Indexer Consumer Group (2 replicas)
```

---

## Approach 5 — Connector Framework Pattern (Pluggable Architecture)

Build a standard `BaseConnector` interface so any new source system can be added without changing core ingestion logic.

```python
# connectors/base.py
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import AsyncIterator

@dataclass
class DocumentEvent:
    document_id: str        # Stable unique ID (hash of source:path)
    file_name: str
    content: bytes
    content_type: str
    department: str
    source_system: str      # sharepoint | minio | confluence | gdrive
    source_url: str
    author: str | None
    last_modified: datetime
    permissions: list[str]  # for future RBAC filtering
    metadata: dict

class BaseConnector(ABC):
    department: str
    source_system: str

    @abstractmethod
    async def get_changes(self, since: datetime | None) -> AsyncIterator[DocumentEvent]:
        """Yield only new/modified/deleted documents since last sync."""
        ...

    @abstractmethod
    async def delete_event(self, document_id: str) -> None:
        ...

    async def full_sync(self) -> AsyncIterator[DocumentEvent]:
        """Yield all documents — used for initial index."""
        async for event in self.get_changes(since=None):
            yield event
```

```python
# connectors/minio_connector.py
class MinIOConnector(BaseConnector):
    source_system = "minio"

    def __init__(self, department: str, bucket: str):
        self.department = department
        self.bucket = bucket
        self.client = Minio("minio:9000", "minioadmin", "minioadmin", secure=False)

    async def get_changes(self, since: datetime | None) -> AsyncIterator[DocumentEvent]:
        objects = self.client.list_objects(self.bucket, recursive=True)
        for obj in objects:
            if since and obj.last_modified <= since:
                continue
            data = self.client.get_object(self.bucket, obj.object_name)
            yield DocumentEvent(
                document_id=f"minio:{self.bucket}:{obj.object_name}",
                file_name=obj.object_name,
                content=data.read(),
                content_type=obj.content_type or "application/octet-stream",
                department=self.department,
                source_system="minio",
                source_url=f"minio://{self.bucket}/{obj.object_name}",
                author=None,
                last_modified=obj.last_modified,
                permissions=[],
                metadata={"bucket": self.bucket, "etag": obj.etag},
            )
```

```python
# connectors/sharepoint_connector.py
class SharePointConnector(BaseConnector):
    source_system = "sharepoint"

    async def get_changes(self, since: datetime | None) -> AsyncIterator[DocumentEvent]:
        delta_token = await db.get_delta_token(self.department)
        items = await self.graph_client.get_delta(delta_token)
        for item in items:
            if item.deleted:
                await self.delete_event(f"sharepoint:{item.id}")
                continue
            content = await self.graph_client.download(item.id)
            yield DocumentEvent(
                document_id=f"sharepoint:{item.id}",
                file_name=item.name,
                content=content,
                department=self.department,
                source_system="sharepoint",
                last_modified=item.lastModifiedDateTime,
                author=item.lastModifiedBy.user.displayName,
                ...
            )
```

**Connector registry — add new sources with one line:**

```python
# connectors/registry.py
CONNECTOR_REGISTRY: dict[str, list[BaseConnector]] = {
    "hr":           [MinIOConnector("hr", "hr-documents"),
                     SharePointConnector("hr", site_id="HR_SITE_ID")],
    "finance":      [MinIOConnector("finance", "finance-documents"),
                     SharePointConnector("finance", site_id="FINANCE_SITE_ID")],
    "legal":        [MinIOConnector("legal", "legal-documents"),
                     ConfluenceConnector("legal", space_key="LEGAL")],
    "it":           [MinIOConnector("it", "it-documents"),
                     ConfluenceConnector("it", space_key="IT")],
    "compliance":   [MinIOConnector("compliance", "compliance-documents")],
    "travel":       [MinIOConnector("travel", "travel-documents")],
    "procurement":  [MinIOConnector("procurement", "procurement-documents")],
    "admin":        [MinIOConnector("admin", "admin-documents")],
}
```

---

## Approach 6 — Scheduled Full + Incremental Sync (APScheduler)

Run in the FastAPI startup lifecycle or as a separate sync service:

```python
# sync_scheduler.py
from apscheduler.schedulers.asyncio import AsyncIOScheduler

scheduler = AsyncIOScheduler()

@scheduler.scheduled_job("interval", minutes=15, id="incremental_sync")
async def incremental_sync():
    """Sync only changes since last run — runs every 15 minutes."""
    for department, connectors in CONNECTOR_REGISTRY.items():
        last_sync = await db.get_last_sync_time(department)
        for connector in connectors:
            async for event in connector.get_changes(since=last_sync):
                await enqueue_ingestion(event)
        await db.set_last_sync_time(department, datetime.utcnow())

@scheduler.scheduled_job("cron", hour=2, minute=0, id="full_sync")
async def nightly_full_sync():
    """Full re-index nightly at 2am — catches anything missed."""
    for department, connectors in CONNECTOR_REGISTRY.items():
        for connector in connectors:
            async for event in connector.full_sync():
                await enqueue_ingestion(event)
```

---

## Approach 7 — LlamaIndex / LangChain Pre-Built Loaders

Use battle-tested connectors from LlamaIndex Hub instead of building from scratch.

```python
# pip install llama-index-readers-sharepoint
# pip install llama-index-readers-confluence
# pip install llama-index-readers-s3

from llama_index.readers.sharepoint import SharePointReader
from llama_index.readers.confluence import ConfluenceReader
from llama_index.readers.s3 import S3Reader

# SharePoint
loader = SharePointReader(
    client_id=os.getenv("SP_CLIENT_ID"),
    client_secret=os.getenv("SP_CLIENT_SECRET"),
    tenant_id=os.getenv("SP_TENANT_ID"),
)
docs = loader.load_data(
    sharepoint_site_name="HR",
    sharepoint_folder_path="/Shared Documents/Policies",
    file_extns=[".pdf", ".docx"]
)

# Confluence
loader = ConfluenceReader(base_url="https://company.atlassian.net/wiki")
docs = loader.load_data(space_key="HR", include_attachments=True)

# S3 / MinIO (same SDK)
loader = S3Reader(
    bucket="hr-documents",
    key_prefix="policies/",
    aws_access_id="minioadmin",
    aws_access_secret="minioadmin",
    s3_endpoint_url="http://localhost:9000",
)
docs = loader.load_data()
```

**Pros:** 200+ pre-built readers (Notion, Google Drive, Jira, Slack, GitHub, databases).  
**Cons:** Less control over chunking/metadata, may need wrapping for deduplication.

---

## Deduplication Strategy

Critical when the same document exists in multiple sources or is re-uploaded.

```python
def compute_document_id(source_system: str, source_path: str, content: bytes) -> str:
    """
    Stable ID: content hash ensures same file from two sources = one entry.
    Use source-based ID if you want per-source tracking instead.
    """
    content_hash = hashlib.sha256(content).hexdigest()[:16]
    return f"{source_system}:{source_path}:{content_hash}"

async def upsert_to_chroma(event: DocumentEvent, chunks: list[str], embeddings: list[list[float]]):
    """
    Upsert (not add) — write to the department-specific collection.
    First delete old chunks for this document, then add new ones.
    """
    collection_name = f"{event.department}_docs"   # hr_docs, finance_docs, etc.
    collection = chroma_client.get_or_create_collection(collection_name)

    # Delete existing chunks for this document
    existing = collection.get(where={"document_id": event.document_id})
    if existing["ids"]:
        collection.delete(ids=existing["ids"])

    # Add new chunks
    collection.add(
        ids=[f"{event.document_id}:chunk:{i}" for i in range(len(chunks))],
        documents=chunks,
        embeddings=embeddings,
        metadatas=[{
            "document_id": event.document_id,
            "file_name": event.file_name,
            "department": event.department,
            "source_system": event.source_system,
            "source_url": event.source_url,
            "author": event.author or "",
            "last_modified": event.last_modified.isoformat(),
            "chunk_index": i,
        } for i in range(len(chunks))]
    )
```

---

## Recommended Architecture for This Project

Given your current stack (FastAPI + ChromaDB + PostgreSQL + MinIO), here is the phased rollout:

### Phase 1 — Quick Win (1–2 days)
Enable **MinIO bucket notifications** → webhook → background ingestion. Create one MinIO bucket and one ChromaDB collection per department from day one.

```
hr-documents bucket   → webhook → ingest → hr_docs collection
finance-documents     → webhook → ingest → finance_docs collection
...
```

### Phase 2 — Connector Framework (1 week)
Implement `BaseConnector` + `ConnectorRegistry`. Add `MinIOConnector` and `SharePointConnector`. Workers write to the department collection (`event.department + "_docs"`). Add federated search so cross-department queries fan out in parallel.

### Phase 3 — Queue-Based Workers (1–2 weeks)
Replace `BackgroundTasks` with **RabbitMQ** (priority queues + DLQ). Run 4 worker replicas. Add retry logic and per-document status tracking in PostgreSQL.

### Phase 4 — Additional Connectors (ongoing)
Add Confluence, Google Drive, Jira, GitHub, email using LlamaIndex readers wrapped in the `BaseConnector` interface.

### Phase 5 — Multi-Instance ChromaDB (when needed)
Split to one ChromaDB container per department when any collection exceeds 1M chunks or query p95 latency breaches your SLA. Only the client connection map changes — connector, queue, and worker code is untouched.

---

## Docker Compose Extensions Needed

```yaml
# Add to docker-compose.yml

  rabbitmq:
    image: rabbitmq:3-management
    container_name: rag-rabbitmq
    restart: unless-stopped
    ports:
      - "5672:5672"     # AMQP
      - "15672:15672"   # Management UI — http://localhost:15672
    environment:
      RABBITMQ_DEFAULT_USER: rag_user
      RABBITMQ_DEFAULT_PASS: rag_pass
    volumes:
      - rabbitmq_data:/var/lib/rabbitmq

  sync-worker:
    build:
      context: ./backend
    container_name: rag-sync-worker
    restart: unless-stopped
    command: python -m app.workers.ingestion_worker
    env_file:
      - ./backend/.env
    environment:
      RABBITMQ_URL: amqp://rag_user:rag_pass@rabbitmq:5672/
      CHROMA_HOST: chromadb
      DATABASE_URL: postgresql+psycopg://rag_user:rag_password@postgres:5432/rag_db
    depends_on:
      - rabbitmq
      - chromadb
      - postgres
    deploy:
      replicas: 4   # Scale horizontally — each worker handles one doc at a time (prefetch=1)

  sync-scheduler:
    build:
      context: ./backend
    container_name: rag-sync-scheduler
    restart: unless-stopped
    command: python -m app.workers.sync_scheduler
    env_file:
      - ./backend/.env
    depends_on:
      - rabbitmq
      - postgres

volumes:
  rabbitmq_data:
```

**Per-department MinIO buckets to create at startup:**
```bash
mc mb local/hr-documents
mc mb local/finance-documents
mc mb local/legal-documents
mc mb local/it-documents
mc mb local/compliance-documents
mc mb local/travel-documents
mc mb local/procurement-documents
mc mb local/admin-documents
```

ChromaDB collections (`hr_docs`, `finance_docs`, etc.) are created automatically by `get_or_create_collection()` when the first document for each department is ingested — no manual setup needed.

---

## Environment Variables Needed

```env
# MinIO
MINIO_ENDPOINT=http://minio:9000
MINIO_ACCESS_KEY=minioadmin
MINIO_SECRET_KEY=minioadmin
MINIO_BUCKET=rag-documents

# SharePoint / Microsoft Graph
SP_TENANT_ID=
SP_CLIENT_ID=
SP_CLIENT_SECRET=
SP_HR_SITE_ID=
SP_FINANCE_SITE_ID=

# Confluence / Atlassian
CONFLUENCE_URL=https://company.atlassian.net/wiki
CONFLUENCE_TOKEN=

# Google Drive
GOOGLE_SERVICE_ACCOUNT_JSON=

# Queue
REDIS_URL=redis://redis:6379/0
INGESTION_QUEUE_NAME=ingestion:queue
INGESTION_WORKER_CONCURRENCY=4

# Sync schedule
INCREMENTAL_SYNC_INTERVAL_MINUTES=15
FULL_SYNC_CRON=0 2 * * *
```

---

## Summary Comparison

| Approach | Latency | Complexity | Scale | Best For |
|---|---|---|---|---|
| Manual Upload (current) | On demand | Low | Low | Ad-hoc, demos |
| MinIO Webhooks | Real-time (<1s) | Low | Medium | MinIO-first orgs |
| SharePoint Delta Poll | 5–30 min | Medium | Medium | Microsoft 365 shops |
| SharePoint Webhooks | Real-time | Medium | Medium | M365 + low latency |
| Redis Streams + Workers | Near real-time | Medium | High | 10k–500k docs |
| Celery + RabbitMQ | Near real-time | Medium | High | Existing Celery users |
| Apache Kafka | Real-time | High | Very High | 500k+ docs/day |
| LlamaIndex Readers | Poll-based | Low | Medium | Rapid prototyping |
| Connector Framework | Configurable | Medium | High | Long-term, extensible |

**Recommended path:** MinIO Webhooks (Phase 1) → Connector Framework + Redis Streams (Phase 2) → LlamaIndex readers for additional sources (Phase 3).
