# Observability Design — RAG Platform

**Status:** Proposal (not yet implemented)
**Date:** June 13, 2026
**Scope:** LLM / agent tracing, application metrics, infrastructure metrics, log aggregation
**Constraint:** Zero changes to the existing pipeline design. All observability is additive.

---

## Reuse Strategy — Existing Observability Stack

An existing, fully-configured observability stack already exists at:

```
D:\Projects\Performance\opentelemetry\compose\
```

**What is already built and ready to reuse:**

| Component | Image | Status | What it does |
|---|---|---|---|
| `otel-collector` | `otel/opentelemetry-collector-contrib:0.146.1` | Stopped | Receives OTLP gRPC (4317) + HTTP (4318), exports to Tempo/Prometheus/Loki |
| `prometheus` | `prom/prometheus:v3.9.1` | Stopped | Metrics storage, 15-day retention |
| `loki` | `grafana/loki:3.5.12` | Stopped | Log aggregation, TSDB storage |
| `tempo` | `grafana/tempo:2.8.2` | Stopped | Distributed trace storage, 72h retention |
| `grafana` | `grafana/grafana:latest` | Stopped | Dashboards — Prometheus, Loki, Tempo already provisioned as datasources |

**What is NOT in the existing stack (must be added):**

| Component | Why needed |
|---|---|
| LangFuse | LLM-specific tracing, eval scores, cost tracking — not in generic OTel stacks |
| Promtail | Docker container log scraping to Loki |
| `postgres-exporter` | PostgreSQL metrics for Grafana |
| RAG-specific Prometheus scrape targets | Existing `prometheus.yml` only scrapes OTel Collector itself |

**Networking — how the two stacks connect:**

The existing OTel Collector is already configured on two Docker networks:
```yaml
networks:
  - observability   # internal: connects all observability services
  - app             # external: bridge to application containers
```

The `app` network is declared as `external: true` — meaning the application stack (RAG) must create a Docker network named `app` and join it. The OTel Collector then becomes reachable from RAG containers as `otel-collector:4317`.

**What changes are needed:**

| Location | Change | Effort |
|---|---|---|
| RAG `docker-compose.yml` | Add `app` external network; join backend + worker to it; add `OTEL_EXPORTER_OTLP_ENDPOINT` env vars | Small |
| Existing `prometheus.yml` | Add RAG service scrape targets (backend, chromadb, postgres-exporter, rabbitmq, minio, cadvisor) | Small |
| Existing `compose.observability.yaml` | Remove `profiles: future` from otel-collector, loki, tempo, grafana so they start by default; add Promtail + LangFuse | Small |
| RAG backend `pyproject.toml` | Add OTel + LangFuse Python packages | Small |
| RAG backend `main.py` | Register OTel instrumentors + Prometheus metrics endpoint + LangFuse client | Small |

---

## 1. Why Observability Matters for a RAG + LangGraph System

A RAG platform with a LangGraph pipeline has failure modes that standard APM tools cannot see:

| Problem | What standard APM misses | What you need |
|---|---|---|
| Retrieval returns wrong chunks | HTTP 200, no error | Chunk relevance scores, collection queried |
| Judge score degrading over time | HTTP 200, no error | Per-query judge scores trended over time |
| Guardrail blocking legitimate queries | HTTP 200, no error | Guardrail block rate by category |
| LLM costs spiking | HTTP 200, no error | Token counts + cost per node per query |
| Routing always falls back to LLM | HTTP 200, no error | SME routing hit/miss rate |
| Re-indexing creating duplicate chunks | HTTP 200, no error | ChromaDB collection size over time |
| Slow queries due to grade → retry loops | High latency | Retry count distribution per query |

This requires **three layers** working together: agent/LLM tracing, application metrics, and infrastructure metrics.

---

## 2. The Three Pillars

