# PostgreSQL — Role and Schema Reference

> Enterprise RAG Platform — Database Architecture

Last updated: June 13, 2026

---

## Two Databases, Two Jobs

The platform uses two databases with completely separate responsibilities. They never share data directly.

| | PostgreSQL | ChromaDB |
|---|---|---|
| **What it stores** | Document metadata, processing status, audit logs, access control records | Vector embeddings + chunk text |
| **Purpose** | Operational state — who uploaded what, what stage it's in, who queried what | Semantic search — find relevant text by meaning |
| **Query language** | SQL (via SQLAlchemy ORM) | Vector distance (cosine / L2) + metadata filters |
| **Persistence** | Source of truth for document lifecycle | Derived data — can be rebuilt by re-ingesting from MinIO |
| **Access pattern** | Frequent single-row lookups and status updates | Bulk embedding searches at query time |
| **When it's read** | Every upload, every webhook event, every chat query (audit write) | Every chat query (vector search) |

**Rule of thumb:** If it can be answered with a SQL `WHERE` clause, it belongs in PostgreSQL. If it needs semantic similarity, it belongs in ChromaDB.

---

## Tables

### `documents`

Tracks every document uploaded or detected via MinIO webhook from registration through to indexed state. One row per document file.

```sql
CREATE TABLE documents (
    id              VARCHAR(36)   PRIMARY KEY,          -- UUID
    file_name       VARCHAR(255)  NOT NULL,              -- original filename
    object_key      VARCHAR(512)  UNIQUE NOT NULL,       -- MinIO object path (bucket/filename)
    content_type    VARCHAR(255),                        -- MIME type
    size_bytes      INTEGER       DEFAULT 0,
    status          VARCHAR(32)   DEFAULT 'uploaded',    -- see lifecycle below
    is_synthetic    BOOLEAN       DEFAULT FALSE,         -- demo dataset flag
    parsed_documents INTEGER      DEFAULT 0,             -- pages/sub-docs after parsing
    chunked_documents INTEGER     DEFAULT 0,             -- chunks created and indexed
    minio_bucket    VARCHAR(255),                        -- source bucket name
    department      VARCHAR(64),                         -- hr | finance | legal | it | ...
    allowed_groups  VARCHAR(512)  DEFAULT '*',           -- '*' or '|hr|finance|' format
    error_message   TEXT,                                -- populated on status=failed
    created_at      TIMESTAMPTZ   DEFAULT now(),
    updated_at      TIMESTAMPTZ   DEFAULT now(),
    indexed_at      TIMESTAMPTZ                          -- set when status→indexed
);
```

**Indexes:** `file_name`, `object_key` (unique), `status`, `is_synthetic`, `minio_bucket`, `department`

#### Document lifecycle (status field)

```
          ┌────────────┐
          │  uploaded  │  ← created on POST /api/v1/documents/upload
          └─────┬──────┘    or MinIO webhook PUT event
                │
                │  worker picks up the job from RabbitMQ
                ▼
          ┌────────────┐
          │   queued   │  ← mark_queued() called when message is dequeued
          └─────┬──────┘
                │
          ┌─────┴──────┐
          │            │
          ▼            ▼
    ┌──────────┐  ┌──────────┐
    │ indexed  │  │  failed  │  ← mark_indexed() or mark_failed()
    └──────────┘  └──────────┘
          │
          │  DELETE /api/v1/documents/{id}
          ▼
    ┌──────────┐
    │ deleted  │  ← mark_deleted() — soft delete, row kept for audit
    └──────────┘
```

**Why `uploaded` → `queued` is a two-step transition:**
- `uploaded` means "file is in MinIO, message published to RabbitMQ"
- `queued` means "worker has dequeued the message and is actively processing"
- If a worker crashes after dequeue but before `mark_indexed()`, the document stays `queued` indefinitely — this is how stuck documents are detected in observability

#### `allowed_groups` format

Stored as a pipe-delimited string to support ChromaDB `$contains` filtering without SQL joins:

