# Issues Encountered And Fixes

Last updated: June 13, 2026

## 1) Frontend upload failed with `413 Request Entity Too Large`

- Symptom:
  - Uploading PDF/files from the UI returned an HTML error page from Nginx.
- Root cause:
  - Frontend container (`nginx`) used default request body limit (~1 MB).
- Fix:
  - Increased Nginx upload limit in `frontend/nginx.conf` with `client_max_body_size 200m`.
  - Added proxy timeouts and disabled request buffering for large uploads.
  - Added a user-friendly 413 message in `frontend/src/api/client.ts`.

## 2) `.env` parsing failed for `CORS_ORIGINS`

- Symptom:
  - Backend settings initialization failed when `CORS_ORIGINS` was not JSON-array formatted.
- Root cause:
  - `list[str]` env parsing expected JSON string for arrays.
- Fix:
  - Switched `cors_origins` to string input and added robust parser in `Settings.cors_origins_list()` to support:
    - single URL
    - comma-separated URLs
    - JSON array format

## 3) First Docker build appeared “stuck”

- Symptom:
  - `docker compose build` seemed inactive for long periods.
- Root cause:
  - Large dependency downloads/builds (`opencv`, `onnxruntime`, `spacy`, `unstructured`, OCR libs).
- Fix:
  - Confirmed successful build completion.
  - Subsequent builds are much faster due to Docker layer caching.

## 4) OCR path dependency gaps in local runtime

- Symptom:
  - OCR-based ingestion failed in local runs when Tesseract was unavailable.
- Root cause:
  - Missing system OCR binary / optional parser dependencies.
- Fix:
  - Added OCR fallback path and Docker image now installs `tesseract-ocr`.
  - Added explicit fallback handling and error messages.

## 5) Query mode fallback behavior

- Symptom:
  - Querying could fail when LLM endpoint was not reachable.
- Root cause:
  - OpenAI/Ollama endpoint unavailable or not configured.
- Fix:
  - Added resilient fallback to retrieval-only response mode with context + sources.

## 6) `docker compose up --build` looked stuck again

- Symptom:
  - Command appeared frozen for long periods and CLI timed out.
- Root cause:
  - Docker build process continued in background after terminal timeout.
- Fix:
  - Increased command timeout and validated completion with `docker compose ps` and service logs.

## 7) Tailwind CSS build failed after UI migration

- Symptom:
  - Vite build failed with `border-slate-200 class does not exist`.
- Root cause:
  - Custom `slate` color key in `tailwind.config.ts` overrode Tailwind's default `slate` palette.
- Fix:
  - Renamed custom color key to `brandSlate` and retained default Tailwind color scale.

---

## 8) Full ingestion pipeline broken — documents uploaded to MinIO but never indexed into ChromaDB (June 13, 2026)

### Symptoms
- Uploading a document through the UI or dropping it directly into MinIO showed the file in the MinIO console.
- RabbitMQ management UI showed zero messages flowing through any queue.
- ChromaDB had no collections and no chunks.
- The Collections view in the frontend showed every department at 0 docs / 0 chunks.
- Document status in PostgreSQL stayed permanently at `queued` and never advanced to `indexed`.

### Root Cause 1 — RabbitMQ credentials mismatch (critical, primary cause)

In `docker-compose.yml`, the RabbitMQ service was initialised with a typo in the default username:

```yaml
rabbitmq:
  environment:
    RABBITMQ_DEFAULT_USER: c        # ← typo — should be "rag_user"
    RABBITMQ_DEFAULT_PASS: rag_pass
```

But every connection string in the stack used the correct intended username:

```yaml
RABBITMQ_URL: amqp://rag_user:rag_pass@rabbitmq:5672/
```

Because `RABBITMQ_DEFAULT_USER` only takes effect on **first initialisation** (when the data volume is empty), RabbitMQ was permanently holding user `c` in its volume. Every connection attempt using `rag_user` was rejected with an authentication error.

The backend caught this exception in its lifespan startup and silently degraded:

```python
except Exception as exc:
    logger.warning("RabbitMQ unavailable at startup...")
    app.state.rabbitmq_exchange = None   # ← exchange is None
```

With `rabbitmq_exchange = None`, the MinIO webhook handler's `get_exchange` dependency raised HTTP 503 on every incoming webhook call. MinIO correctly retried on 503, but the credentials never changed so all retries also failed. The entire ingestion pipeline was dead from the moment the stack first started.