```
┌─────────────────────────────────────────────────────────────────────┐
│                        OBSERVABILITY STACK                          │
├─────────────────┬───────────────────────┬───────────────────────────┤
│   TRACES        │      METRICS          │        LOGS               │
│                 │                       │                           │
│  LangFuse       │  Prometheus           │  Grafana Loki             │
│  (LLM traces,   │  (counters, gauges,   │  (structured container    │
│  per-node spans,│  histograms from all  │  logs, searchable,        │
│  token costs,   │  services)            │  correlated with traces)  │
│  eval scores)   │                       │                           │
│                 │  Grafana              │                           │
│                 │  (dashboards, alerts) │                           │
└─────────────────┴───────────────────────┴───────────────────────────┘
                              │
                   OpenTelemetry Collector
                   (vendor-neutral pipeline:
                    receive → process → export
                    to all three backends)
```

---

## 3. Technology Stack

### 3.1 LLM / Agent Observability — LangFuse

**What it is:** Open-source LLM observability platform. Purpose-built for tracing LLM calls, multi-step pipelines, and evaluation metrics. Self-hostable via Docker Compose.

**Why LangFuse over alternatives:**

| Tool | Self-hosted | LangGraph native | Eval metrics | Cost tracking | Verdict |
|---|---|---|---|---|---|
| **LangFuse** | ✅ | ✅ (via callback) | ✅ | ✅ | **Chosen** |
| LangSmith | ❌ (cloud only) | ✅ | ✅ | ✅ | Cloud lock-in |
| Phoenix (Arize) | ✅ | Partial | ✅ | ❌ | Less mature |
| Helicone | ❌ (proxy) | ❌ | Limited | ✅ | Wrong fit |
| Custom (audit JSON) | ✅ | ✅ | ✅ | ❌ | Already have, no UI |

**What LangFuse captures per query:**
- One **Trace** per query (root span = full query duration)
- One **Span** per LangGraph node: pre_guardrail, query_analysis, sme_routing, retrieval, grade, answer, judge, post_guardrail
- Per LLM call span: model name, prompt, completion, input tokens, output tokens, estimated cost
- Custom scores attached to the trace: judge_overall, judge_faithfulness, judge_relevance, judge_completeness
- User ID and session for multi-turn tracking
- Tags: department routed to, guardrail category, grade strategy

**LangFuse UI gives you out of the box:**
- Trace explorer — drill into any query, see every node's timing and output
- Token usage dashboard — cost per model, cost per day, p50/p95/p99 latency per node
- Score dashboard — judge scores over time, by user, by department
- Prompt versioning — track which prompt produced which judge score
- Dataset & evaluation — replay queries against new prompts to compare

**Infrastructure:** LangFuse is added as two Docker services: `langfuse-server` (Next.js app) and `langfuse-worker` (background jobs). It shares the existing `rag-postgres` PostgreSQL instance in a separate database (`langfuse_db`).

**Integration approach (no pipeline changes):**
- Add `langfuse` Python package to backend dependencies
- Register a `LangFuseCallbackHandler` at graph build time in `build_rag_graph()`
- LangFuse auto-instruments every LangGraph node as a span
- Push custom scores after the judge node completes (one API call: `langfuse.score(...)`)
- Zero changes to node logic

---

### 3.2 Application Metrics — Prometheus + Grafana

**What it is:** Industry-standard pull-based metrics collection (Prometheus) with a visualization and alerting layer (Grafana).

**Prometheus scrape targets:**

| Service | Exporter | Metrics exposed |
|---|---|---|
| `rag-backend` (FastAPI) | `prometheus-fastapi-instrumentator` (library) | HTTP request rate, latency histograms, error rate, active requests |
| `rag-backend` (custom) | `/metrics` endpoint (added) | `rag_queries_total`, `rag_chunks_retrieved`, `rag_judge_score`, `rag_guardrail_blocks_total`, `rag_pipeline_node_duration_seconds` |
| `rag-worker` (custom) | Push to Prometheus Pushgateway | `rag_ingestion_total`, `rag_ingestion_duration_seconds`, `rag_ingestion_failed_total`, `rag_chunks_indexed_total` |
| `rag-chromadb` | ChromaDB built-in `/metrics` (v1.5+) | Collection count, segment count, memory usage |
| `rag-postgres` | `postgres-exporter` sidecar | Active connections, query latency, table sizes, replication lag |
| `rag-rabbitmq` | RabbitMQ built-in Prometheus plugin | Queue depth, message rates, consumer count, unacked messages |
| `rag-minio` | MinIO built-in `/minio/v2/metrics/cluster` | Object count per bucket, bytes used, API request rate |
| Host / Docker | `node-exporter` + `cadvisor` | CPU, memory, disk, network per container |

