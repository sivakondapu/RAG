# Technology Stack Decision Guide

> Decisions made during architecture design of the Enterprise RAG Knowledge Platform.
> Each section captures the question, the options considered, and the rationale for the final choice.

---

## 1. Document Ingestion Flow

**Q: When a file is loaded into MinIO, does it send metadata to a queue, and then do we use LlamaIndex adapters to fetch the file and ingest into ChromaDB?**

**A: Yes. The exact flow is:**

```
MinIO bucket (PUT event)
  → MinIO webhook → POST /api/v1/sync/minio
  → FastAPI pushes only metadata to queue:
      { bucket: "hr-documents", key: "policies/leave.pdf",
        department: "hr", event: "create" }
  → Worker pops metadata from queue
  → Uses S3Reader (LlamaIndex) or MinIO SDK to fetch actual file bytes
  → Parse → Chunk → Embed → Upsert to ChromaDB
```

**Key principle — queue carries metadata only, never file bytes:**
- A PDF can be 50MB — you never put that on a queue
- Worker fetches the file on-demand from the source at ingestion time
- If the worker crashes mid-ingest, it can re-fetch the file fresh (idempotent retry)
- The same pattern works for every source — SharePoint, Confluence, Google Drive — the queue always carries a lightweight pointer, the adapter fetches the actual content

**When to use LlamaIndex readers vs direct SDK:**
- **MinIO / S3** — use the MinIO Python SDK directly. Simpler, already in your stack.
- **SharePoint, Confluence, Google Drive, Notion, Jira** — use LlamaIndex readers. Auth complexity and API pagination are already handled.

---

## 2. Connector Layer Role

**Q: What is the role of the Connector Layer (Source Adapters — pull/push, delta-aware, permission-aware)?**

**A: The Connector Layer sits between source systems and the queue. Its job is to answer: "What has changed since I last checked, and where can I find it?"**

### Push vs Pull

| Mode | How it works | When to use |
|---|---|---|
| **Push** | Source notifies the connector (webhook). Connector normalises and queues the event. Connector is passive. | MinIO, SharePoint, Confluence — any source that supports webhooks |
| **Pull** | Connector wakes up on a schedule, asks "what changed?", queues those events. Connector is active. | Legacy systems, SFTP folders, on-prem systems that cannot send webhooks |

**Push is the primary path. Pull is the fallback** for sources that don't support webhooks or as a safety net to catch missed notifications.

### Delta-aware

Connectors store a **cursor** after each sync (SharePoint delta token, MinIO `last_modified` timestamp, Confluence `lastModified` date) in PostgreSQL. The next sync starts from that cursor — only new/modified/deleted documents flow through. Never re-ingests the entire source.

### Permission-aware

SharePoint and other enterprise sources have user/group ACLs. The connector fetches permissions alongside content and stores them as metadata in ChromaDB:
```json
{ "permissions": ["HR-All", "HR-Managers"] }
```
Agents can then filter results by the querying user's groups at retrieval time.

### Normalisation — the most important role

Every source speaks a different language. The connector normalises all of them into a single `DocumentEvent`:

```
SharePoint  { id, name, lastModifiedBy, lastModifiedDateTime, webUrl }
MinIO       { object_name, last_modified, etag, size, content_type }
Confluence  { id, title, version.when, space.key, _links.webui }

All become → DocumentEvent {
               document_id, file_name, content, department,
               source_system, source_url, author,
               last_modified, permissions
             }
```

The queue and workers only ever see `DocumentEvent`. Adding a new source means writing one new connector class — nothing else changes downstream.

---

## 3. Message Queue Selection

**Q: Ignoring what is already in the stack, which queue system is best purely for RAG ingestion workloads?**

### RAG-specific queue requirements

- **Bursty ingestion** — someone uploads 500 HR docs at once
- **Long-running tasks** — a single PDF can take 30–60 seconds to parse, OCR, chunk, and embed
- **Priority** — a compliance doc should jump ahead of a bulk re-index job
- **Visibility** — the UI needs to show which documents are queued, processing, or failed
- **Reliability** — a failed ingest should not silently disappear

### Options considered

**Redis Streams**
- Pros: Lightweight, consumer groups, persistent, at-least-once delivery
- Cons: No native priority queues — you'd need multiple streams and a custom scheduler. Manual `XPENDING` management for long-running tasks. Dead letter handling is manual.
- Verdict: Good general-purpose queue, not ideal when priority and DLQ are needed natively