| Value | Meaning |
|---|---|
| `*` | Accessible to all authenticated users |
| `\|hr\|` | HR group members only |
| `\|hr\|finance\|` | HR or Finance group members |

The pipe wrapping prevents substring false matches — `$contains: "|hr|"` will not match `|procurement|`.

---

### `query_audit_log`

Permanent record of every chat query. Written synchronously after each query completes. Used for compliance, observability, and debugging access control issues.

```sql
CREATE TABLE query_audit_log (
    id                 VARCHAR(36)   PRIMARY KEY,
    created_at         TIMESTAMPTZ   DEFAULT now(),

    -- Who
    user_id            VARCHAR(255)  NOT NULL,           -- Clerk user ID
    user_email         VARCHAR(255),
    user_groups        TEXT          DEFAULT '[]',        -- JSON: '["hr","finance"]'
    ip_address         VARCHAR(45),                      -- IPv4 or IPv6

    -- What
    question           TEXT          NOT NULL,
    collection         VARCHAR(255),                     -- ChromaDB collection searched

    -- Retrieval
    chunks_count       INTEGER       DEFAULT 0,
    document_sources   TEXT          DEFAULT '[]',        -- JSON: unique source filenames

    -- Permission
    permission_denied  BOOLEAN       DEFAULT FALSE,
    permission_reason  TEXT,                             -- why access was denied

    -- Response
    llm_mode           VARCHAR(100),                     -- 'openai:gpt-4o-mini' etc.
    answer_length      INTEGER       DEFAULT 0,
    duration_ms        FLOAT                             -- total query wall time
);
```

**Indexes:** `created_at`, `user_id`, `permission_denied`

**Complementary JSON file:** Every row in `query_audit_log` has a matching file in `responses/YYYYMMDD_HHMMSS_mmm_{user_id}.json`. The JSON file contains the full retrieved chunk text, exact ChromaDB filter, and (when the LangGraph pipeline is active) the complete `pipeline_trace` array showing what each node did. The DB row is optimised for SQL queries; the JSON file is optimised for human debugging.

---

## Repository Layer

All database access goes through the `DocumentRepository` class — no raw SQL in routes or workers.

```
backend/app/
  db/
    models.py         ← SQLAlchemy ORM models (DocumentRecord, QueryAuditLog)
    session.py        ← engine factory, init_db(), get_db_session()
  services/
    document_repository.py  ← all document CRUD operations
  core/
    audit.py          ← QueryAudit: dual-sink write (DB + JSON file)
```

### `DocumentRepository` methods

| Method | When called | Status transition |
|---|---|---|
| `create_document()` | POST /upload or MinIO webhook | → `uploaded` |
| `mark_queued()` | Worker dequeues message | `uploaded` → `queued` |
| `mark_indexed()` | Worker finishes embed+index | `queued` → `indexed` |
| `mark_failed()` | Worker catches exception | `queued` → `failed` |
| `mark_deleted()` | DELETE /documents/{id} | `indexed` → `deleted` |
| `get_document()` | Worker fetches record by ID | read-only |
| `get_by_bucket_and_key()` | MinIO webhook dedup check | read-only |
| `list_documents()` | GET /sources, GET /collections | read-only |
| `update_allowed_groups()` | Admin permission update | in-place update |

### Session management

```python
# session.py
@lru_cache
def _get_engine() -> Engine:
    return create_engine(settings.database_url, pool_pre_ping=True)

@lru_cache
def _get_sessionmaker() -> sessionmaker:
    return sessionmaker(bind=_get_engine(), autoflush=False, autocommit=False)

def get_db_session() -> Session:
    return _get_sessionmaker()()
```

- `lru_cache` on engine and sessionmaker — one connection pool per process lifetime
- `pool_pre_ping=True` — validates connection health before each use (handles PostgreSQL idle timeout)
- Sessions are short-lived — opened per request, closed after each repository call via context manager
- SQLite is supported for local dev (`check_same_thread=False` applied automatically)