**Custom metrics to instrument in the backend:**

```
# Query pipeline
rag_queries_total{pipeline_mode, department, guardrail_result}
rag_query_duration_seconds{pipeline_mode, department}  # histogram
rag_chunks_retrieved{department, collection}           # gauge
rag_judge_score{department}                            # histogram (0.0-1.0)
rag_judge_passed_total{department}
rag_judge_failed_total{department, reason}
rag_guardrail_blocks_total{stage, category}            # pre/post, category
rag_pipeline_node_duration_seconds{node}               # histogram per node
rag_llm_tokens_total{model, type}                      # input/output
rag_retrieval_attempts{department}                     # how many retries needed

# Ingestion pipeline
rag_ingestion_total{bucket, department, status}        # success/failure
rag_ingestion_duration_seconds{department}             # histogram
rag_chunks_indexed_total{collection}
rag_ingestion_queue_depth                             # RabbitMQ queue size

# ACL
rag_acl_denied_total{department}
rag_acl_allowed_total{department}
```

---

### 3.3 Log Aggregation — Grafana Loki + Promtail

**What it is:** Loki is a horizontally-scalable log aggregation system (Prometheus for logs). Promtail is the log collection agent that scrapes Docker container stdout/stderr and ships to Loki. Both are queried and visualized in Grafana alongside metrics.

**Why Loki over ELK:**
- Far lower resource footprint (indexes only labels, not full text)
- Native Grafana integration — correlate logs with metrics in the same dashboard
- LogQL query language is similar to PromQL — consistent operator experience
- Simpler to self-host (two containers vs. Elasticsearch cluster)

**Log collection:**
- Promtail runs as a Docker container with access to `/var/lib/docker/containers`
- Scrapes all RAG containers by Docker label
- Labels applied: `container`, `service`, `level` (extracted from structured log lines)

**Existing structured logs are already observability-ready:**
- Backend and worker already use `[tag] key=value` format (e.g. `[worker] Stage 2/4 PARSE: file=...`)
- Loki pipeline rule extracts `level`, `stage`, `document_id`, `collection`, `event_type` as indexed labels
- No log format changes needed

**Example Loki queries:**
```logql
# All errors in the last hour
{container="rag-backend"} |= "ERROR"

# Slow LLM calls (> 5s)
{container="rag-backend"} | json | duration_ms > 5000

# All failed ingestion events
{container="rag-worker"} |= "FAILED"

# Guardrail blocks
{container="rag-backend"} |= "guardrail" |= "block"
```

---

### 3.4 Distributed Tracing — OpenTelemetry + Grafana Tempo

**What it is:** OpenTelemetry (OTel) is the CNCF standard for vendor-neutral instrumentation. Grafana Tempo is a high-scale distributed tracing backend.

**Role in this stack:**
- OTel Collector acts as the central telemetry pipeline (receive → process → export to Loki, Prometheus, Tempo, LangFuse)
- Every HTTP request gets a `trace_id` propagated through headers
- The same `trace_id` links: the frontend API call → backend query → LangFuse trace → worker ingestion event
- Grafana Tempo lets you jump from a slow metric spike to the exact trace that caused it

**Auto-instrumented components (zero code changes):**
- FastAPI — `opentelemetry-instrumentation-fastapi`
- SQLAlchemy (PostgreSQL) — `opentelemetry-instrumentation-sqlalchemy`
- HTTPX (OpenAI calls) — `opentelemetry-instrumentation-httpx`
- aio_pika (RabbitMQ) — `opentelemetry-instrumentation-aio-pika`

