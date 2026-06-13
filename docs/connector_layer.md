# Connector Layer — Architecture & Implementation

> Normalises all document sources into a single `DocumentEvent` format
> so the queue and workers never need to know which source a file came from.

---

## Role in the Architecture

```
┌──────────────────────────────────────────────────────────────┐
│  SOURCE SYSTEMS                                              │
│  MinIO  │  SharePoint  │  Confluence  │  Google Drive  │ …  │
└────┬────┴──────┬────────┴──────┬───────┴────────┬───────┘    │
     │           │               │                │             │
     ▼           ▼               ▼                ▼             │
┌──────────────────────────────────────────────────────────────┐
│  CONNECTOR LAYER  (app/connectors/)                          │
│  BaseConnector + per-source implementations                  │
│  • Push path: webhook fires → connector normalises → queue   │
│  • Pull path: scheduler polls → connector normalises → queue │
└─────────────────────────┬────────────────────────────────────┘
                          │  DocumentEvent (metadata only)
                          ▼
                       RabbitMQ
                          │
                          ▼
                       Workers → ChromaDB
```

The connector layer has **one job**: turn source-specific change events into a normalised `DocumentEvent` and put them on the queue. It never does parsing, chunking, or embedding.

---

## Push vs Pull

| Mode | Description | Used for |
|---|---|---|
| **Push** | Source fires webhook → connector normalises → queues immediately | MinIO (native), SharePoint webhooks, Confluence webhooks |
| **Pull** | Scheduler wakes up → connector asks "what changed?" → queues delta | Legacy systems, SFTP, sources without webhook support |

Push is the primary path. Pull is the safety net — used only when a source cannot send webhooks or as a nightly catch-up to recover missed events.

---

## Project Structure

```
backend/app/connectors/
  __init__.py
  base.py              # DocumentEvent dataclass + BaseConnector ABC
  minio_connector.py   # MinIOConnector (pull-based catch-up)
  registry.py          # CONNECTOR_REGISTRY — maps dept → list of connectors
```

---

## `DocumentEvent` — the normalised payload

Every source, every event type, always produces a `DocumentEvent`. This is the only thing the queue and workers ever see.

```python
@dataclass
class DocumentEvent:
    document_id: str        # PostgreSQL DocumentRecord.id (UUID)
    bucket: str             # MinIO bucket: "hr-documents"
    object_key: str         # Object path: "documents/2024_leave.pdf"
    department: str         # "hr" | "finance" | "legal" | ...
    source_system: str      # "minio" | "sharepoint" | "confluence"
    event_type: str         # "create" | "update" | "delete"
    content_type: str       # "application/pdf"
    size_bytes: int
    source_url: str         # "minio://hr-documents/documents/leave.pdf"
    author: str
    permissions: list[str]  # ["HR-All", "HR-Managers"] for RBAC
    priority: str           # "high" | "normal" | "low"
    enqueued_at: str        # ISO timestamp set by publisher
```

**Key principle:** `DocumentEvent` contains no file bytes. Workers fetch the actual file from MinIO using `bucket` + `object_key` at processing time. The queue only carries this lightweight metadata pointer.

---

## `BaseConnector` — the interface

```python
class BaseConnector(ABC):
    department: str
    source_system: str

    @abstractmethod
    async def get_changes(self, since: datetime | None = None) -> AsyncIterator[DocumentEvent]:
        """Yield events for new/modified/deleted documents since `since`.
        Pass since=None for a full sync (initial index).
        """
        ...

    async def full_sync(self) -> AsyncIterator[DocumentEvent]:
        async for event in self.get_changes(since=None):
            yield event
```

---

## `MinIOConnector` — pull-based catch-up

```python
class MinIOConnector(BaseConnector):
    source_system = "minio"

    def __init__(self, department: str, bucket: str):
        ...

    async def get_changes(self, since: datetime | None = None) -> AsyncIterator[DocumentEvent]:
        objects = self.client.list_objects(self.bucket, recursive=True)
        for obj in objects:
            if since and obj.last_modified <= since:
                continue
            yield DocumentEvent(
                bucket=self.bucket,
                object_key=obj.object_name,
                department=self.department,
                source_system="minio",
                event_type="create",
                ...
            )
```

