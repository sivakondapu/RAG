# Architecture Q&A

> All architectural questions raised during design of the Enterprise RAG Knowledge Platform,
> with answers and decision rationale preserved for future reference.

---

## Q1 — Document Ingestion Flow

**Q: When a file is loaded into MinIO, does MinIO send metadata to a queue, and then do we use LlamaIndex adapters to take the metadata, load the file from the source, and ingest into ChromaDB?**

Yes. The exact flow is:

```
MinIO bucket (PUT event)
  → MinIO webhook → POST /api/v1/sync/minio
  → FastAPI pushes only metadata to queue:
      { bucket: "hr-documents", key: "policies/leave.pdf",
        department: "hr", event: "create" }
  → Worker pops metadata from queue
  → Uses LlamaIndex S3Reader or MinIO SDK to fetch actual file bytes from MinIO
  → Parse → Chunk → Embed → Upsert to ChromaDB
```

**Key principle — the queue carries metadata only, never file bytes:**
- A PDF can be 50MB — you never put that on a queue
- Worker fetches the file on-demand from the source at ingestion time
- If a worker crashes mid-ingest it can re-fetch the file fresh (idempotent retry)
- Same pattern works for every source — SharePoint, Confluence, Google Drive — queue always carries a lightweight pointer, the adapter fetches the actual content

**When to use LlamaIndex readers vs the direct SDK:**
- **MinIO / S3** — use the MinIO Python SDK directly. Simpler, already in your stack.
- **SharePoint, Confluence, Google Drive, Notion, Jira** — use LlamaIndex readers. Auth complexity and API pagination are already handled for you.

---

## Q2 — Role of the Connector Layer

**Q: What is the role of the Connector Layer (Source Adapters — pull/push, delta-aware, permission-aware) in the architecture?**

The Connector Layer sits between source systems and the queue. Its job is to answer: *"What has changed since I last checked, and where can I find it?"*

### Push vs Pull

| Mode | How it works | When to use |
|---|---|---|
| **Push** | Source notifies the connector via webhook. Connector normalises and queues the event. Connector is passive. | MinIO, SharePoint, Confluence — any source that supports webhooks |
| **Pull** | Connector wakes up on a schedule, asks "what changed?", queues those events. Connector is active. | Legacy systems, SFTP folders, on-prem systems that cannot send webhooks |

**Push is the primary path. Pull is the fallback** — used only when a source cannot send webhooks, or as a safety net to catch any missed notifications.

### Delta-aware

Connectors store a **cursor** after each sync (SharePoint delta token, MinIO `last_modified` timestamp, Confluence `lastModified` date) in PostgreSQL. The next sync starts from that cursor — only new/modified/deleted documents flow through. Never re-ingests the entire source.

### Permission-aware

Enterprise sources have user/group ACLs. The connector fetches permissions alongside content and stores them as metadata in ChromaDB (`{ "permissions": ["HR-All", "HR-Managers"] }`). Agents filter results by the querying user's groups at retrieval time.

### Normalisation — the most important role

Every source speaks a different language. The connector normalises all of them into a single `DocumentEvent`:

```
SharePoint  { id, name, lastModifiedBy, lastModifiedDateTime }
MinIO       { object_name, last_modified, etag, content_type }
Confluence  { id, title, version.when, space.key }

All become → DocumentEvent {
               document_id, file_name, content, department,
               source_system, source_url, author,
               last_modified, permissions
             }
```

The queue and workers only ever see `DocumentEvent`. Adding a new source means writing one new connector class — nothing else changes downstream.

---

## Q3 — Push vs Pull Clarification

**Q: You said the connector polls every 15 minutes — but we agreed that when a source changes it notifies the connector, and then information is queued. Which is it?**

Both exist, but they serve different purposes:

- **Push (primary path)** — source changes → source notifies connector → connector queues event. The connector is passive. This is what MinIO webhooks and SharePoint webhooks do.
- **Pull (fallback only)** — connector wakes up on a schedule, asks "what changed?", queues those events. Used only when a source cannot send webhooks, or as a safety net to catch missed notifications.