---

## 4. Full Stack Architecture

```
┌──────────────────────────────────────────────────────────────────────────────┐
│  RAG PLATFORM (existing, unchanged)                                          │
│                                                                              │
│  rag-frontend ──► rag-backend ──► rag-chromadb                              │
│                       │                                                      │
│                       ├──► rag-postgres                                      │
│                       ├──► rag-rabbitmq ──► rag-worker                      │
│                       └──► rag-minio                                         │
└──────────────────────────────┬───────────────────────────────────────────────┘
                               │ emit telemetry (metrics, traces, logs)
                               ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│  OBSERVABILITY LAYER (new, additive)                                         │
│                                                                              │
│  ┌─────────────────┐    ┌──────────────────┐    ┌──────────────────────┐    │
│  │  otel-collector │    │    langfuse       │    │  prometheus          │    │
│  │  (OTel OTLP)    │    │  (LLM traces,    │    │  (scrapes /metrics   │    │
│  │                 │    │   eval scores,   │    │   from all services) │    │
│  │  receives all   │    │   cost tracking) │    │                      │    │
│  │  telemetry and  │    │                  │    │                      │    │
│  │  fans out to    │    │  langfuse-worker │    │  postgres-exporter   │    │
│  │  Tempo/Loki/    │    │  (background)    │    │  rabbitmq-exporter   │    │
│  │  Prometheus     │    │                  │    │  node-exporter       │    │
│  └────────┬────────┘    └────────┬─────────┘    │  cadvisor            │    │
│           │                      │              └────────┬─────────────┘    │
│           ▼                      ▼                       ▼                  │
│  ┌─────────────┐      ┌──────────────────────────────────────────────────┐  │
│  │ grafana-    │      │  grafana                                         │  │
│  │ tempo       │◄─────│  (unified dashboards, alerting)                  │  │
│  │ (traces)    │      │                                                  │  │
│  └─────────────┘      │  data sources:                                   │  │
│                       │   - Prometheus (metrics)                         │  │
│  ┌─────────────┐      │   - Loki (logs)                                  │  │
│  │ loki        │◄─────│   - Tempo (traces)                               │  │
│  │ (logs)      │      │   - LangFuse (LLM evals via API)                 │  │
│  └─────────────┘      └──────────────────────────────────────────────────┘  │
│                                                                              │
│  ┌─────────────┐                                                             │
│  │  promtail   │  scrapes Docker container logs → Loki                       │
│  └─────────────┘                                                             │
└──────────────────────────────────────────────────────────────────────────────┘
```

---

## 5. What Gets Observed — Per Component

### 5.1 LangGraph Pipeline (per query)

Every query produces one LangFuse trace with child spans:

```
Trace: query [trace_id, user_id, department, duration_ms]
 ├─ Span: pre_guardrail    [result, category, pii_redacted, duration_ms]
 ├─ Span: query_analysis   [is_compound, complexity, rewritten_question, duration_ms]
 │    └─ LLM call          [model, prompt_tokens, completion_tokens, cost_usd]
 ├─ Span: sme_routing      [method, top_dept, candidates, duration_ms]
 │    └─ LLM call (if used)[model, prompt_tokens, completion_tokens, cost_usd]
 ├─ Span: retrieval[1..n]  [attempt, department, collection, chunks_found, duration_ms]
 ├─ Span: grade[1..n]      [attempt, relevant, fraction, strategy, duration_ms]
 │    └─ LLM call          [model, prompt_tokens, completion_tokens, cost_usd]
 ├─ Span: answer           [model, context_chunks, duration_ms]
 │    └─ LLM call          [model, prompt_tokens, completion_tokens, cost_usd]
 ├─ Span: judge            [overall_score, faithfulness, relevance, completeness, passed, duration_ms]
 │    └─ LLM call          [model, prompt_tokens, completion_tokens, cost_usd]
 └─ Span: post_guardrail   [action, pii_detected, ungrounded, duration_ms]
     └─ LLM call (if used) [model, prompt_tokens, completion_tokens, cost_usd]

Scores attached to trace:
  judge_overall       (float 0–1)
  judge_faithfulness  (float 0–1)
  judge_relevance     (float 0–1)
  judge_completeness  (float 0–1)
  chunks_retrieved    (int)
  retrieval_attempts  (int)
```