**Apache Kafka**
- Pros: Extremely high throughput, event replay, audit trail
- Cons: Built for 500k+ events/day and distributed teams. Heavy operational overhead. Far too complex for a single enterprise knowledge platform.
- Verdict: Overkill. Graduate to this only when workers consistently fall behind at 10+ departments × 5+ sources.

**Celery**
- Not a queue — it is a task framework that sits on top of Redis or RabbitMQ. Adds abstraction without solving the underlying queue selection problem.
- Verdict: Evaluate after choosing a broker, not instead of it.

**PostgreSQL (SKIP LOCKED)**
- Tempting because it is already in the stack. Uses `SELECT FOR UPDATE SKIP LOCKED` in a polling loop.
- Cons: Polling-based under the hood — not true event-driven. Adds load to the primary database. No priority, no DLQ.
- Verdict: Acceptable for very low volume prototypes. Not for production ingestion.

**RabbitMQ** ✅ Recommended
- Native priority queues per queue
- Native dead letter exchange (DLX) — failed messages automatically route to a DLQ
- Configurable `ack_timeout` — critical for 30–60 second embedding tasks
- Built-in management UI (port 15672) — see queue depth, processing rate, failed messages without building anything
- `prefetch_count=1` — worker does not take a second message until the first is fully indexed into ChromaDB
- Right-sized for 1k–100k documents/day

### Final choice: RabbitMQ

**Queue topology:**
```
exchange: rag.ingestion (topic exchange)
  ingestion.high   → rag.queue.high    (compliance docs, manual uploads — user is waiting)
  ingestion.normal → rag.queue.normal  (webhook-triggered syncs)
  ingestion.low    → rag.queue.low     (nightly full re-index, bulk imports)
  ingestion.failed → rag.queue.dlq     (dead letter — inspect and republish)
```

### Comparison summary

| Requirement | RabbitMQ | Redis Streams | Kafka | PostgreSQL |
|---|---|---|---|---|
| Priority queues | Native | Manual | Manual | No |
| Dead letter queue | Native | Manual | Manual | No |
| Long task ACK timeout | Configurable | Manual XPENDING | Complex | No |
| Management UI | Built-in | Separate tool | Separate tool | pgAdmin |
| RAG scale (1k–100k docs) | Perfect fit | Works | Overkill | Low volume only |
| Ops complexity | Low | Very low | High | Very low |

**When to graduate to Kafka:** ingestion workers are consistently falling behind, you have 10+ departments each with 5+ active sources pushing real-time changes, and you need event replay for audit or reprocessing. The connector and worker code does not need to change — only the broker is swapped.

---

## 4. ChromaDB as Single Source of Truth

**Q: We need auto-sync to ChromaDB which is the single source of truth for agents.**

**Principle:** ChromaDB holds the canonical vector representation of all enterprise knowledge. No agent queries any source system directly — every retrieval goes through ChromaDB.

**Implications:**
- Every connector must eventually write to ChromaDB via the ingestion worker
- Deletions in source systems must propagate — connector detects delete event → worker removes chunks from ChromaDB
- Deduplication by `document_id` (content hash) ensures the same file from two sources creates one entry, not two
- Metadata stored alongside vectors (`department`, `source_system`, `permissions`) enables filtered retrieval per agent or per user

---

## 5. ChromaDB Collection Strategy

**Q: If all content is written to one ChromaDB collection, won't that cause latency in getting answers?**

**A: Yes. One massive collection degrades query performance as it grows. The fix is one collection per department, not one global collection.**

### The problem with a single collection

ChromaDB uses an HNSW index for similarity search. As the collection grows:
- Search time increases (even though HNSW is `O(log n)`, metadata filtering degrades it further)
- A Finance agent query has to search through HR, Legal, IT, and all other department vectors — wasteful
- Concurrent ingestion and queries on a single collection create contention

### Recommended: One collection per department

```
chromadb instance (single)
  ├── collection: hr_docs
  ├── collection: finance_docs
  ├── collection: legal_docs
  ├── collection: it_docs
  ├── collection: compliance_docs
  ├── collection: travel_docs
  ├── collection: procurement_docs
  └── collection: admin_docs
```

**Benefits:**
- Each query hits a much smaller HNSW index → faster similarity search
- HR agent only queries `hr_docs` — 7 other collections are untouched
- Collections are independent — ingesting into `finance_docs` doesn't block `hr_docs` reads
- Still a single ChromaDB instance — no extra operational overhead

### Cross-department queries — Federated Search