**Note:** MinIO's primary event delivery is through webhooks (push), not this connector. The `MinIOConnector` is used only for full-sync and incremental polling catch-up runs.

---

## `CONNECTOR_REGISTRY` — maps departments to connectors

```python
# app/connectors/registry.py
CONNECTOR_REGISTRY: dict[str, list[BaseConnector]] = {
    "hr":          [MinIOConnector("hr",         "hr-documents")],
    "finance":     [MinIOConnector("finance",    "finance-documents")],
    "legal":       [MinIOConnector("legal",      "legal-documents")],
    "it":          [MinIOConnector("it",         "it-documents")],
    "compliance":  [MinIOConnector("compliance", "compliance-documents")],
    "travel":      [MinIOConnector("travel",     "travel-documents")],
    "procurement": [MinIOConnector("procurement","procurement-documents")],
    "admin":       [MinIOConnector("admin",      "admin-documents")],
    "general":     [MinIOConnector("general",    "rag-documents")],
}
```

Each department can have **multiple connectors** — MinIO + SharePoint + Confluence all in the same list. Workers and schedulers iterate the registry without knowing which sources exist.

---

## How to Add a New Source (e.g. SharePoint)

**Step 1 — Create the connector:**
```python
# app/connectors/sharepoint_connector.py
class SharePointConnector(BaseConnector):
    source_system = "sharepoint"

    def __init__(self, department: str, site_id: str):
        self.department = department
        self.site_id = site_id

    async def get_changes(self, since: datetime | None = None) -> AsyncIterator[DocumentEvent]:
        delta_token = await db.get_delta_token(self.department)
        items = await self.graph_client.get_delta(delta_token)
        for item in items:
            if item.deleted:
                yield DocumentEvent(
                    document_id=f"sharepoint:{item.id}",
                    event_type="delete", ...
                )
            else:
                content = await self.graph_client.download(item.id)
                # Upload to MinIO so the standard worker path handles it
                bucket = department_to_bucket(self.department)
                minio_client.put_object(bucket, item.name, content, ...)
                # Worker picks it up via MinIO webhook automatically
```

**Step 2 — Register in registry.py:**
```python
from app.connectors.sharepoint_connector import SharePointConnector

CONNECTOR_REGISTRY["hr"].append(
    SharePointConnector("hr", site_id=os.getenv("SP_HR_SITE_ID"))
)
```

That's it. No changes to the queue, worker, or any other layer.

---

## Bucket ↔ Department Mapping

```python
# app/connectors/minio_connector.py

def bucket_to_department(bucket: str) -> str:
    # "hr-documents"  → "hr"
    # "rag-documents" → "general"
    if bucket == "rag-documents":
        return "general"
    return bucket.replace("-documents", "")

def department_to_bucket(department: str) -> str:
    # "hr"      → "hr-documents"
    # "general" → "rag-documents"
    return DEPT_BUCKET_MAP.get(department, "rag-documents")
```

---

## Incremental Sync Scheduler (future)

For pull-based connectors, add a scheduler that runs every 15 minutes:

```python
# app/workers/sync_scheduler.py
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from app.connectors.registry import CONNECTOR_REGISTRY

scheduler = AsyncIOScheduler()

@scheduler.scheduled_job("interval", minutes=15)
async def incremental_sync():
    for department, connectors in CONNECTOR_REGISTRY.items():
        last_sync = await db.get_last_sync_time(department)
        for connector in connectors:
            async for event in connector.get_changes(since=last_sync):
                await enqueue_ingestion(event)
        await db.set_last_sync_time(department, datetime.utcnow())
```

This runs alongside the FastAPI app or as a separate docker-compose service. MinIO-based sources don't need this (webhooks handle real-time) — it's primarily for SharePoint, Confluence, or any pull-only source.

---

## Permission-Aware Ingestion (future)

When connecting to permission-controlled sources (SharePoint, Confluence with space restrictions):

1. Connector fetches document ACLs alongside content
2. Stores them in `DocumentEvent.permissions`: `["HR-All", "HR-Managers"]`
3. Worker stores permissions as ChromaDB chunk metadata
4. At query time, agents filter: `where={"permissions": {"$in": user_groups}}`

This enables per-user document visibility without duplicating data.