### 5.2 Ingestion Worker (per document)

```
Trace: ingest [document_id, bucket, department, collection, duration_ms]
 ├─ Span: download  [bucket, object_key, size_bytes, duration_ms]
 ├─ Span: parse     [parser, pages_parsed, duration_ms]
 ├─ Span: chunk     [chunks_produced, chunk_size, chunk_overlap, duration_ms]
 └─ Span: embed_index [chunks_indexed, collection, duration_ms]
          └─ OpenAI embed call [model, tokens, cost_usd]
```

### 5.3 Infrastructure

| Component | Key metrics to watch |
|---|---|
| `rag-backend` | Request rate, p99 latency, error rate (5xx), active connections |
| `rag-worker` | Documents/min processed, queue consumer count, processing duration p99 |
| `rag-chromadb` | Collection count, total segments, memory RSS, query latency |
| `rag-postgres` | Active connections, idle connections, query p99, table bloat, lock waits |
| `rag-rabbitmq` | Messages ready (queue depth), messages unacked, consumer utilization, publish rate |
| `rag-minio` | Objects per bucket, bytes per bucket, API error rate |
| Docker host | CPU % per container, memory RSS per container, network I/O, disk I/O |

---

## 6. Grafana Dashboards

### Dashboard 1: RAG Query Overview
- Total queries / hour (stacked by pipeline_mode)
- Query latency — p50 / p95 / p99 (time series)
- Judge score distribution — histogram + rolling average
- Guardrail block rate — by stage (pre/post) and category
- Retrieval success rate (chunks > 0 vs. 0 chunks returned)
- Top departments queried

### Dashboard 2: LLM Cost & Tokens
- Total estimated cost / day / week (by model)
- Token usage breakdown — input vs. output, by node
- Average tokens per query by node (bar chart)
- Cost per user (top 10)
- Most expensive queries (table — trace_id, cost, model, question preview)

### Dashboard 3: Pipeline Node Performance
- Duration heatmap per node (x = time, y = node, color = p99 latency)
- Node error rate (% of queries where this node errored)
- Grade retry distribution — histogram of `retrieval_attempts`
- Judge score trend per node (faithfulness / relevance / completeness)
- LLM fallback rate (how often LLM routing is invoked vs. SME routing)

### Dashboard 4: Ingestion Pipeline
- Documents indexed / hour
- Ingestion error rate
- Processing duration per stage (download / parse / chunk / embed)
- Queue depth over time (RabbitMQ messages ready)
- Chunks per document distribution
- Embedding cost per document

### Dashboard 5: Infrastructure Health
- CPU + memory per container (multi-panel)
- ChromaDB: collection sizes over time
- PostgreSQL: connections, query latency, table sizes
- RabbitMQ: queue depth, message rate
- MinIO: objects + bytes per bucket
- Disk usage trend

### Dashboard 6: Security & ACL
- ACL denial rate over time
- Top denied user groups
- Guardrail block categories (pie chart)
- PII detection rate (pre + post guardrail)
- Confidentiality violations blocked

---

## 7. Alerts