**Fix:**
- Corrected `RABBITMQ_DEFAULT_USER: c` → `RABBITMQ_DEFAULT_USER: rag_user` in `docker-compose.yml`.
- Deleted the stale RabbitMQ data volume (`docker volume rm rag_rabbitmq_data`) so it re-initialised with the correct credentials.
- Changed the startup log from `logger.warning` to `logger.error` and included the full URL so credential mismatches are immediately obvious in logs.

```
[backend] RabbitMQ: connected — exchange=rag.ingestion   ← what healthy startup looks like
```

### Root Cause 2 — minio-init errors were completely hidden

The `minio-init` container registered bucket event notifications using:

```sh
mc event add local/hr-documents arn:minio:sqs::1:webhook --event put,delete 2>/dev/null || true
```

Both `2>/dev/null` (suppress stderr) and `|| true` (ignore exit code) meant that **any failure — including the webhook target being unreachable or the ARN being unknown — was silently swallowed**. There was no way to tell from logs whether events were registered or not.

**Fix:**
- Removed `2>/dev/null` so errors are printed to the container log.
- Replaced `|| true` with explicit success/failure echo messages so each bucket registration result is visible.
- Added a verification loop at the end of `minio-init` that runs `mc event list` on every bucket, confirming what is actually registered.
- Fixed a shell variable escaping bug in the verification loop: `$bucket` was being interpolated by Docker Compose as an empty compose variable instead of the shell loop variable. Fixed by using `$$bucket` (double-dollar escapes compose interpolation and passes a single `$` to the shell).

### Root Cause 3 — Collections view showed hardcoded zeros, never called the API

`frontend/src/components/views/CollectionsView.tsx` had all department collections hardcoded with static data:

```ts
const collections = [
  { id: "hr", name: "HR Knowledge Base", docs: 0, chunks: 0, ... },
  ...
];
```

No API call was ever made. The counts would always show 0 regardless of what was in ChromaDB or PostgreSQL.

Additionally, there was no backend endpoint to serve collection stats.

**Fix:**
- Created `backend/app/api/routes/collections.py` — `GET /api/v1/collections` endpoint that:
  - Queries ChromaDB (via native `chromadb.HttpClient`) for chunk counts per collection, without initialising any embedding model (lightweight).
  - Queries PostgreSQL for indexed document counts grouped by department.
  - Returns combined stats for all 9 departments.
- Registered the new router in `backend/app/main.py`.
- Added `CollectionStats` and `CollectionsResponse` types to `frontend/src/types/api.ts`.
- Added `getCollections()` function to `frontend/src/api/client.ts`.
- Rewrote `CollectionsView.tsx` to fetch live data on mount, with a loading skeleton, error state, and a manual refresh button.

### Root Cause 4 — Missing import caused TypeScript build failure

`frontend/src/App.tsx` used the `<SignInForm />` component but was missing its import:

```ts
import { useUser, SignIn } from "@clerk/clerk-react";  // SignIn unused, SignInForm missing
```

`SignIn` from Clerk was imported but unused. `SignInForm` from `./components/SignInForm` was never imported. The TypeScript compiler caught this as `TS2304: Cannot find name 'SignInForm'` during the Docker build, causing the frontend image to fail to build.

**Fix:**
- Replaced the import: removed unused `SignIn`, added `import { SignInForm } from "./components/SignInForm"`.

### Debugging logs added

To make future pipeline issues easier to diagnose, structured `[tag]` prefixed logs were added at every important stage across all Python containers:

| Container | Stage logged |
|---|---|
| `rag-backend` | Startup: all service URLs, RabbitMQ connection result, topology declaration per queue |
| `rag-backend` | Webhook: each MinIO record received, DB lookup result, publish result per record |
| `rag-backend` | Publisher: routing key, exchange name, publish confirmation |
| `rag-worker` | Startup: all config values, MinIO client, RabbitMQ connection, queue consumption per queue |
| `rag-worker` | Per document: Stage 1 Download, Stage 2 Parse, Stage 3 Chunk, Stage 4 Embed+Index, final SUCCESS/FAILED |
| `rag-backend` | Collections endpoint: ChromaDB collections found, chunk count per collection, DB doc count per department |

`PYTHONUNBUFFERED=1` was also added to both `rag-backend` and `rag-worker` in `docker-compose.yml` so Python log output is not buffered and appears in `docker compose logs` in real time.

### Files changed