### Schema initialisation and migrations

`init_db()` is called at FastAPI startup. It does two things:

1. `Base.metadata.create_all()` — creates tables if they don't exist (idempotent)
2. `ALTER TABLE ... ADD COLUMN` loop — adds new columns to existing schemas without a migration framework

```python
# Idempotent column additions — safe to run on a live DB
for table, col, typedef in [
    ("documents", "minio_bucket",   "VARCHAR(255)"),
    ("documents", "department",     "VARCHAR(64)"),
    ("documents", "allowed_groups", "VARCHAR(512) NOT NULL DEFAULT '*'"),
]:
    try:
        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {typedef}"))
    except Exception:
        conn.rollback()   # column already exists — ignore
```

This avoids Alembic for a small schema. **When to add Alembic:** when a migration requires data transformation (not just adding a nullable column), or when the team size makes uncoordinated ALTER statements risky.

---

## API Endpoints that Read PostgreSQL

| Endpoint | Table | Purpose |
|---|---|---|
| `POST /api/v1/documents/upload` | `documents` (write) | Register new document |
| `GET /api/v1/sources` | `documents` (read) | List all documents for UI |
| `GET /api/v1/collections` | `documents` (read) | Doc counts grouped by department |
| `DELETE /api/v1/documents/{id}` | `documents` (write) | Soft-delete document |
| `POST /api/v1/sync/minio` | `documents` (read+write) | Webhook: dedup check + create |
| `GET /api/v1/audit/logs` | `query_audit_log` (read) | Admin: paginated query history |
| `GET /api/v1/audit/logs/{id}` | `query_audit_log` (read) | Admin: single query detail |

---

## Data Flow: Document Upload

```
User uploads file
      │
      ▼
POST /api/v1/documents/upload
  → store file in MinIO (object_key = dept/filename)
  → DocumentRepository.create_document()    ← PostgreSQL: status=uploaded
  → publish message to RabbitMQ

Worker dequeues message
  → DocumentRepository.mark_queued()        ← PostgreSQL: status=queued
  → download file from MinIO
  → parse → chunk → embed
  → ChromaVectorStore.add_documents()       ← ChromaDB: chunks + embeddings written
  → DocumentRepository.mark_indexed()       ← PostgreSQL: status=indexed, chunked_documents=N
```

## Data Flow: Chat Query

```
User asks question
      │
      ▼
POST /api/v1/chat
  → build where_filter from user_groups     ← PostgreSQL: no read (filter built from JWT)
  → ChromaVectorStore.similarity_search()   ← ChromaDB: vector search
  → LLM.answer()
  → QueryAudit.write()
      ├── INSERT INTO query_audit_log       ← PostgreSQL: compliance record
      └── write responses/{ts}_{uid}.json  ← filesystem: full debug snapshot
```

---

## Planned Future Tables

These will be added when the connector framework and LangGraph pipeline are implemented.

| Table | Purpose |
|---|---|
| `sync_cursors` | Per-connector sync state (delta tokens, last sync timestamps) — needed for SharePoint delta polling and incremental MinIO sync |
| `routing_index_entries` | Metadata for SME-contributed routing examples (sme_id, department, subdepartment, created_at) — the ChromaDB `routing_index` collection stores the embeddings; this table stores the provenance |
| `pipeline_traces` | Structured pipeline trace per query (pre_guardrail → sme_routing → retrieval → grade → judge → post_guardrail) — moves the trace out of the JSON file and into queryable SQL for analytics |

---

## Environment Variables

```env
# PostgreSQL connection
DATABASE_URL=postgresql+psycopg://rag_user:rag_password@postgres:5432/rag_db

# SQLite fallback for local dev without Docker
DATABASE_URL=sqlite:///./rag_local.db
```

The `psycopg` driver (v3) is used for PostgreSQL. SQLite works for local development and CI — `init_db()` detects the driver prefix and adjusts connection args accordingly.