| Alert | Condition | Severity | Channel |
|---|---|---|---|
| High query error rate | `rate(rag_queries_total{status="error"}[5m]) > 0.05` | Critical | PagerDuty |
| Judge score degrading | `avg_over_time(judge_score[1h]) < 0.6` | Warning | Slack |
| Query latency p99 spike | `histogram_quantile(0.99, query_duration) > 30s` | Warning | Slack |
| Ingestion queue backup | `rabbitmq_queue_messages_ready > 100` | Warning | Slack |
| Ingestion failure rate | `rate(rag_ingestion_total{status="failed"}[5m]) > 0.1` | Critical | PagerDuty |
| ChromaDB collection empty | `chromadb_collection_count == 0` | Warning | Slack |
| LLM cost spike | `sum(rag_llm_cost_usd[1h]) > $5` | Warning | Slack |
| Guardrail block surge | `rate(rag_guardrail_blocks_total[5m]) > 0.3` | Warning | Slack |
| Backend OOM risk | `container_memory_rss{name="rag-backend"} > 1.5GB` | Warning | Slack |
| PostgreSQL connections near limit | `pg_stat_activity_count > 80` | Warning | Slack |

---

## 8. Docker Compose Changes

### 8.1 Existing observability stack (`D:\Projects\Performance\opentelemetry\compose\`)

**Changes needed in `compose.observability.yaml`:**

1. **Remove `profiles: future`** from `otel-collector`, `loki`, `tempo`, `grafana` so all services start by default with a plain `docker compose up`.

2. **Add Promtail** (new service) for Docker container log collection:
```yaml
  promtail:
    image: grafana/promtail:latest
    container_name: promtail
    volumes:
      - /var/lib/docker/containers:/var/lib/docker/containers:ro
      - /var/run/docker.sock:/var/run/docker.sock
      - ./promtail/promtail-config.yaml:/etc/promtail/config.yaml
    networks:
      - observability
    restart: unless-stopped
```

3. **Add LangFuse** (new service, shares the RAG PostgreSQL):
```yaml
  langfuse:
    image: langfuse/langfuse:latest
    container_name: langfuse
    ports:
      - "3100:3000"
    environment:
      DATABASE_URL: postgresql://rag_user:rag_password@postgres:5432/langfuse_db
      NEXTAUTH_SECRET: <generate-random-32-char-secret>
      SALT: <generate-random-32-char-salt>
      NEXTAUTH_URL: http://localhost:3100
    networks:
      - observability
      - app        # reaches RAG postgres
    restart: unless-stopped

  langfuse-worker:
    image: langfuse/langfuse-worker:latest
    container_name: langfuse-worker
    environment:
      DATABASE_URL: postgresql://rag_user:rag_password@postgres:5432/langfuse_db
    networks:
      - observability
      - app
    restart: unless-stopped
```

4. **Add metric exporters** (new services):
```yaml
  postgres-exporter:
    image: prometheuscommunity/postgres-exporter:latest
    container_name: postgres-exporter
    environment:
      DATA_SOURCE_NAME: postgresql://rag_user:rag_password@postgres:5432/rag_db?sslmode=disable
    networks:
      - observability
      - app

  cadvisor:
    image: gcr.io/cadvisor/cadvisor:latest
    container_name: cadvisor
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock:ro
      - /sys:/sys:ro
      - /var/lib/docker:/var/lib/docker:ro
    ports:
      - "8080:8080"
    networks:
      - observability
```

5. **Update `prometheus/prometheus.yml`** — add RAG scrape targets:
```yaml
scrape_configs:
  # existing
  - job_name: otel-collector
    static_configs:
      - targets: ['otel-collector:8889']

  # new — RAG services
  - job_name: rag-backend
    static_configs:
      - targets: ['rag-backend:8000']
    metrics_path: /metrics

  - job_name: rag-chromadb
    static_configs:
      - targets: ['rag-chromadb:8000']
    metrics_path: /metrics

  - job_name: rag-rabbitmq
    static_configs:
      - targets: ['rag-rabbitmq:15692']   # RabbitMQ Prometheus plugin port

  - job_name: rag-minio
    static_configs:
      - targets: ['rag-minio:9000']
    metrics_path: /minio/v2/metrics/cluster

  - job_name: postgres-exporter
    static_configs:
      - targets: ['postgres-exporter:9187']

  - job_name: cadvisor
    static_configs:
      - targets: ['cadvisor:8080']
```