| File | Change |
|---|---|
| `docker-compose.yml` | Fixed `RABBITMQ_DEFAULT_USER`, added `PYTHONUNBUFFERED`, improved `minio-init` logging and verification |
| `backend/app/main.py` | Verbose startup logs, registered collections router |
| `backend/app/api/routes/collections.py` | New — `GET /api/v1/collections` with live ChromaDB + PostgreSQL stats |
| `backend/app/api/routes/sync.py` | Stage-by-stage webhook logs, clearer error on exchange=None |
| `backend/app/workers/ingestion_worker.py` | 4-stage processing logs, startup checklist |
| `backend/app/queue/publisher.py` | Routing key and exchange name logged on publish |
| `backend/app/queue/topology.py` | Each exchange/queue logged as declared |
| `frontend/src/types/api.ts` | Added `CollectionStats`, `CollectionsResponse` |
| `frontend/src/api/client.ts` | Added `getCollections()` |
| `frontend/src/components/views/CollectionsView.tsx` | Live API data, loading skeleton, error state, refresh button |
| `frontend/src/App.tsx` | Fixed missing `SignInForm` import |

---

## 9) Worker crashed with `chromadb.errors.NotFoundError` — documents stuck in `queued` (June 13, 2026)

### Symptom
- Document uploaded through the UI appeared in MinIO and PostgreSQL with status `queued`.
- RabbitMQ showed the message was dequeued by the worker.
- Worker immediately crashed with:
  ```
  chromadb.errors.NotFoundError: Collection [d6f89e25-...] does not exist.
  ```
- Document stayed in `queued` status permanently. No chunks appeared in ChromaDB.

### Root Cause

`ChromaVectorStore` instances are cached in the worker process for the lifetime of the worker (`_store_cache` dict in `ingestion_worker.py`). Each cached instance holds an internal `langchain_chroma.Chroma` object, which in turn holds a `chromadb.Collection` reference containing the collection's **UUID**.

During debugging of issue #8, the ChromaDB collections were manually deleted via the REST API (`DELETE /api/v2/.../collections/hr_docs`). The worker was running at the time and was **not restarted**. After the deletion:

- The worker's cached `ChromaVectorStore` for `hr_docs` still held the old `Collection` object with UUID `d6f89e25-...`.
- ChromaDB no longer had any collection with that UUID.
- The next document upload triggered `process_event()`, which calls `store.delete_by_document_id()` first (to clean up stale chunks before re-indexing).
- `delete_by_document_id` → `_delete_where` → `self._store.get(where=..., ...)` → ChromaDB looked up by the stale UUID → `NotFoundError`.
- The exception was unhandled, the message was nacked with `requeue=False`, and the document was never indexed.

The same crash would occur in production if a ChromaDB collection was ever dropped and recreated without restarting the worker.

### Fix (`backend/app/rag/vector_store.py`)

**Refactored `ChromaVectorStore`** to be resilient to collections being deleted externally:

1. **Extracted `_build_store()`** — construction logic moved out of `__init__` into a reusable method.

2. **Added `_reinit()`** — calls `_build_store()` to rebuild the `langchain_chroma.Chroma` object. This triggers `get_or_create_collection` internally, getting a fresh UUID for the collection. The cached `ChromaVectorStore` instance in the worker is updated in-place, so the cache itself does not need to change.

3. **`_delete_where` catches `ChromaNotFoundError`** — if the collection does not exist, there is nothing to delete. The method reinits the store (so the subsequent `add_documents` call has a valid collection reference) and returns 0.

4. **`add_documents` catches `ChromaNotFoundError`** — if the collection disappears between the delete step and the add step, reinit and retry once.

5. **`count()` and `source_counts()`** also catch `ChromaNotFoundError` — return 0 / empty dict instead of crashing the collections endpoint.

```python
# Before — crashes if collection was deleted externally
def _delete_where(self, ...):
    response = self._store.get(where=where, ...)   # NotFoundError if collection gone
    ...

# After — handles missing collection gracefully
def _delete_where(self, ...):
    try:
        response = self._store.get(where=where, ...)
    except ChromaNotFoundError:
        self._reinit()          # recreate collection so add_documents works next
        return 0                # nothing to delete in a non-existent collection
    ...
```

### File changed

| File | Change |
|---|---|
| `backend/app/rag/vector_store.py` | `_build_store()` extracted, `_reinit()` added, `ChromaNotFoundError` caught in `_delete_where`, `add_documents`, `count`, `source_counts` |

---

## 10) ChromaDB 1.5.9 — `$contains` inside `$or` silently returns 0 results (June 13, 2026)