The 15-minute polling is not the main flow — it is a catch-up mechanism for edge cases (missed webhook, network blip, source that doesn't support push). Think of it as: **push is the highway, poll is the emergency lane.**

---

## Q4 — Queue System Selection

**Q: Ignoring what is already in the stack, which queue system would you choose purely for RAG ingestion workloads, and why?**

**Recommended: RabbitMQ**

RAG ingestion has specific needs that drive this choice:

- **Bursty ingestion** — someone uploads 500 HR docs at once
- **Long-running tasks** — a single PDF can take 30–60 seconds to parse, OCR, chunk, and embed
- **Priority** — a compliance doc must jump ahead of a bulk re-index job
- **Visibility** — UI needs to show which documents are queued, processing, or failed
- **Reliability** — a failed ingest must not silently disappear

### Why not the others

| Queue | Reason not chosen |
|---|---|
| **Redis Streams** | No native priority queues — need multiple streams + custom scheduler. Manual `XPENDING` to detect stuck long-running tasks. Dead letter handling is manual. |
| **Apache Kafka** | Built for 500k+ events/day. Heavy operational overhead. Far too complex for a single enterprise knowledge platform. |
| **Celery** | Not a queue — it is a task framework that sits on top of Redis or RabbitMQ. Doesn't solve the broker selection problem. |
| **PostgreSQL SKIP LOCKED** | Polling-based under the hood. No priority, no DLQ. Adds load to the primary database. |

### Why RabbitMQ wins for RAG

- **Native priority queues** — no custom code needed
- **Native dead letter exchange (DLX)** — failed messages automatically route to a DLQ for inspection and replay
- **Configurable ACK timeout** — critical for 30–60 second embedding tasks; worker holds the message until ChromaDB upsert confirms
- **`prefetch_count=1`** — worker does not pick up a second document until the first is fully indexed
- **Built-in management UI** (port 15672) — queue depth, processing rate, failed messages, all visible without building anything
- **Right-sized** for 1k–100k documents/day

### Queue topology

```
exchange: rag.ingestion (topic exchange)
  ingestion.high   → rag.queue.high    (compliance docs, manual uploads — user is waiting)
  ingestion.normal → rag.queue.normal  (webhook-triggered syncs)
  ingestion.low    → rag.queue.low     (nightly full re-index, bulk imports)
  ingestion.failed → rag.queue.dlq     (dead letter — inspect and republish manually)
```

### When to graduate to Kafka

Ingestion workers are consistently falling behind AND you have 10+ departments each with 5+ active sources pushing real-time changes AND you need event replay for audit or reprocessing. The connector and worker code does not change — only the broker is swapped.

---

## Q5 — ChromaDB Latency with All Content in One Collection

**Q: If we write all content to one ChromaDB collection, won't there be latency in getting answers?**

Yes. One massive collection degrades query performance as it grows. ChromaDB uses an HNSW index — as the collection size increases, search time increases and metadata filtering makes it worse.

**Fix: one ChromaDB collection per department, not one global collection.**

```
chromadb (single instance)
  ├── hr_docs
  ├── finance_docs
  ├── legal_docs
  ├── it_docs
  ├── compliance_docs
  ├── travel_docs
  ├── procurement_docs
  └── admin_docs
```

Each agent query hits a small per-department index. An HR agent never searches Finance vectors — zero wasted compute.

### Cross-department queries — Federated Search

When a query spans departments (e.g. *"what is the travel reimbursement approval process?"* touches Travel + Finance + Procurement), the router fans out to multiple collections in parallel:

```python
async def federated_query(question: str, departments: list[str], top_k: int = 5):
    tasks = [query_collection(f"{dept}_docs", question, top_k) for dept in departments]
    results = await asyncio.gather(*tasks)   # parallel
    return merge_and_rerank(results, top_k)
```

Latency = slowest single collection query, not the sum of all collections.

### When to move to multiple ChromaDB instances

| Trigger | Reason |
|---|---|
| A single collection exceeds 1M chunks | HNSW index rebuild time and memory become a problem |
| Query p95 latency > 500ms despite collection split | Single instance CPU/memory saturated |
| Departments have different data residency requirements | EU Legal data cannot sit on the same host as US HR data |
| A department needs independent availability SLA | Heavy ingestion in one dept must not affect another dept's query latency |
| Security team requires hard isolation | Shared process = shared memory = theoretical data bleed risk |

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

Moving from Stage 2 → 3 only changes the client connection map. Connector, queue, and worker code is untouched.

---

## Q6 — Separate Queues Per Department

**Q: Are we going to use separate queues for each department?**

No. Separate queues per department is unnecessary complexity. Here is why.

### Priority is the right split, not department

The queue's job is to answer: *"which document should be processed next?"* The answer is never "the HR one" — it is always "the urgent one." Department is metadata inside the message that tells the worker which ChromaDB collection to write to. It is not a routing concern.

```
rag.queue.high    → compliance doc from Legal   (user is waiting)
rag.queue.normal  → webhook sync from HR        (routine)
rag.queue.low     → nightly re-index of Finance (background)
```

### Why per-department queues don't help

- 8 departments × 3 priorities = **24 queues** to monitor, alert on, and manage DLQs for
- Workers are stateless — they don't care which department they process, they read the `department` field from the message and route to the right ChromaDB collection
- Splitting by department means dedicated worker pools per department, otherwise workers sit idle watching empty queues
- Priority already solves fairness — a Finance compliance doc marked `high` jumps ahead of 500 HR bulk uploads in `normal` without any department isolation

### When separate department queues DO make sense

Only when a specific department has a **contractual SLA** — e.g. *"Legal documents must be indexed within 60 seconds guaranteed."* In that case give Legal a dedicated queue **and** dedicated workers so other departments can never compete for Legal's worker capacity:

```
rag.queue.legal.high  ←  2 dedicated Legal workers   (SLA-bound)
rag.queue.high        ←  4 general workers            (all other depts)
rag.queue.normal      ←  4 general workers
rag.queue.low         ←  2 general workers
```

This is a contractual / compliance decision, not a default architecture choice. Start with priority-only queues and add department-level queues only when a specific SLA demands it.

### Decision rule

| Situation | Queue split |
|---|---|
| Default — no specific SLAs | 3 queues by priority (high / normal / low) |
| One dept has a hard latency SLA | Add a dedicated queue + dedicated workers for that dept only |
| Every dept has independent SLAs | Per-dept priority queues (8 × 3 = 24 queues) + dedicated worker pools |

---

## Q7 — Query Routing Strategy Across Department Collections

**Q: Which routing strategy should we use to direct queries to the right ChromaDB collection(s), and if the LLM router picks the wrong collection first, can it fall back to others?**

### The problem

Documents are split across per-department collections (`hr_docs`, `finance_docs`, etc.). When a user asks a question, the system must decide which collection(s) to search. Searching the wrong one returns zero results. Searching all of them wastes compute.

### Three industry approaches

**Option 1 — Federated Fan-out**
Embed the query once, search every collection in parallel, merge by score, return global top-k. Zero miss guarantee but scales linearly with collection count (9 collections = 9 ChromaDB queries per question).
- Best for: PoC, small teams (< 50 concurrent users), cross-departmental queries
- Risk at scale: 9× ChromaDB load, score normalisation complexity

**Option 2 — LLM Query Router (recommended for production)**
A fast cheap LLM (gpt-4o-mini) classifies which 1–3 departments are relevant before any vector search. Only those collections are queried. Falls back to fan-out when uncertain.
- Best for: production systems, SLA-bound products, explainability requirements
- Used by: Glean, Guru, Notion AI, Microsoft Copilot for M365

**Option 3 — Single Collection + Metadata Filter**
One collection for all documents, each chunk tagged with `department` metadata. Filter at query time with `where={"department": {"$in": ["hr"]}}`. Best scalability but no hard data isolation.
- Best for: millions of documents, hyperscale, flexible per-user filtering
- Risk: no hard isolation between departments, single blast radius

See `docs/routing.md` for the full comparison with pros, cons, and cost estimates.

### Cascaded routing — what happens when the router picks wrong

Yes — the router can and should cascade to other collections when its first pick returns poor results. This is called **adaptive retrieval** and works in two stages:

**Stage 1 — Router confidence check (before searching)**

The router scores its own confidence alongside the department list:

```
"what is the purchase limit for manager approval?"
→ { departments: ["procurement"], confidence: 0.91 }  → search procurement_docs only

"what are the rules for contractor onboarding?"
→ { departments: ["hr", "legal"], confidence: 0.58 }  → confidence too low → fan-out immediately
```

If confidence < 0.70, skip targeted routing and fan-out to all collections.

**Stage 2 — Result quality check (after searching)**

Even when the router was confident, the results may be weak (sparse collection, wrong collection). Check the top result's relevance score:

```
Router said ["procurement"] with confidence 0.91
Search procurement_docs → top score = 0.38   ← below quality threshold (0.65)
→ Cascade: search remaining collections
→ Merge all results, return global top-k
```

**Full cascade flow:**

```
User question
      │
      ▼
LLM Router → ["procurement", confidence=0.91]
      │
      ▼
Search procurement_docs → top score = 0.38
      │
      ├─ score ≥ 0.65?  YES → return results, done
      │
      └─ score < 0.65?  NO  → cascade to remaining collections
                               → fan-out: finance, hr, legal, it, ...
                               → merge by score
                               → return global top-k
                                     │
                                     ├─ top score ≥ 0.40?  YES → answer from context
                                     └─ top score < 0.40?  NO  → "I don't have enough
                                                                    information to answer"
```

**The final threshold (0.40) is critical** — without it, the LLM answers from its own training data when ChromaDB has nothing relevant (which is exactly what happened in the observed log: `retrieved=0`, LLM answered anyway).

### Three thresholds to configure

| Threshold | Recommended default | Meaning |
|---|---|---|
| Router confidence | `0.70` | Below this → skip routing, fan-out immediately |
| Result score (primary) | `0.65` | Below this → cascade to remaining collections |
| Result score (final) | `0.40` | Below this → respond with "insufficient information" |

### Why cascading matters in practice

The first weeks after launch, some collections will be sparse — only 1–2 documents indexed. The cascade catches cases where the router was correct about the department but the collection doesn't have enough content yet. As more documents are indexed, the primary hit rate improves and cascades become rare.

### Implementation location

```
backend/app/
  rag/
    router.py          ← DepartmentRouter: classify() + confidence score
  services/
    chat_service.py    ← call router → search primary → cascade if needed
```

---

## Q8 — LLM Framework Selection for Query Routing

**Q: To implement query routing with cascaded fallback, which LLM framework should we use — OpenAI SDK, LangGraph, CrewAI, or AutoGen — and why?**

### The deciding question

Does the routing need **control flow** (if/else, thresholds, retries) or **agent autonomy** (agents deciding what to do next on their own)?

- Routing = deterministic control flow → **OpenAI SDK** or **LangGraph**
- Autonomous research / writing → CrewAI or AutoGen

Cascaded query routing is pure control flow. The framework choice is between how much structure you want around that control flow.

---

### OpenAI SDK (direct)

Call `chat.completions.create()` with `response_format={"type": "json_object"}`. No framework — plain Python control flow handles the cascade.

```python
response = openai_client.chat.completions.create(
    model="gpt-4o-mini",
    response_format={"type": "json_object"},
    messages=[{"role": "user", "content": router_prompt}]
)
result = json.loads(response.choices[0].message.content)
# { "departments": ["procurement"], "confidence": 0.91 }
```

| | |
|---|---|
| **Pros** | Zero abstraction, full control, easiest to debug, no new dependency, fastest to ship |
| **Cons** | You write all retry logic, cascade conditions, and fallback in plain Python |
| **Best for** | When routing is a single classify → search → maybe cascade flow |

---

### LangGraph

Models the routing as a **state machine with conditional edges**. Each step is a node; the cascade condition is a graph edge.

```
[router_node]
      │
      ▼
[search_primary_node]
      │
      ├── score ≥ 0.65 → [done]
      │
      └── score < 0.65 → [fan_out_node] → [merge_node] → [done]
```

```python
from langgraph.graph import StateGraph

graph = StateGraph(RouterState)
graph.add_node("router", classify_departments)
graph.add_node("search_primary", search_primary_collection)
graph.add_node("fan_out", search_all_collections)
graph.add_node("merge", merge_and_rerank)

graph.add_conditional_edges(
    "search_primary",
    lambda state: "done" if state.top_score >= 0.65 else "fan_out"
)
```

| | |
|---|---|
| **Pros** | Cascade expressed as graph edges not nested if/else. State is explicit and inspectable. Streaming built in. Already compatible — `langchain-chroma` is in the stack. Easy to add human-in-the-loop later. |
| **Cons** | Learning curve. Adds structural complexity before routing logic is validated. |
| **Best for** | When routing has multiple conditional hops, cycles, or will grow to include human-in-the-loop ("did you mean HR or Legal?") or agent memory |

---

### CrewAI

Role-based autonomous agents that collaborate on tasks. Example: a ResearchAgent and a WriterAgent working together on a report.

| | |
|---|---|
| **Pros** | Good for multi-agent collaboration pipelines with independent reasoning |
| **Cons** | Wrong abstraction for routing. Routing is deterministic; CrewAI adds autonomy where you need control. Agents negotiating which department to search is not what you want. |
| **Best for** | Autonomous research, report generation, tasks where agents decide their own next steps |
| **Verdict** | Not suitable for query routing |

---

### AutoGen

Conversational multi-agent framework. Agents exchange messages in a loop until a task is resolved.

| | |
|---|---|
| **Pros** | Flexible conversation orchestration, good for code generation assistants |
| **Cons** | Same issue as CrewAI — designed for open-ended agent conversations, not threshold-based routing decisions |
| **Best for** | Code generation, conversational agent systems |
| **Verdict** | Not suitable for query routing |

---

### Comparison

| Framework | Routing fit | Complexity | When to use |
|---|---|---|---|
| **OpenAI SDK** | ✅ Perfect | Low | Start here — routing is simple control flow |
| **LangGraph** | ✅ Perfect | Medium | When routing graph grows beyond 3–4 nodes or needs human-in-the-loop |
| **CrewAI** | ❌ Wrong tool | High | Autonomous agent collaboration, not routing |
| **AutoGen** | ❌ Wrong tool | High | Conversational agent systems, not routing |

---

### Recommended path

**Phase 1 (now) — OpenAI SDK directly**

The routing logic is: classify → search primary → cascade if needed. That is 3 steps of plain Python. A framework adds no value here and makes debugging harder. Ship it with the raw SDK.

**Phase 2 (when routing grows) — migrate to LangGraph**

When any of these appear:
- Human-in-the-loop: "I wasn't sure — did you mean HR or Legal?" before searching
- Multi-hop reasoning: router calls a second LLM to refine the question before embedding
- Agent memory: router learns from past misclassifications
- Cycles: retry logic with state that persists across attempts

At that point, LangGraph's state machine pays off. The vector store and worker code is untouched — only `router.py` and `chat_service.py` change.

---

## Decision Summary

| Decision | Choice | Key Reason |
|---|---|---|
| Queue system | RabbitMQ | Native priority, DLQ, ACK timeout — purpose-built for task queues |
| Queue split | By priority, not department | Department is payload metadata; priority determines processing order |
| Per-dept queues | Only when contractual SLA exists | Default priority queues handle fairness without the complexity |
| ChromaDB structure | One collection per department | Smaller indexes, lower latency per query |
| Cross-dept queries | Federated parallel search | Latency = slowest single collection, not the sum |
| Multi ChromaDB instances | When a collection exceeds 1M chunks or latency SLA is breached | Stage 2 → 3 only changes the connection map |
| File bytes on queue | Never | Queue carries metadata pointer only; worker fetches file at ingest time |
| Push vs pull | Push primary, pull as safety net | Real-time sync; polling only for sources that can't send webhooks |
| Query routing | LLM Router (Option 2) with cascade fallback | Targeted search + confidence/quality thresholds prevent silent wrong answers |
| Router fallback | Cascade on low confidence (< 0.70) or low score (< 0.65) | Sparse collections and ambiguous queries handled automatically |
| No-context response | Refuse to answer when top score < 0.40 | Prevents LLM hallucinating answers from training data when docs are absent |
| Routing framework (now) | OpenAI SDK directly | Routing is plain control flow — no framework abstraction needed at this stage |
| Routing framework (future) | LangGraph | When routing adds human-in-the-loop, multi-hop, or agent memory — not before |
| Never for routing | CrewAI / AutoGen | Wrong abstraction — these solve agent collaboration, not deterministic routing |
| Full RAG pipeline framework | LangGraph | Query rewrite + rerank + judge feedback loop introduces cycles — LangGraph is built for this |
| Reranking model | Cohere Rerank API or BGE Reranker | Cross-encoder accuracy without rebuilding embeddings; Cohere for managed, BGE for self-hosted |
| Evaluation / LLM as judge | RAGAS | Purpose-built RAG evaluation: Faithfulness, Answer Relevancy, Context Precision, Context Recall |
| Document security | ChromaDB metadata filter + app layer | Permissions stored as chunk metadata at ingest; filtered at query time — no separate auth service needed at this stage |
| Auth provider (Plan B) | Clerk (start), Azure AD (if M365), Okta (if IT-managed) | See Q10 and docs/security.md Plan B for full comparison |

---

## Q9 — Framework and Approach for Advanced RAG Features

**Q: We plan to add query rewriting, LLM-as-judge accuracy measurement, reranking, and document-level security. What is the best framework and approach for each, and does this change the earlier framework recommendation?**

### How the pipeline changes

Adding these four features transforms the query path from a simple 3-step flow into a **stateful multi-step pipeline with a feedback loop**:

```
Current (Q8):
  query → router → search → answer

With all four features:
  query
    │
    ▼
[query rewriter]        ← rewrites ambiguous questions before embedding
    │
    ▼
[router]                ← classifies departments (LLM call)
    │
    ▼
[retriever]             ← vector search on routed collections
    │
    ▼
[security filter]       ← removes chunks the user has no permission to see
    │
    ▼
[reranker]              ← re-scores retrieved chunks with a cross-encoder
    │
    ▼
[answer generator]      ← LLM builds the answer from reranked context
    │
    ▼
[LLM judge]             ← scores answer quality (faithfulness, relevance)
    │
    ├── score ≥ threshold → return answer to user
    │
    └── score < threshold → rewrite query differently → retry from [retriever]
                                        ↑__________________________________│
```

The feedback loop (judge → rewrite → retry) is a **cycle**. Plain Python handles cycles badly — you need explicit loop counters, state passing, and retry tracking. This is exactly what **LangGraph** is built for. This upgrades the recommendation from Q8: migrate to LangGraph before implementing any of these four features, not after.

---

### Feature 1 — Query Rewriting

**What it solves:** Users ask vague questions. *"What's the limit?"* is unanswerable without context. Rewriting transforms it into *"What is the purchase approval limit that requires manager sign-off?"* before embedding.

**Three rewriting strategies:**

| Strategy | How it works | Best for |
|---|---|---|
| **HyDE** (Hypothetical Document Embeddings) | LLM generates a fake answer, embed that instead of the question. The fake answer is closer in embedding space to real document chunks. | Technical questions where the answer style differs from the question style |
| **Step-back prompting** | LLM generalises the question one level up. *"What are contractor onboarding rules?"* → *"What governs contractor employment?"* | Narrow questions that miss broader policy context |
| **Multi-query** | LLM generates 3 variations of the question, run all 3 searches, merge results. Increases recall at the cost of 3× retrieval calls. | Ambiguous questions with multiple valid interpretations |

**Framework:** LangGraph node — call rewriter LLM, store rewritten queries in graph state, pass to retriever node.

**Tool:** OpenAI SDK directly inside the node. No additional library needed.

---

### Feature 2 — Reranking

**What it solves:** Vector similarity search (cosine / L2) measures embedding proximity, not semantic relevance. The top-5 chunks by embedding score are not always the top-5 most relevant to the question. A cross-encoder reranker reads the question and each chunk together and scores true relevance.

```
Vector search returns: [chunk_A=0.81, chunk_B=0.79, chunk_C=0.77, chunk_D=0.75, chunk_E=0.72]
Cross-encoder reranks: [chunk_C=0.94, chunk_E=0.91, chunk_A=0.73, chunk_D=0.61, chunk_B=0.44]
```

The order changes significantly. Without reranking, the LLM gets the wrong context.

**Two options:**

| Option | How | Pros | Cons |
|---|---|---|---|
| **Cohere Rerank API** | POST to `api.cohere.com/rerank` with query + documents | Managed, state of the art, no GPU needed, pay-per-use | External API call, latency, cost at scale |
| **BGE Reranker** (self-hosted) | Run `BAAI/bge-reranker-large` locally or in a container | No API cost, data stays on-prem, predictable latency | Needs a GPU container, ops overhead |

**Recommendation:** Cohere Rerank API to start (fast to ship, excellent quality). Switch to BGE Reranker when document volume or data residency requirements justify self-hosting.

**Framework:** LangGraph node after the retriever. Takes `state.retrieved_chunks`, returns `state.reranked_chunks`.

---

### Feature 3 — LLM as Judge (Accuracy Measurement)

**What it solves:** You cannot improve what you cannot measure. LLM-as-judge evaluates answer quality automatically using another LLM call, scoring four dimensions that matter for RAG.

**RAGAS — the industry standard for RAG evaluation:**

| Metric | What it measures | How |
|---|---|---|
| **Faithfulness** | Is the answer grounded in the retrieved context? Does it hallucinate? | LLM checks every claim in the answer against the source chunks |
| **Answer Relevancy** | Does the answer actually address the question asked? | LLM generates questions from the answer, checks similarity to original question |
| **Context Precision** | Are the retrieved chunks actually relevant to the question? | Measures signal-to-noise in retrieval |
| **Context Recall** | Did retrieval find all the chunks needed to answer correctly? | Requires a ground-truth answer to compare against |

**Two modes of use:**

| Mode | When | Purpose |
|---|---|---|
| **Offline evaluation** | Run against a test set of (question, expected answer, context) triples | Measure quality before deploying a change (new chunking strategy, new model, new reranker) |
| **Inline judge** | Run after every live answer, feed score back into pipeline | Trigger query rewrite + retry if Faithfulness < threshold |

```python
from ragas import evaluate
from ragas.metrics import faithfulness, answer_relevancy, context_precision

result = evaluate(
    dataset,
    metrics=[faithfulness, answer_relevancy, context_precision],
)
# result["faithfulness"] = 0.87
# result["answer_relevancy"] = 0.91
```

**RAGAS vs writing your own judge prompt:**

| | RAGAS | Custom judge prompt |
|---|---|---|
| Setup time | Minutes | Days |
| Metric definitions | Peer-reviewed, reproducible | Defined by you — hard to compare across teams |
| Multi-metric | Built-in (4 standard metrics) | One metric per prompt |
| Cost | Same LLM API calls | Same |
| Flexibility | Less — fixed metric definitions | Full control |

**Recommendation:** Use RAGAS for all four standard metrics. Only write custom judge prompts for domain-specific quality criteria that RAGAS doesn't cover (e.g., *"does the answer comply with our legal disclaimer policy?"*).

**Framework:** RAGAS runs standalone. For inline use, wrap it in a LangGraph node that gates the final answer.

---

### Feature 4 — Document-Level Security

**What it solves:** A Finance analyst must not see Legal's M&A documents. An HR generalist must not see executive compensation records. Retrieval must respect the querying user's permissions.

**The architecture — permissions as chunk metadata:**

At ingestion time (worker), the connector fetches ACLs from the source alongside content:

```python
# SharePoint connector
permissions = graph_client.get_item_permissions(item.id)
# → ["Finance-All", "Finance-Controllers", "CFO-Only"]

# Stored as metadata on every chunk in ChromaDB
chunk.metadata["allowed_groups"] = ["Finance-All", "Finance-Controllers", "CFO-Only"]
```

At query time, filter chunks to only those the user's groups overlap with:

```python
# User belongs to: ["Finance-All", "HR-Managers"]
user_groups = get_user_groups(user_id)  # from your identity provider (AAD, Okta)

results = chroma_collection.query(
    query_embeddings=[embedding],
    where={"allowed_groups": {"$in": user_groups}},
    n_results=top_k,
)
```

The user never sees chunks their groups are not in `allowed_groups` for — enforced at the ChromaDB query layer, not in application code.

**Three layers of security (defence in depth):**

| Layer | What it does | Where |
|---|---|---|
| **Source ACL sync** | Connector fetches permissions at ingest, stores on every chunk | `ingestion_worker.py` |
| **Query-time filter** | ChromaDB `where` filter removes unauthorised chunks before they reach the LLM | `chat_service.py` |
| **Answer audit log** | Every query + user ID + chunks used is logged to PostgreSQL | `chat_service.py` |

**Identity provider integration:**

The `get_user_groups(user_id)` call needs to resolve groups from wherever your org manages identity:

| Provider | SDK |
|---|---|
| Azure Active Directory | `msal` + Microsoft Graph API |
| Okta | `okta-sdk-python` |
| Google Workspace | Google Admin SDK |
| Dev / no SSO | Hardcode groups in PostgreSQL `user_groups` table |

**What not to do:**
- Do not duplicate the ACL logic in the LLM prompt (*"only answer if the user has permission"*) — LLMs can be jailbroken. Enforce at the data layer.
- Do not re-embed documents per user — embed once, filter at query time.
- Do not store permissions only at the document level — if a document has 200 chunks, every chunk must carry its own `allowed_groups` so partial document access works correctly.

---

### How the pieces fit together in LangGraph

```
backend/app/
  rag/
    pipeline.py         ← LangGraph StateGraph wiring all nodes
    query_rewriter.py   ← HyDE / step-back / multi-query node
    router.py           ← DepartmentRouter node (from Q7/Q8)
    retriever.py        ← ChromaDB search node (with security filter)
    reranker.py         ← Cohere / BGE reranker node
    judge.py            ← RAGAS inline judge node
  services/
    chat_service.py     ← calls pipeline.invoke(state)
```

**LangGraph state object carries everything between nodes:**

```python
class RAGState(TypedDict):
    question:          str
    rewritten_queries: list[str]
    departments:       list[str]
    router_confidence: float
    user_groups:       list[str]       # for security filter
    retrieved_chunks:  list[Document]
    reranked_chunks:   list[Document]
    answer:            str
    judge_scores:      dict            # faithfulness, relevancy, etc.
    retry_count:       int             # guards against infinite retry loop
```

---

### Migration path from current state

```
Phase 1 (now)
  └── OpenAI SDK router, no reranking, no judge
      └── Baseline working system — validate document flow end to end

Phase 2 — Add LangGraph + reranking
  └── Migrate chat_service.py to a LangGraph pipeline
  └── Add Cohere Rerank node after retrieval
  └── Measurable accuracy improvement without changing retrieval

Phase 3 — Add query rewriting
  └── Add HyDE or multi-query node before routing
  └── Run RAGAS offline to measure improvement vs Phase 2 baseline

Phase 4 — Add LLM judge (inline)
  └── Add RAGAS judge node after answer generation
  └── Wire retry edge: judge score < 0.70 → rewrite → retry (max 2 retries)

Phase 5 — Add document security
  └── Extend ingestion worker to fetch and store ACLs from each source
  └── Add user_groups to ChromaDB query filter in retriever node
  └── Add audit log table to PostgreSQL
```

Each phase is independent. Phase 3 does not require Phase 4 to be done first. The LangGraph state object accommodates all phases from Phase 2 onward without structural changes.

---

## Q10 — Third-Party Authentication Providers for Plan B

**Q: If we go with Plan B (managed identity platform), which third-party tools are available and which should we choose?**

Six managed identity providers are relevant for this stack (React + FastAPI, 9 departments, document-level permissions):

---

### Auth0 (by Okta)

Handles login, MFA, social login, and enterprise federation. Your app only validates the JWT — it never sees passwords. Groups are injected as custom JWT claims via Auth0 Actions (JavaScript).

- **Free tier:** 7,500 MAU
- **Paid:** from $23/month
- **SSO:** SAML, OIDC, Azure AD, Google, GitHub, 50+ providers
- **Groups:** Custom claims via Actions → `groups: ["hr", "hr-managers"]` in every JWT
- **Best for:** General purpose, mixed internal + external users, most mature ecosystem

---

### Okta (Workforce Identity Cloud)

Enterprise IT-first identity platform. Same parent as Auth0 but different product — Auth0 is developer-first, Okta is IT-first. The key differentiator is **SCIM lifecycle management**: when an employee is offboarded in the HR system, Okta automatically deactivates their access to every connected app including the RAG platform.

- **Free tier:** None (~$2/user/month)
- **SSO:** SAML, OIDC, deep AD sync
- **SCIM:** Employee joins/leaves org → access granted/revoked everywhere automatically
- **Best for:** Large enterprises where IT centrally manages all application access

---

### Clerk

Newest entrant, best developer experience. Pre-built React components drop directly into the frontend — sign-in page, user profile, org switcher — zero UI to build. The **Organizations** feature maps directly to departments.

```tsx
import { SignIn } from "@clerk/clerk-react";
<SignIn />   {/* complete sign-in UI — zero code */}
```

- **Free tier:** 10,000 MAU (most generous)
- **Paid:** from $25/month
- **SSO:** SAML, OIDC (paid plans)
- **Organizations:** Clerk Org = department; roles = hr-manager, analyst, etc. → injected as JWT claims
- **React SDK:** `@clerk/clerk-react` with pre-built components
- **Python SDK:** `clerk-backend-api`
- **Best for:** Developer teams wanting fastest time to production on React + FastAPI

---

### Firebase Authentication (Google)

Google's managed auth service. Free and simple. Group management is entirely manual via Firebase Admin SDK custom claims — not suitable for production document security without significant custom work.

- **Free tier:** Unlimited (email/password, social); phone 10k/month
- **Groups:** Not built-in — custom claims set manually per user
- **Best for:** PoC / prototype only

---

### AWS Cognito

Amazon's managed auth service. User Pool Groups map to `cognito:groups` JWT claim. Largest free tier but notoriously complex to configure.

- **Free tier:** 50,000 MAU
- **Paid:** $0.0055/MAU after 50k
- **SSO:** SAML, OIDC
- **Best for:** Teams already committed to AWS infrastructure

---

### WorkOS

Purpose-built for B2B SaaS — when selling this RAG platform as a product to other enterprises. Each enterprise customer self-configures their own SSO via an Admin Portal — no engineering effort per customer.

- **Paid:** ~$125/enterprise SSO connection/month
- **SCIM:** Built-in directory sync per customer
- **Best for:** If this platform is a product sold to multiple client organisations, not an internal tool

---

### Comparison

| | Auth0 | Okta | Clerk | Firebase | Cognito | WorkOS |
|---|---|---|---|---|---|---|
| **Developer experience** | ⭐⭐⭐⭐ | ⭐⭐ | ⭐⭐⭐⭐⭐ | ⭐⭐⭐⭐ | ⭐⭐ | ⭐⭐⭐ |
| **Free tier** | 7,500 MAU | None | 10,000 MAU | Unlimited | 50,000 MAU | Limited |
| **Enterprise SSO** | ✅ | ✅ | ✅ paid | ✅ paid | ✅ | ✅ |
| **SCIM lifecycle** | Partial | ✅ | ❌ | ❌ | ❌ | ✅ |
| **Native group model** | Roles + Actions | AD Groups | Organizations | Manual claims | User Pool Groups | Directory Groups |
| **React components** | ✅ | Partial | ✅ built-in | ✅ | ❌ | ❌ |
| **Best for** | General purpose | Enterprise IT | Developer speed | PoC | AWS shops | B2B SaaS product |

---

### Recommendation by scenario

| Scenario | Recommended |
|---|---|
| No existing IdP, want fastest path | **Clerk** |
| Organisation already on Auth0 | **Auth0** — stay on it |
| Organisation on Microsoft 365 | Skip Plan B → use **Plan C (Azure AD)** |
| IT team wants central lifecycle management | **Okta** |
| Infrastructure fully on AWS | **AWS Cognito** |
| Building as a product sold to enterprises | **WorkOS** |

**If starting today with no existing constraint: use Clerk.** Organizations map to your 9 departments, pre-built React components mean zero auth UI to build, free tier covers internal use. When enterprise SSO is needed, it is one configuration change in Clerk's dashboard — no code change in the app.

---

### Integration pattern (same for all providers)

The FastAPI middleware never changes between providers — only the JWKS URL and the JWT claim key where groups live:

```python
async def get_current_user(token: str = Depends(HTTPBearer())) -> CurrentUser:
    payload = validate_jwt(token.credentials, jwks_url=settings.auth_jwks_url)
    return CurrentUser(
        user_id = payload["sub"],
        groups  = payload.get(settings.auth_groups_claim, [])
        # Auth0:   "https://your-app/groups"
        # Clerk:   custom metadata field
        # Okta:    "groups"
        # Cognito: "cognito:groups"
    )
```

The ChromaDB filter, audit log, and routing logic are **never touched** when switching providers.

Full implementation details per provider: `docs/security.md` Plan B section.