6. **Update `grafana/provisioning/datasources/datasources.yaml`** — add LangFuse:
```yaml
  - name: LangFuse
    uid: langfuse
    type: marcusolsson-json-datasource   # JSON API datasource plugin
    url: http://langfuse:3000/api/public
    editable: true
```

---

### 8.2 RAG stack (`docker-compose.yml`) — minimal additions

**Create the shared `app` network** (the OTel Collector already expects it as external):
```yaml
networks:
  app:
    name: app          # fixed name so otel-collector can find it
    driver: bridge
```

**Join backend and worker to the `app` network** and add OTLP env vars:
```yaml
  backend:
    networks:
      - default
      - app            # allows otel-collector to reach backend's /metrics
    environment:
      OTEL_EXPORTER_OTLP_ENDPOINT: "http://otel-collector:4317"
      OTEL_SERVICE_NAME: "rag-backend"
      OTEL_RESOURCE_ATTRIBUTES: "deployment.environment=docker"
      LANGFUSE_PUBLIC_KEY: "<from-langfuse-ui>"
      LANGFUSE_SECRET_KEY: "<from-langfuse-ui>"
      LANGFUSE_HOST: "http://langfuse:3000"

  rag-worker:
    networks:
      - default
      - app
    environment:
      OTEL_EXPORTER_OTLP_ENDPOINT: "http://otel-collector:4317"
      OTEL_SERVICE_NAME: "rag-worker"
      LANGFUSE_PUBLIC_KEY: "<from-langfuse-ui>"
      LANGFUSE_SECRET_KEY: "<from-langfuse-ui>"
      LANGFUSE_HOST: "http://langfuse:3000"
```

**Enable RabbitMQ Prometheus plugin** (one-line addition):
```yaml
  rabbitmq:
    environment:
      RABBITMQ_PLUGINS: "rabbitmq_management rabbitmq_prometheus"
```

---

## 9. Configuration Files

### Already exists (no changes needed):
```
D:\Projects\Performance\opentelemetry\compose\
├── compose.yaml                        ✅ no change
├── compose.observability.yaml          ⚠ small additions (Promtail, LangFuse, exporters, remove profiles)
├── otel-collector-config.yaml          ✅ no change — already routes traces→Tempo, metrics→Prometheus, logs→Loki
├── tempo\tempo.yaml                    ✅ no change
├── loki\loki-config.yaml               ✅ no change
├── prometheus\prometheus.yml           ⚠ add RAG scrape targets
└── grafana\provisioning\
    └── datasources\datasources.yaml    ⚠ add LangFuse datasource
```

### New files to create:
```
D:\Projects\Performance\opentelemetry\compose\
├── promtail\promtail-config.yaml       🆕 Docker container log scraping
└── grafana\provisioning\
    └── dashboards\
        ├── dashboard.yml               🆕 Grafana dashboard provisioner config
        ├── rag-query-overview.json     🆕 Query rate, latency, judge scores
        ├── llm-cost-tokens.json        🆕 Token usage and cost per model
        ├── pipeline-node-performance.json  🆕 Per-node timing heatmap
        ├── ingestion-pipeline.json     🆕 Worker throughput, queue depth
        ├── infrastructure-health.json  🆕 CPU/memory/disk per container
        └── security-acl.json          🆕 Guardrail blocks, ACL denials
```

### Promtail config (new file):
```yaml
# promtail/promtail-config.yaml
server:
  http_listen_port: 9080

clients:
  - url: http://loki:3100/loki/api/v1/push

scrape_configs:
  - job_name: docker
    docker_sd_configs:
      - host: unix:///var/run/docker.sock
        refresh_interval: 5s
        filters:
          - name: name
            values: [rag-backend, rag-worker, rag-chromadb, rag-postgres,
                     rag-rabbitmq, rag-minio, rag-frontend]
    relabel_configs:
      - source_labels: ['__meta_docker_container_name']
        target_label: container
      - source_labels: ['__meta_docker_container_label_com_docker_compose_service']
        target_label: service
    pipeline_stages:
      - json:
          expressions:
            level: level
            stage: stage
            document_id: document_id
      - labels:
          level:
          stage:
```