### Symptom
- Every query for a non-wildcard user (e.g. `groups=["hr"]`) returned 0 chunks.
- Audit log showed `permission.denied: true` with reason "User groups did not match any document's allowed_groups".
- ChromaDB had documents indexed with `allowed_groups="|hr|"`.
- Direct queries with no filter returned all chunks correctly.

### Root Cause

The ACL filter was built as:

```python
{"$or": [
    {"allowed_groups": {"$eq": "*"}},
    {"allowed_groups": {"$contains": "|hr|"}},
]}
```

ChromaDB 1.5.9 has a bug where `$contains` inside `$or` silently returns 0 results instead of raising an error. The filter appears valid but produces an empty result set for every query. The same documents are returned correctly when queried with no filter.

### Fix (`backend/app/rag/pipeline/nodes/retrieval.py`, `backend/app/services/chat_service.py`)

Moved ACL enforcement from ChromaDB filter to **Python-side post-retrieval filtering** — same strategy used across the codebase for other ChromaDB 1.5.9 filter reliability issues.

1. Retrieve `k * 2` candidates with **no ChromaDB where filter** (`where_filter=None`).
2. Filter in Python using `_user_has_access(doc, user_groups)`:

```python
def _user_has_access(doc, user_groups: list[str]) -> bool:
    if "*" in user_groups:
        return True
    groups_value = doc.metadata.get("allowed_groups", "*")
    if groups_value == "*":
        return True
    for group in user_groups:
        if f"|{group}|" in groups_value:
            return True
    return False
```

3. The `build_group_filter()` function is kept for **audit log only** — it describes the intended filter for observability but is never passed to ChromaDB.

### Files changed

| File | Change |
|---|---|
| `backend/app/rag/pipeline/nodes/retrieval.py` | Added `_user_has_access()`, removed ChromaDB where filter, added Python-side ACL post-retrieval |
| `backend/app/services/chat_service.py` | Added `_user_has_access()`, updated `build_group_filter()` docstring, updated `_query_legacy` to pass `where_filter=None` |

---

## 11) Docker backend running in legacy mode despite `PIPELINE_MODE=langgraph` in `.env` (June 13, 2026)

### Symptom
- Docker backend answered queries using the legacy linear pipeline (no guardrails, no routing, no judge).
- `backend/.env` had `PIPELINE_MODE=langgraph`.
- Pipeline trace in audit JSON was absent (empty list — legacy pipeline does not produce a trace).

### Root Cause

`docker-compose.yml` had:

```yaml
backend:
  env_file:
    - ./backend/.env
  environment:
    PIPELINE_MODE: ${PIPELINE_MODE:-legacy}
```

Docker Compose applies `environment:` **after** `env_file:`, so the inline `environment:` block always wins. The `${PIPELINE_MODE:-legacy}` expression uses the shell/host environment variable `PIPELINE_MODE` with a default of `legacy`. Since no host shell variable was set, it resolved to `legacy` on every container start — completely ignoring the value in `backend/.env`.

### Fix (`docker-compose.yml`)

Hardcoded the value directly in the `environment:` block:

```yaml
environment:
  PIPELINE_MODE: langgraph
```

Also added `PIPELINE_MODE: legacy` to the `rag-worker` service explicitly, since workers only index documents and must not run the LangGraph pipeline.

### Files changed

| File | Change |
|---|---|
| `docker-compose.yml` | `PIPELINE_MODE: ${PIPELINE_MODE:-legacy}` → `PIPELINE_MODE: langgraph` for backend; added `PIPELINE_MODE: legacy` for worker |

---

## 12) Document delete not removing chunks from the correct ChromaDB collection (June 13, 2026)

### Symptom
- Deleting a document from the frontend UI returned HTTP 200 with `deleted_chunks: 0`.
- The document file remained visible in MinIO.
- Chunks remained in ChromaDB (visible in ChromaDB Admin UI).
- The document record in PostgreSQL was correctly marked as `deleted`.

### Root Cause 1 — Wrong collection targeted

`IngestionService.delete_document()` always called:

```python
deleted_chunks = self.vector_store.delete_by_document_id(document_id)
```

`self.vector_store` is the **default** `enterprise_rag_docs` collection — the general store wired up at startup. But documents uploaded to department buckets (e.g. `hr-documents`) are indexed by the worker into department-specific collections (`hr_docs`). The delete was searching in the wrong collection and finding nothing.

**Fix:** Read `record.department` from the PostgreSQL document record and resolve the correct collection:

```python
department = record.department or "general"
if department != "general":
    target_store = ChromaVectorStore(self.settings, collection_name=f"{department}_docs")
else:
    target_store = self.vector_store

deleted_chunks = target_store.delete_by_document_id(document_id)
```

