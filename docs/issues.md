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