---

## 10. Backend Code Changes Required (minimal, additive only)

No existing node logic, pipeline structure, or API contracts change.

### 10.1 `backend/pyproject.toml` — add dependencies
```toml
"langfuse>=2.0",
"opentelemetry-sdk",
"opentelemetry-exporter-otlp",
"opentelemetry-instrumentation-fastapi",
"opentelemetry-instrumentation-sqlalchemy",
"opentelemetry-instrumentation-httpx",
"prometheus-fastapi-instrumentator",
```

### 10.2 `backend/app/main.py` — startup wiring (additive)
```python
# Instrument FastAPI with Prometheus (one line)
Instrumentator().instrument(app).expose(app, endpoint="/metrics")

# Register OTel tracer provider (additive startup code)
setup_opentelemetry(app, settings)

# LangFuse client init (stored in app.state)
app.state.langfuse = Langfuse(public_key=..., secret_key=..., host=...)
```

### 10.3 `backend/app/rag/pipeline/graph.py` — add LangFuse callback (one line)
```python
# Existing:
graph = build_rag_graph(model_selector, vector_stores, routing_store, audit)

# With LangFuse (additive config parameter):
graph = build_rag_graph(
    model_selector, vector_stores, routing_store, audit,
    callbacks=[LangfuseCallbackHandler()]   # ← new, optional
)
```

### 10.4 `backend/app/services/chat_service.py` — push custom scores (additive)
```python
# After judge node completes, push scores to LangFuse trace (3 lines):
langfuse.score(trace_id=trace_id, name="judge_overall",      value=final_state["judge_score"])
langfuse.score(trace_id=trace_id, name="judge_faithfulness", value=final_state["judge_faithfulness"])
langfuse.score(trace_id=trace_id, name="chunks_retrieved",   value=len(chunks))
```

### 10.5 `backend/app/workers/ingestion_worker.py` — OTel spans (additive)
```python
# Wrap each stage in an OTel span (additive context managers):
with tracer.start_as_current_span("download", attributes={...}):
    minio.fget_object(...)
```

---

## 11. Access URLs (after implementation)

All observability UIs are served from the **existing** stack at `D:\Projects\Performance\opentelemetry\compose\`.

| UI | URL | Credentials | Purpose |
|---|---|---|---|
| **Grafana** | `http://localhost:3000` | admin / admin | Unified dashboards — metrics, logs, traces |
| **LangFuse** | `http://localhost:3100` | set on first login | LLM traces, eval scores, cost breakdown |
| **Prometheus** | `http://localhost:9090` | none | Raw PromQL explorer |
| ChromaDB Admin | `http://localhost:3001` | none | Chunk browser (already running) |
| RabbitMQ Mgmt | `http://localhost:15672` | rag_user / rag_pass | Queue monitoring (already running) |
| MinIO Console | `http://localhost:9001` | minioadmin / minioadmin | Bucket browser (already running) |

**How to start the full stack:**
```bash
# 1. Start the observability stack
cd D:\Projects\Performance\opentelemetry\compose
docker compose up -d

# 2. Start the RAG stack (in a separate terminal)
cd "D:\Projects\AI\my projects\Rag Training\RAG"
docker compose up -d
```

Both stacks connect through the shared `app` Docker network. The OTel Collector bridges them.

---

## 12. Implementation Order (when ready)

| Phase | What | Effort |
|---|---|---|
| 1 | Add LangFuse — traces + scores for every LangGraph query | 1–2 days |
| 2 | Add Prometheus + Grafana — metrics endpoint + infrastructure dashboards | 1–2 days |
| 3 | Add Loki + Promtail — centralized log search in Grafana | 1 day |
| 4 | Add OTel Collector + Tempo — distributed tracing across services | 1–2 days |
| 5 | Custom dashboards + alert rules | 1–2 days |

Each phase is independent and additive. The system works correctly before, during, and after each phase.