Also passed `bucket=record.minio_bucket` to `object_storage.delete_object()` so the file is removed from the correct MinIO bucket (not the default `rag-documents` bucket).

### Root Cause 2 — ChromaDB `get(where=...)` silently returns 0 results

Even after targeting the correct collection, `delete_by_document_id` returned 0. The `_delete_where` method used:

```python
response = self._store.get(where={"document_id": document_id}, include=[], limit=500, offset=0)
```

ChromaDB 1.5.9 has the same class of metadata filter bug in the `get` endpoint as in `query` (see issue #10). `get(where={"document_id": "..."})` silently returns an empty result set even when matching documents exist.

**Fix:** Rewrote `_delete_where` to fetch all chunks in batches (no where filter) and match in Python:

```python
def _delete_where(self, where: dict[str, str], description: str, batch_size: int = 500) -> int:
    deleted = 0
    offset = 0
    while True:
        response = self._store.get(include=["metadatas"], limit=batch_size, offset=offset)
        ids = response.get("ids") or []
        metadatas = response.get("metadatas") or []
        if not ids:
            break
        matching_ids = [
            id_ for id_, meta in zip(ids, metadatas)
            if all((meta or {}).get(k) == v for k, v in where.items())
        ]
        if matching_ids:
            self._store.delete(ids=matching_ids)
            deleted += len(matching_ids)
        if len(ids) < batch_size:
            break
        offset += batch_size
    return deleted
```

### Files changed

| File | Change |
|---|---|
| `backend/app/services/ingestion_service.py` | `delete_document()` resolves department → correct ChromaVectorStore; passes correct bucket to `delete_object()` |
| `backend/app/rag/vector_store.py` | `_delete_where()` rewritten to Python-side metadata filtering (no ChromaDB where filter) |

---

## 13) No UI to browse ChromaDB chunks (June 13, 2026)

### Symptom
- No built-in UI in ChromaDB to inspect indexed chunks, metadata, or collection contents.
- Difficult to verify that documents were indexed correctly or debug ACL metadata values.

### Fix

Built a lightweight **Streamlit-based ChromaDB Admin UI** (`chroma-admin/`) added as a Docker Compose service:

- Collection selector (sidebar) with live chunk count
- Paginated table of all chunks with full metadata columns
- Text filter to search chunk content
- Chunk detail view — full text and JSON metadata for any selected row

```yaml
chroma-admin:
  build:
    context: ./chroma-admin
  environment:
    CHROMA_HOST: chromadb
    CHROMA_PORT: "8000"
  ports:
    - "3001:3001"
```

Available at `http://localhost:3001`.

### Files added

| File | Purpose |
|---|---|
| `chroma-admin/app.py` | Streamlit app — connects to ChromaDB, renders collection browser |
| `chroma-admin/Dockerfile` | `python:3.12-slim` + `streamlit chromadb pandas` |
| `docker-compose.yml` | Added `chroma-admin` service |

---

## 14) Legacy pipeline group routing — all queries searched `enterprise_rag_docs` regardless of user's department (June 13, 2026)

### Symptom
- A user with `groups=["hr"]` querying in legacy pipeline mode had their query routed to `enterprise_rag_docs` (empty general collection) instead of `hr_docs`.
- Audit log showed `collection: enterprise_rag_docs` and `chunks_retrieved: 0`.

### Root Cause

`_query_legacy` in `ChatService` always searched `self.vector_store` (the default `enterprise_rag_docs`) with no department awareness.

### Fix (`backend/app/services/chat_service.py`)

Added `_GROUP_TO_COLLECTION` mapping and `_pick_store_for_groups()` method:

```python
_GROUP_TO_COLLECTION = {
    "hr": "hr_docs", "finance": "finance_docs", "legal": "legal_docs", ...
}

def _pick_store_for_groups(self, user_groups):
    for group in user_groups:
        collection = _GROUP_TO_COLLECTION.get(group)
        if collection and collection in self.vector_stores:
            dept_store = self.vector_stores[collection]
            if dept_store.count() > 0:
                return dept_store
    return self.vector_store  # fallback: enterprise_rag_docs
```

`_query_legacy` now routes to the first non-empty department collection that matches the user's groups.

### Files changed

| File | Change |
|---|---|
| `backend/app/services/chat_service.py` | Added `_GROUP_TO_COLLECTION`, `_pick_store_for_groups()`, updated `_query_legacy` |