When a query spans multiple departments (e.g. *"what is the travel reimbursement approval process?"* touches Travel + Finance + Procurement):

```
User query
  → Router Agent identifies relevant departments: [travel, finance, procurement]
  → Fan out parallel queries to 3 collections simultaneously
  → Merge + re-rank results by relevance score
  → Single answer returned to user
```

```python
async def federated_query(question: str, departments: list[str], top_k: int = 5):
    tasks = [
        query_collection(f"{dept}_docs", question, top_k)
        for dept in departments
    ]
    results = await asyncio.gather(*tasks)   # parallel — latency = slowest single query, not sum
    return merge_and_rerank(results, top_k)
```

Latency = slowest single collection query, not the sum of all. Federated search does not add meaningful latency for 3–4 collections in parallel.

### Worker writes to the correct collection

```python
async def upsert_to_chroma(event: DocumentEvent, chunks, embeddings):
    collection_name = f"{event.department}_docs"   # hr_docs, finance_docs, etc.
    collection = chroma_client.get_or_create_collection(collection_name)
    collection.upsert(...)
```

---

## 6. When to Choose Multiple ChromaDB Instances

**Q: When does one ChromaDB instance with multiple collections stop being enough?**

### Stay on a single instance when:
- Total chunks across all collections < 5 million
- Query latency is under your SLA (typically < 500ms p95)
- All departments are in the same region / data residency zone
- You don't need per-department independent scaling or failover

### Move to multiple ChromaDB instances when:

| Trigger | Why it forces a split |
|---|---|
| A single department collection exceeds 1M chunks | HNSW index rebuild time and memory footprint becomes a problem |
| Query p95 latency > 500ms despite collection split | Single instance CPU/memory is saturated |
| Departments have different data residency requirements | EU legal data cannot sit on same host as US HR data |
| A department needs independent availability SLA | One dept's heavy ingestion should not affect another dept's query latency |
| Security team requires hard isolation | Shared process = shared memory = theoretical data bleed risk |

### Multi-instance topology

```
chromadb-hr        (port 8001)  ← HR agents query only this
chromadb-finance   (port 8002)  ← Finance agents query only this
chromadb-legal     (port 8003)  ← Legal agents query only this
chromadb-shared    (port 8004)  ← Cross-department federated queries
```

**How federated search changes:** instead of querying multiple collections on one instance, the router queries multiple instances in parallel. The `BaseRetriever` abstraction handles this — callers don't change.

```python
CHROMA_INSTANCES = {
    "hr":         ChromaClient("chromadb-hr:8001"),
    "finance":    ChromaClient("chromadb-finance:8002"),
    "legal":      ChromaClient("chromadb-legal:8003"),
}

async def federated_query(question: str, departments: list[str], top_k: int = 5):
    tasks = [
        CHROMA_INSTANCES[dept].query(question, top_k)
        for dept in departments
    ]
    return merge_and_rerank(await asyncio.gather(*tasks), top_k)
```

### Scaling decision ladder

```
Stage 1 — Single ChromaDB, single collection "enterprise_rag_docs"
  ↓ when: query latency degrades or you add departments
Stage 2 — Single ChromaDB, one collection per department   ← Start here
  ↓ when: any collection > 1M chunks OR latency SLA breached
Stage 3 — Multiple ChromaDB instances, one per department
  ↓ when: data residency / compliance / independent availability required
Stage 4 — Distributed vector DB (Weaviate / Qdrant cluster)
          cross-region replication, horizontal sharding, enterprise SLAs
```

**Start at Stage 2.** Moving from Stage 2 → 3 only requires changing the client connection map — the connector, queue, and worker code does not change at all.

---

## Architecture Decision Summary

| Layer | Technology | Rationale |
|---|---|---|
| Object storage (primary) | MinIO | Already in stack, S3-compatible, supports bucket event notifications |
| External sources | SharePoint, Confluence, Google Drive | Via LlamaIndex readers wrapped in connector adapters |
| Connector layer | Custom `BaseConnector` + registry | Normalises all sources to `DocumentEvent`, isolates source-specific logic |
| Message queue | RabbitMQ | Native priority, DLQ, ACK timeout — purpose-built for task queues |
| Ingestion workers | FastAPI background + Python workers | Fetch → Parse → Chunk → Embed → Upsert |
| Vector store | ChromaDB (one collection per dept) | Per-dept collections keep index small; federated search for cross-dept queries |
| Metadata store | PostgreSQL | Sync cursors, document status, audit log, permissions |
