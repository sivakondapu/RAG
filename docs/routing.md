# Query Routing Strategy — Enterprise RAG

> How to route a user's question to the right ChromaDB collection(s) across HR, Finance, Legal, IT, Compliance, Travel, Procurement, and Admin knowledge bases.

Last updated: June 13, 2026

---

## The Problem

Documents are indexed into per-department ChromaDB collections (`hr_docs`, `finance_docs`, etc.). When a user asks a question, the system must decide which collection(s) to search. Searching the wrong collection returns zero results. Searching all collections wastes compute and increases latency.

The routing decision sits between the user's question and the vector search:

```
User question
      │
      ▼
  [ ROUTER ]  ← this is what we are choosing
      │
      ▼
 Which collection(s)?
      │
      ├── hr_docs
      ├── finance_docs
      ├── procurement_docs
      └── ...
```

---

## Option 1 — Federated Fan-out

### How it works

Embed the query once, then search **every** department collection in parallel. Merge all results by relevance score, deduplicate, and return the global top-k.

```
User question
  → embed (1 API call)
  → parallel search: hr_docs, finance_docs, legal_docs, it_docs,
                     compliance_docs, travel_docs, procurement_docs,
                     admin_docs, enterprise_rag_docs
  → merge all results, sort by score
  → return top-k globally
```

### Pros

| # | Benefit |
|---|---|
| 1 | **Zero miss guarantee** — if the answer exists anywhere, it will be found |
| 2 | **No routing errors** — no LLM call to classify intent, nothing to go wrong |
| 3 | **Cross-department queries handled natively** — "what is the travel policy for contractors?" hits both travel and procurement automatically |
| 4 | **Simplest implementation** — no new models or classifiers to maintain |
| 5 | **No cold-start problem** — works correctly from day one with zero training data |

### Cons

| # | Drawback |
|---|---|
| 1 | **Scales linearly with collection count** — 9 collections = 9 parallel ChromaDB queries per user question |
| 2 | **Higher ChromaDB load** — at scale (1000+ concurrent users), fan-out multiplies infrastructure pressure by 9× |
| 3 | **Score normalisation is non-trivial** — L2 distance scores are not directly comparable across collections if embedding distributions differ |
| 4 | **No relevance isolation** — a weak match from `admin_docs` can outrank a strong match from `hr_docs` if score calibration drifts |
| 5 | **No explainability** — user cannot tell which department answered their question without extra metadata work |

### When to use

- Small teams (< 50 concurrent users)
- Early stage / MVP — get something working before optimising
- Queries are frequently cross-departmental by nature
- Collections are few (< 6) and roughly equal in size

### Enterprise fit: ⭐⭐⭐ (good for PoC, risky at scale)

---

## Option 2 — LLM Query Router

### How it works

Before doing any vector search, call a fast/cheap LLM with a structured prompt asking it to classify which departments are relevant to the question. Then search only those collections. Fall back to full fan-out if the router is uncertain.

```
User question
  → Router LLM (gpt-4o-mini, ~50ms, ~0.001¢):
      "Which of [hr, finance, legal, it, compliance, travel, procurement, admin]
       are relevant to: 'what is the purchase limit for manager approval'?"
      → returns: ["procurement", "finance"]
  → embed query (1 API call)
  → parallel search: procurement_docs, finance_docs only
  → merge, return top-k
```

The router prompt includes the department list, brief descriptions of each, and a confidence threshold. If confidence is below threshold, fall back to Option 1.

### Pros

| # | Benefit |
|---|---|
| 1 | **Targeted search** — only relevant collections are queried, reducing noise |
| 2 | **Lower latency at scale** — 2 collection queries instead of 9 for most questions |
| 3 | **Natural cross-dept handling** — router can return multiple departments: `["hr", "legal"]` for "contractor employment terms" |
| 4 | **Explainable** — user can see "Searched: HR, Legal" in the UI |
| 5 | **Graceful fallback** — uncertain queries fan-out automatically, so nothing is lost |
| 6 | **Industry standard** — used by Glean, Guru, Notion AI, Microsoft Copilot for M365 |

### Cons

| # | Drawback |
|---|---|
| 1 | **Extra LLM latency** — adds 200–500ms per query even with the fastest models |
| 2 | **Router can misclassify** — "expense report approval limit" might be routed to `finance` only, missing a `procurement` policy that also applies |
| 3 | **Prompt maintenance** — as departments grow, the routing prompt must be updated |
| 4 | **Two API calls** — router + embeddings, both billable; cost matters at millions of queries/month |
| 5 | **Requires department descriptions** — router quality depends on how well each department's scope is described in the prompt |

### Router prompt design (example)

```
You are a query router for an enterprise knowledge base.
Given a user question, return the JSON list of departments whose documents
are most likely to contain the answer.

Departments:
- hr: employee policies, leave, benefits, performance, hiring
- finance: budgets, expense reports, purchase approvals, invoices, audits
- legal: contracts, NDAs, compliance obligations, litigation
- it: systems, software licences, security, infrastructure, helpdesk
- compliance: regulatory requirements, data protection, ISO, SOC2
- travel: travel booking, expense claims, visa, per-diem rates
- procurement: vendor management, purchase orders, supplier contracts
- admin: facilities, office management, company-wide announcements

Question: "{question}"

Return ONLY a JSON array of department names, most relevant first.
Maximum 3 departments. If unsure, return all departments.
Example: ["finance", "procurement"]
```

### When to use

- Production systems with > 100 concurrent users
- Clear departmental boundaries between document types
- Cost and latency matter (SLA-bound products)
- You want explainability ("your answer came from HR and Legal")
- departments have well-defined, non-overlapping scopes

### Enterprise fit: ⭐⭐⭐⭐⭐ (recommended for production)

---

## Option 3 — Metadata-filtered Single Collection

### How it works

Abandon per-department collections entirely. Index all documents into **one** collection (`enterprise_rag_docs`), tagging each chunk with a `department` metadata field. At query time, apply a ChromaDB metadata filter.

```
All documents → enterprise_rag_docs
  chunk metadata: { department: "hr", source: "leave_policy.pdf", ... }

User question
  → embed (1 API call)
  → ChromaDB query with where={"department": {"$in": ["hr", "finance"]}}
  → top-k from filtered results
```

Department scope can be determined by the router (Option 2 hybrid), the user's profile, or a UI selector.

### Pros

| # | Benefit |
|---|---|
| 1 | **Best scalability** — one collection, one query, regardless of department count |
| 2 | **Operationally simplest** — one collection to back up, monitor, tune |
| 3 | **Flexible at query time** — filter by department, by author, by date, by source system — all via metadata |
| 4 | **Cross-dept queries are a single search** — no merging or fan-out needed |
| 5 | **Easiest to add new departments** — just start tagging chunks with a new department name |
| 6 | **Used at largest scale** — Salesforce Einstein, ServiceNow, Elastic Enterprise Search all use this model |

### Cons

| # | Drawback |
|---|---|
| 1 | **No data isolation** — a bug in the filter returns documents from all departments |
| 2 | **Permission boundary is software-enforced only** — if the filter is bypassed (bug, mis-config), all data is visible |
| 3 | **Single collection is a blast radius** — a corrupt index or bad migration affects all departments at once |
| 4 | **ChromaDB metadata filtering is AND/OR only** — complex access control (e.g., "show finance but not CFO-only docs") requires multiple filter fields |
| 5 | **Migration required** — moving from per-dept to single collection requires re-indexing all documents |
| 6 | **Embedding space saturation** — a single collection with millions of chunks from very different domains can produce less precise results than focused per-dept collections |

### When to use

- Millions of documents, hundreds of departments
- Strong DevOps maturity — metadata tagging discipline is enforced at ingestion
- Regulatory compliance does NOT require hard data isolation between departments
- You need dynamic, user-driven filtering beyond just department (e.g., "show only documents I have access to")

### Enterprise fit: ⭐⭐⭐⭐ (best at scale, needs discipline)

---

## Comparison Summary

| Dimension | Fan-out | LLM Router | Single Collection |
|---|---|---|---|
| **Implementation effort** | Low | Medium | High (re-index) |
| **Query latency** | Medium (parallel) | Low–Medium | Lowest |
| **Accuracy** | High (no miss) | High (targeted) | Medium–High |
| **Scale ceiling** | ~50 concurrent | ~10,000 concurrent | Unlimited |
| **Cross-dept queries** | Native | Router returns multiple | Native |
| **Data isolation** | Hard (separate collections) | Hard (separate collections) | Soft (metadata filter only) |
| **Explainability** | Low | High | Medium |
| **Operational complexity** | Low | Medium | Low |
| **Cost per query** | 9× embed cost | 1× embed + 1× LLM | 1× embed |
| **Best for** | PoC / small teams | Production RAG | Hyperscale |

---

## Recommended Path for This Project

### Phase 1 (now) — LLM Router

Implement Option 2. The per-department collection architecture is already in place and this is the best fit for a production enterprise assistant serving 9 departments.

```
ChatService
  └── RouterLLM.classify(question) → ["procurement"]
  └── parallel search procurement_docs (+ fan-out fallback if uncertain)
  └── merge → answer
```

### Phase 2 (> 500k documents) — Hybrid

Keep the LLM router for department selection but switch to Option 3 within each department for sub-department filtering (team, project, clearance level):

```
Router → ["finance"]
  → search finance_docs where metadata.team = "AP" and metadata.clearance = "standard"
```

### Phase 3 (hyperscale) — Full Option 3

Consolidate into one collection with rich metadata. By this point you have the operational maturity and document volume to justify the migration.

---

## LLM Router — Implementation Ideas and Technology Stack

This section covers every realistic approach to implementing the LLM router, with honest trade-offs on each. We are already committed to Option 2 (LLM Router). The question is *how* to build it.

---

### Approach A — Zero-shot LLM Prompt with JSON Mode (current recommendation)

**How it works:**

Send a single prompt to a fast/cheap LLM instructing it to return a JSON array of department names. No training data needed. No frameworks. Plain OpenAI SDK call.

```python
# rag/router.py
from openai import OpenAI

DEPT_DESCRIPTIONS = {
    "hr":          "employee policies, leave, payroll, benefits, performance, hiring, onboarding",
    "finance":     "budgets, expense reports, purchase approvals, invoices, financial audits",
    "legal":       "contracts, NDAs, litigation, employment law, IP",
    "it":          "systems, software licences, cybersecurity, infrastructure, helpdesk",
    "compliance":  "regulatory requirements, data protection, ISO, SOC2, GDPR",
    "travel":      "travel booking, per-diem, expense claims, visa, accommodation",
    "procurement": "vendor management, purchase orders, supplier contracts, RFPs, SOWs",
    "admin":       "facilities, office management, company-wide announcements",
}

SYSTEM_PROMPT = """
You are a query router for an enterprise knowledge base split into departments.
Given a user question, return a JSON array of department names most likely to contain the answer.
Return at most 3. If genuinely unsure, return all departments.
Respond with ONLY a JSON array, no explanation.

Departments:
{dept_list}
""".strip()

def classify(question: str) -> list[str]:
    client = OpenAI()
    dept_list = "\n".join(f"- {k}: {v}" for k, v in DEPT_DESCRIPTIONS.items())
    response = client.chat.completions.create(
        model="gpt-4o-mini",
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT.format(dept_list=dept_list)},
            {"role": "user",   "content": f'Question: "{question}"\nReturn: {{"departments": [...]}}'},
        ],
        temperature=0,
        max_tokens=60,
    )
    data = json.loads(response.choices[0].message.content)
    return data.get("departments", list(DEPT_DESCRIPTIONS.keys()))
```

**Technology stack:**
- OpenAI SDK (`openai>=1.0`)
- Model: `gpt-4o-mini` (cheapest, fastest, ~200ms)
- No extra libraries — already in the project

**Pros:**
- Simplest implementation — under 50 lines of code
- Zero training data needed — works from day one
- Easy to maintain — update department descriptions in one dict
- Structured output via `response_format={"type": "json_object"}` — no parsing hacks

**Cons:**
- Still an LLM call on every query (~200ms, ~0.001¢)
- Hallucinations possible on highly ambiguous questions (rare but real)
- No learning from past mistakes — static prompt

**Confidence threshold:** If router returns more than 4 departments, treat it as "unsure" and fan-out to all. This avoids the case where the LLM is uncertain but returns a partial list.

**Latency:** ~150–300ms (gpt-4o-mini, no streaming needed for router)
**Cost:** ~$0.000001 per query (negligible)

---

### Approach B — OpenAI Structured Outputs with Pydantic (stricter, safer)

**How it works:**

Same as Approach A but uses OpenAI's newer `response_format` with a Pydantic schema, which guarantees valid JSON and correct field names — no parsing failures possible.

```python
from pydantic import BaseModel
from openai import OpenAI

class RouterResult(BaseModel):
    departments: list[str]
    confidence: float          # 0.0–1.0 — LLM self-assessed confidence

client = OpenAI()
result = client.beta.chat.completions.parse(
    model="gpt-4o-mini",
    messages=[...],
    response_format=RouterResult,
)
output: RouterResult = result.choices[0].message.parsed

if output.confidence < 0.70:
    return list(DEPT_DESCRIPTIONS.keys())   # fan-out fallback
return output.departments
```

**Technology stack:**
- OpenAI SDK (`openai>=1.40` for `.parse()`)
- Pydantic v2 (already in project)

**Pros:**
- Guaranteed schema — `departments` will always be a list of strings
- Can extract a `confidence` score in the same call — no second LLM call needed
- Pydantic validation catches bad department names automatically

**Cons:**
- Slightly newer API — requires `openai>=1.40`
- Confidence is LLM self-reported — not calibrated, but useful as a soft signal

**This is the preferred implementation.** Structured Outputs eliminate an entire class of runtime errors (malformed JSON, wrong field names) with zero extra cost.

---

### Approach C — Embedding Similarity Router (no LLM call)

**How it works:**

Pre-compute an embedding for a representative "anchor" sentence for each department. At query time, embed the user's question and compute cosine similarity against all 8 department anchors. Route to the top-1 or top-2 most similar departments.

```python
# Pre-computed at startup
DEPT_ANCHORS = {
    "hr":          "employee leave policy benefits payroll performance review",
    "finance":     "budget expense invoice purchase approval financial audit",
    "legal":       "contract NDA litigation employment law intellectual property",
    "it":          "software infrastructure security helpdesk systems access",
    "compliance":  "regulation data protection ISO SOC2 GDPR audit",
    "travel":      "travel booking flight hotel per diem visa expense claim",
    "procurement": "vendor supplier purchase order RFP statement of work",
    "admin":       "office facilities announcement company policy management",
}

# At startup: embed all anchors once
anchor_embeddings = {dept: embed(text) for dept, text in DEPT_ANCHORS.items()}

# At query time
def classify(question: str) -> list[str]:
    q_emb = embed(question)
    scores = {dept: cosine(q_emb, emb) for dept, emb in anchor_embeddings.items()}
    sorted_depts = sorted(scores, key=scores.get, reverse=True)
    top_score = scores[sorted_depts[0]]
    if top_score < 0.60:          # low confidence threshold → fan-out
        return list(DEPT_ANCHORS.keys())
    return sorted_depts[:2]       # top 2 departments
```

**Technology stack:**
- Same embedding model already used for indexing (`text-embedding-3-small` or FastEmbed)
- `numpy` for cosine similarity (already available)
- No extra LLM call — reuses the embedding call that was going to happen anyway

**Pros:**
- No extra API call — embedding is already done as part of the search pipeline
- Fastest possible — cosine similarity is nanoseconds after embed
- Zero extra cost — shares the embedding API call
- Fully deterministic — same question always routes the same way

**Cons:**
- Less accurate for ambiguous or multi-topic questions (e.g., "contractor expense approval" — travel? procurement? finance?)
- Anchor sentence quality matters a lot — bad anchors = bad routing
- No confidence score — just a distance metric; threshold tuning required
- Cannot handle conversational context ("based on what you just told me about leave...")

**Best for:** High-volume, cost-sensitive deployment where the router LLM call is a meaningful cost. Can be used as a **pre-filter** before the LLM router: if embedding similarity is very high (> 0.85), skip the LLM call entirely.

---

### Approach D — Keyword/Rule-based Hybrid Pre-filter + LLM fallback

**How it works:**

Maintain a dictionary of high-signal keywords per department. If the question contains clear keyword matches, route immediately without an LLM call. Only fall through to the LLM for ambiguous questions.

```python
DEPT_KEYWORDS = {
    "hr":          ["leave", "vacation", "salary", "payroll", "onboarding", "performance review", "resignation"],
    "finance":     ["invoice", "budget", "expense", "reimbursement", "purchase limit", "capex", "opex"],
    "legal":       ["contract", "nda", "lawsuit", "intellectual property", "breach", "liability"],
    "it":          ["password", "vpn", "software", "access request", "laptop", "cybersecurity"],
    "compliance":  ["gdpr", "soc2", "iso 27001", "data breach", "regulatory", "audit trail"],
    "travel":      ["flight", "hotel", "per diem", "visa", "travel booking", "business trip"],
    "procurement": ["vendor", "purchase order", "rfp", "supplier", "sow", "contract renewal"],
    "admin":       ["office", "parking", "facilities", "reception", "canteen", "building access"],
}

def classify(question: str) -> list[str]:
    q = question.lower()
    matched = [dept for dept, kws in DEPT_KEYWORDS.items() if any(kw in q for kw in kws)]
    if len(matched) == 1:
        return matched          # unambiguous → no LLM call needed
    if len(matched) == 2:
        return matched          # clear cross-dept → return both
    return llm_classify(question)   # ambiguous → fallback to LLM
```

**Technology stack:**
- Pure Python — no external dependencies
- LLM fallback: Approach A or B for ambiguous cases

**Pros:**
- Zero cost for unambiguous questions (estimated 40–60% of real enterprise queries)
- Zero latency for keyword-matched queries
- Fully inspectable and debuggable — you can see exactly why a decision was made
- Easy to tune — add/remove keywords without touching ML

**Cons:**
- Keywords must be maintained as language evolves ("WFH policy" is an HR question but "WFH" might not be in the list)
- Brittle for paraphrasing ("monthly remuneration disbursement" = "payroll" but keywords miss it)
- Two-tier logic adds code complexity
- False positives possible (document mentioning "vendor invoice" routes to both finance and procurement)

**Best for:** Cost-optimised production where the majority of queries are well-understood and repetitive.

---

### Approach E — LangGraph with Structured Outputs on every node (full pipeline)

**How it works:**

Model the entire query pipeline as a LangGraph state machine. Each node that calls an LLM uses **OpenAI Structured Outputs with a Pydantic schema** — the same mechanism as Approach B. Every LLM response in the graph is guaranteed to be a valid, typed Python object. No JSON parsing, no `.get()` fallbacks, no schema drift between nodes.

The graph handles routing, query rewriting, sub-query breakdown, retrieval, relevance grading, and the final answer. If any step produces low-quality output, the graph loops back rather than surfacing a bad answer.

```
                        ┌─────────────────────────────────┐
                        │         RAGGraphState            │
                        │  question: str                   │
                        │  rewritten_question: str | None  │
                        │  sub_queries: list[str]          │
                        │  collections: list[str]          │
                        │  chunks: list[Document]          │
                        │  grade: bool                     │
                        │  retries: int                    │
                        │  answer: str                     │
                        └─────────────────────────────────┘

User question
      │
      ▼
┌─────────────┐   RouteResult(departments, confidence)
│  route node │ ──────────────────────────────────────→ collections[]
└──────┬──────┘   (Pydantic Structured Output)
       │
       ▼
┌──────────────────┐   QueryBreakdownResult(sub_queries, is_complex)
│  breakdown node  │ ─────────────────────────────────────────────→ sub_queries[]
└──────┬───────────┘   (Pydantic Structured Output — only if is_complex=True)
       │
       ▼
┌──────────────┐
│ retrieve node│→ parallel ChromaDB search across selected collections
└──────┬───────┘   (one search per sub_query if broken down, merged)
       │
       ▼
┌─────────────┐   GradeResult(relevant, reason, confidence)
│  grade node │ ──────────────────────────────────────→ relevant?
└──────┬──────┘   (Pydantic Structured Output)
       │
    relevant=True              relevant=False && retries < 2
       │                              │
       ▼                              ▼
┌─────────────┐            ┌──────────────────────┐   RewriteResult(rewritten, strategy)
│ answer node │            │ rewrite/re-route node │ ──────────────────────────────────→ loop back
└─────────────┘            └──────────────────────┘   (Pydantic Structured Output)
```

**Pydantic schemas for each LLM node:**

```python
# rag/graph/schemas.py
from pydantic import BaseModel, Field
from typing import Literal

class RouteResult(BaseModel):
    departments: list[str] = Field(description="Departments to search, most relevant first")
    confidence: float       = Field(ge=0.0, le=1.0, description="Router confidence 0–1")

class QueryBreakdownResult(BaseModel):
    is_complex: bool         = Field(description="True if question has multiple independent sub-questions")
    sub_queries: list[str]   = Field(description="One sub-query per distinct information need; identical to original if not complex")

class GradeResult(BaseModel):
    relevant: bool           = Field(description="True if retrieved chunks answer the question")
    confidence: float        = Field(ge=0.0, le=1.0)
    reason: str              = Field(description="One sentence explaining the grade")

class RewriteResult(BaseModel):
    rewritten: str           = Field(description="Improved version of the original question")
    strategy: Literal["rephrase", "broaden", "decompose", "fallback_all"]
    expand_to_all_depts: bool = Field(description="True if re-routing should include all departments")
```

**Node implementations (each uses `.parse()` for guaranteed schema):**

```python
# rag/graph/nodes.py
from openai import AsyncOpenAI
from .schemas import RouteResult, QueryBreakdownResult, GradeResult, RewriteResult

client = AsyncOpenAI()

async def route_node(state: RAGGraphState) -> dict:
    result = await client.beta.chat.completions.parse(
        model="gpt-4o-mini",
        response_format=RouteResult,
        temperature=0,
        messages=[
            {"role": "system", "content": ROUTE_SYSTEM_PROMPT},
            {"role": "user",   "content": state["question"]},
        ],
    )
    out: RouteResult = result.choices[0].message.parsed
    collections = out.departments if out.confidence >= 0.70 else ALL_DEPTS
    return {"collections": collections}

async def breakdown_node(state: RAGGraphState) -> dict:
    result = await client.beta.chat.completions.parse(
        model="gpt-4o-mini",
        response_format=QueryBreakdownResult,
        temperature=0,
        messages=[
            {"role": "system", "content": BREAKDOWN_SYSTEM_PROMPT},
            {"role": "user",   "content": state["question"]},
        ],
    )
    out: QueryBreakdownResult = result.choices[0].message.parsed
    return {"sub_queries": out.sub_queries, "is_complex": out.is_complex}

async def grade_node(state: RAGGraphState) -> dict:
    context = "\n\n".join(c.page_content for c in state["chunks"][:5])
    result = await client.beta.chat.completions.parse(
        model="gpt-4o-mini",
        response_format=GradeResult,
        temperature=0,
        messages=[
            {"role": "system", "content": GRADE_SYSTEM_PROMPT},
            {"role": "user",   "content": f"Question: {state['question']}\n\nContext:\n{context}"},
        ],
    )
    out: GradeResult = result.choices[0].message.parsed
    return {"grade": out.relevant, "grade_reason": out.reason}

async def rewrite_node(state: RAGGraphState) -> dict:
    result = await client.beta.chat.completions.parse(
        model="gpt-4o-mini",
        response_format=RewriteResult,
        temperature=0,
        messages=[
            {"role": "system", "content": REWRITE_SYSTEM_PROMPT},
            {"role": "user",   "content": f"Original: {state['question']}\nGrade reason: {state.get('grade_reason', '')}"},
        ],
    )
    out: RewriteResult = result.choices[0].message.parsed
    new_question = out.rewritten
    new_depts = ALL_DEPTS if out.expand_to_all_depts else state["collections"]
    return {"rewritten_question": new_question, "collections": new_depts, "retries": state["retries"] + 1}
```

**LangGraph wiring:**

```python
# rag/graph/graph.py
from langgraph.graph import StateGraph, END
from .nodes import route_node, breakdown_node, retrieve_node, grade_node, rewrite_node, answer_node
from .state import RAGGraphState

def build_graph() -> StateGraph:
    g = StateGraph(RAGGraphState)
    g.add_node("route",     route_node)
    g.add_node("breakdown", breakdown_node)
    g.add_node("retrieve",  retrieve_node)
    g.add_node("grade",     grade_node)
    g.add_node("rewrite",   rewrite_node)
    g.add_node("answer",    answer_node)

    g.set_entry_point("route")
    g.add_edge("route",     "breakdown")
    g.add_edge("breakdown", "retrieve")
    g.add_edge("retrieve",  "grade")
    g.add_conditional_edges("grade", lambda s: "answer" if s["grade"] or s["retries"] >= 2 else "rewrite")
    g.add_edge("rewrite",   "retrieve")   # re-retrieve with new question + collections
    g.add_edge("answer",    END)
    return g.compile()
```

**Technology stack:**
- `langgraph>=0.2` (new dependency)
- `langchain>=0.3` (already in project)
- OpenAI SDK `>=1.40` (for `.parse()` — same requirement as Approach B)
- Pydantic v2 (already in project)
- All LLM nodes use `gpt-4o-mini` with `response_format=<PydanticModel>` — **no raw JSON mode anywhere**

**Pros:**
- Every LLM call returns a typed Pydantic object — zero schema drift, zero parsing failures across the pipeline
- Self-correcting — grade node detects bad retrieval, rewrite node generates a better question, graph loops back automatically
- Query breakdown handles compound questions natively ("what is the travel policy AND the leave balance?")
- Query rewriting improves recall when the original question is vague
- Composable — add HyDE, reranking, or a step-back node without touching existing nodes
- Full streaming support — LangGraph can stream intermediate state (routing decision, retrieved chunks) to the frontend
- LangSmith tracing shows the exact execution path, node outputs, and latency for every query

**Cons:**
- Most complex implementation — graph state, node definitions, conditional edges, retry logic (~400 lines)
- Adds ~300ms per re-routing cycle if grade node triggers rewrite (but capped at 2 retries)
- LangGraph API still evolves — pin version carefully
- Harder to debug locally without LangSmith — execution path is dynamic

**When to move to this:** When query rewriting and/or compound question breakdown are required. Both are planned for Phase 2. Starting with Approach B now means the `RouteResult` schema and `route_node` logic can be extracted directly into the LangGraph graph with minimal refactoring — the routing logic does not change, only the orchestration around it does.

**Migration path from Approach B:**

```
Approach B (now)                    Approach E (Phase 2)
─────────────────────               ─────────────────────────────────
router.py:DepartmentRouter     →    graph/nodes.py:route_node
  (same prompt, same schema)          (RouteResult schema identical)
chat_service.py (linear)       →    graph/graph.py (state machine)
  classify → search → answer          route → breakdown → retrieve → grade → rewrite → answer
```

The Pydantic schemas are forward-compatible — `RouteResult` defined in Approach B is reused unchanged in the LangGraph node.

---

### Approach G — SME-seeded Routing Collection (semantic routing index)

**How it works:**

A dedicated ChromaDB collection (`routing_index`) stores example queries contributed by Subject Matter Experts (SMEs) for each department and subdepartment. Each chunk is a single example question, tagged with `department` and `subdepartment` metadata.

At query time:
1. Embed the user's question (same model, same call as the retrieval embedding)
2. Search `routing_index` — get the top-k most semantically similar example queries
3. Extract the `department` and `subdepartment` from their metadata
4. Aggregate by department using a weighted confidence score (similarity score × match count)
5. Return a **ranked list of `(department, confidence)` pairs** — not just the top one

This ranked list becomes the input to the LangGraph pipeline. The graph works through it tier by tier.

**`routing_index` collection structure:**

```
collection: routing_index
  chunk: "how many days of annual leave do I have?"
    metadata: { department: "hr", subdepartment: "leave_policy", sme_id: "john.doe", created_at: "2026-06-13" }

  chunk: "what is the process to submit an expense claim?"
    metadata: { department: "finance", subdepartment: "expense_claims", sme_id: "jane.smith", created_at: "2026-06-13" }

  chunk: "how do I raise a purchase order for a new vendor?"
    metadata: { department: "procurement", subdepartment: "purchase_orders", sme_id: "ops_team", created_at: "2026-06-13" }

  chunk: "what is the contractor onboarding process?"
    metadata: { department: "hr", subdepartment: "onboarding", sme_id: "john.doe", created_at: "2026-06-13" }
            ← also relevant to: procurement (cross-dept — SME flags it with dept: "procurement")
```

**Routing collection query:**

```python
# rag/routing_index.py
import chromadb
from collections import defaultdict

def query_routing_index(question: str, embedder, chroma_client, top_k: int = 10) -> list[tuple[str, str, float]]:
    """
    Returns a ranked list of (department, subdepartment, confidence) tuples.
    confidence is a weighted aggregate: similarity_score * match_count, normalised to [0, 1].
    """
    collection = chroma_client.get_collection("routing_index")
    q_embedding = embedder.embed_query(question)

    results = collection.query(
        query_embeddings=[q_embedding],
        n_results=top_k,
        include=["metadatas", "distances"],
    )
    metadatas  = results["metadatas"][0]
    distances  = results["distances"][0]   # L2 distance — lower = more similar
    scores     = [1 / (1 + d) for d in distances]  # convert to similarity 0–1

    # Aggregate per department
    dept_scores: dict[str, list[float]] = defaultdict(list)
    dept_subdepts: dict[str, str] = {}
    for meta, score in zip(metadatas, scores):
        dept = meta["department"]
        dept_scores[dept].append(score)
        if dept not in dept_subdepts or score > max(dept_scores[dept][:-1], default=0):
            dept_subdepts[dept] = meta.get("subdepartment", "")

    # Weighted confidence: mean similarity × log(1 + match_count)
    import math
    ranked = []
    for dept, s_list in dept_scores.items():
        confidence = (sum(s_list) / len(s_list)) * math.log1p(len(s_list))
        confidence = min(confidence, 1.0)
        ranked.append((dept, dept_subdepts[dept], round(confidence, 3)))

    return sorted(ranked, key=lambda x: x[2], reverse=True)
```

**SME contribution interface:**

```
POST /api/v1/admin/routing-index
{
  "question": "how do I apply for study leave?",
  "department": "hr",
  "subdepartment": "leave_policy",
  "note": "Asked 3 times this week"
}
```

SMEs use a simple admin UI (or API call) to add new example queries. No model retraining, no code changes. The embedding is computed at index time and stored in `routing_index`. New examples are live immediately.

**Technology stack:**
- ChromaDB (already in stack) — dedicated collection `routing_index`
- Same embedding model already used for document retrieval — zero extra API setup
- FastAPI admin endpoint for SME contributions
- Optional: simple admin UI page in the frontend

**Pros:**
- **Zero LLM call for routing** — pure embedding similarity, fastest possible
- **SME-curated, domain-accurate** — real example queries from domain experts, not generic keyword lists
- **Subdepartment granularity** — routes to `hr/leave_policy` not just `hr`; retrieval can use subdepartment as an additional metadata filter
- **Self-improving without code changes** — SMEs add examples as new edge cases are discovered; accuracy improves over time
- **Returns a ranked list, not just one answer** — confidence scores for all departments, enabling the tier-2 cascade
- **Auditable** — every routing example has `sme_id` and `created_at`; you can see exactly why a query was routed a particular way
- **Cross-dept queries handled naturally** — SME can tag a single example with multiple departments

**Cons:**
- Cold-start problem — needs a minimum viable set of example queries per department before it works well (target: 20–50 per subdepartment)
- Quality depends on SME coverage — obscure questions with no similar examples will have low confidence and fall through to LLM fallback
- Routing collection must be maintained — stale or misleading examples degrade accuracy
- Requires SME onboarding effort upfront

**Seeding strategy:**

| Phase | Action | Target |
|---|---|---|
| Before go-live | Each department SME contributes 30–50 example queries across their subdepartments | ~300 total entries across 8 depts |
| Week 1–4 post-launch | Monitor low-confidence queries in logs; SMEs add examples for missed patterns | +50–100 entries/week |
| Ongoing | Grade node failures logged to a "review queue" → SMEs classify and add back | Self-maintaining |

---

### Approach F — User-group-aware Routing (no LLM, use Clerk groups)

**How it works:**

Skip the router entirely. Use the user's Clerk group membership to determine which collections to search. A user in the `hr` group searches `hr_docs`. A user with `*` (admin) searches all collections.

```python
def collections_for_user(user_groups: list[str], all_depts: list[str]) -> list[str]:
    if "*" in user_groups:
        return all_depts
    return [f"{g}_docs" for g in user_groups if g in all_depts]
```

**Technology stack:**
- Pure Python — zero dependencies, zero API calls

**Pros:**
- Zero latency, zero cost
- Enforces access control at routing time (not just at retrieval time)
- Works correctly from day one — no training, no prompts

**Cons:**
- **Ignores question intent entirely** — an HR user asking an IT question (e.g., "how do I request a new laptop?") will never find the answer in `it_docs`
- Breaks cross-department queries completely
- Users with multiple groups get fan-out again

**Best for:** Strict permission-first environments where a user should ONLY ever see their own department's data, even if they're asking a question answered by another department. Not suitable as the primary router if cross-department answers are ever needed.

---

## Technology Stack Comparison

| Approach | Extra Dependencies | LLM Calls | Output Schema | Latency Added | Cost/Query | Accuracy | Self-correcting |
|---|---|---|---|---|---|---|---|
| **A — Zero-shot JSON** | none | 1 (router) | JSON mode (soft) | ~200ms | ~$0.000001 | High | No |
| **B — Structured Outputs** | `openai>=1.40` | 1 (router) | Pydantic (hard) | ~200ms | ~$0.000001 | High | No |
| **C — Embedding Similarity** | numpy | 0 | n/a | ~5ms | $0 | Medium | No |
| **D — Keyword + LLM fallback** | none | 0–1 | Pydantic (hard, via B) | 0–200ms | ~$0 avg | Medium-High | No |
| **E — LangGraph + Structured Outputs** | `langgraph`, `openai>=1.40` | 2–4 per node | Pydantic (hard, all nodes) | 400ms–1.2s | ~$0.000005 | Very High | **Yes** |
| **F — User Groups** | none | 0 | n/a | ~0ms | $0 | Low | No |
| **G — SME Routing Collection** | ChromaDB (existing) | 0 (embedding only) | metadata | ~10ms | $0 | High (with seeding) | No (feeds into E) |

---

## Recommended Implementation for This Project (June 2026)

### Complete Pipeline Diagram

```
 USER QUESTION
       │
       ▼
╔══════════════════════════════════════════════════════════════════╗
║  PRE-GUARDRAIL   [programmatic + gpt-4o-mini]                   ║
║                                                                  ║
║  Layer 1 — programmatic (zero LLM cost, microseconds):          ║
║    · Prompt injection patterns ("ignore instructions", "###")   ║
║    · Off-topic fast signals ("weather", "recipe", "sports")     ║
║    · PII regex (email, phone, SSN) → redact & continue          ║
║  Layer 2 — LLM (PreGuardrailResult, only if layer 1 ambiguous): ║
║    · harmful_intent · off_topic · prompt_injection              ║
╚══════╤═══════════════════════════════════════╤════════════════════╝
       │ safe                          blocked  │ (injection/harmful/
       │ (PII redacted in question)    ◄────────┘  off-topic)
       │                               │
       │                               ▼
       │                       END ✗  block_reason returned to user
       ▼
┌─────────────────────────────────────────────────────────────────┐
│  PRE-REWRITE   [gpt-4o-mini]   ← conditional                   │
│                                                                 │
│  Fires when: question < 6 words, vague, unresolved pronouns     │
│  PreRewriteResult(needs_rewrite, rewritten, reason)             │
│  Output: active_question  (original if no rewrite needed)       │
└──────╤──────────────────────────────────────────────────────────┘
       │
       ▼
┌─────────────────────────────────────────────────────────────────┐
│  QUERY ANALYSIS   [gpt-4o-mini]   ← 1 LLM call, 2 outputs      │
│                                                                 │
│  QueryAnalysisResult:                                           │
│   · sub_queries[]  — split compound questions into parts        │
│     "travel policy AND expense limit?" → [q1, q2]              │
│     simple question                   → [question]             │
│   · complexity: simple | moderate | complex                     │
│     → selects llm_model  (grade + answer)                       │
│     → selects judge_model (one tier up from llm_model)          │
└──────╤──────────────────────────────────────────────────────────┘
       │
       ▼
╔══════════════════════════════════════════════════════════════════╗
║  TIER 1 — SME ROUTING COLLECTION   [embedding only, $0]         ║
║                                                                  ║
║  embed(active_question) → search routing_index (ChromaDB)        ║
║  Aggregate by dept: weighted confidence = mean_sim × log(count) ║
║                                                                  ║
║  routing_candidates (ranked):                                    ║
║    [("hr",          "leave_policy",      confidence=0.91),      ║
║     ("finance",     "expense_claims",    confidence=0.43),      ║
║     ("procurement", "purchase_orders",   confidence=0.21)]      ║
╚══════╤═══════════════════════════════════════════════════════════╝
       │ candidates[] passed into LangGraph state
       ▼
╔══════════════════════════════════════════════════════════════════╗
║  TIER 2 — LANGGRAPH PIPELINE   (Approach E)                     ║
║                                                                  ║
║  ┌─────────────────────────────────────────────────────────┐    ║
║  │  ROUTE & RETRIEVE   [embedding only]                    │◄───╫─────────────┐
║  │                                                         │    ║             │
║  │  candidate[index]:  ("hr", "leave_policy", conf=0.91)  │    ║             │
║  │  conf ≥ 0.70 → use hr_docs                             │    ║             │
║  │  conf < 0.70 → use it, grade decides                   │    ║             │
║  │                                                         │    ║             │
║  │  Fan-out per sub_query (parallel):                      │    ║             │
║  │   sub_q1 → route → retrieve(hr_docs,   subdept filter) │    ║             │
║  │   sub_q2 → route → retrieve(finance_docs)              │    ║             │
║  │   sub_qN → route → retrieve(...)                       │    ║             │
║  │          └─────────────────┘                           │    ║             │
║  │                    ▼                                   │    ║             │
║  │               MERGE & DEDUPLICATE   [Python]           │    ║             │
║  └─────────────────────────┬───────────────────────────── ┘    ║             │
║                             │                                   ║             │
║                             ▼                                   ║             │
║  ┌─────────────────────────────────────────────────────────┐    ║             │
║  │  GRADE   [llm_model]   ← Gate 1                        │    ║             │
║  │                                                         │    ║             │
║  │  GradeResult(relevant, confidence, reason)              │    ║             │
║  │                                                         │    ║             │
║  │  relevant = True ──────────────────────────────────────►│    ║             │
║  │                                                         │    ║             │
║  │  relevant = False:                                      │    ║             │
║  │   ├─ same dept fixable                                  │    ║             │
║  │   │   → CORRECTIVE REWRITE  [gpt-4o-mini]              │    ║             │
║  │   │     rephrase/broaden/add_context ───────────────────╫────╫─────────────┤
║  │   │                                                     │    ║             │ loop back
║  │   ├─ different dept needed                              │    ║             │
║  │   │   → candidate_index += 1 ───────────────────────── ╫────╫─────────────┤
║  │   │                                                     │    ║             │
║  │   └─ all SME candidates exhausted                       │    ║             │
║  │       → TIER 3: LLM FALLBACK  [gpt-4o-mini]            │    ║             │
║  │         RouteResult(departments, confidence)             │    ║             │
║  │         (Approach B — LLM suggests new depts) ──────────╫────╫─────────────┘
║  └─────────────────────────────────────────────────────────┘    ║
║                                                                  ║
╚══════╤═══════════════════════════════════════════════════════════╝
       │ grade passed
       ▼
┌─────────────────────────────────────────────────────────────────┐
│  ANSWER   [llm_model]                                           │
│                                                                 │
│  Generate final answer from merged + graded chunks              │
│  Streaming output supported via LangGraph                       │
└──────╤──────────────────────────────────────────────────────────┘
       │
       ▼
┌─────────────────────────────────────────────────────────────────┐
│  JUDGE   [judge_model]   ← Gate 2                               │
│                                                                 │
│  JudgeResult:                                                   │
│   · faithfulness_score  ×0.5  (grounding — strictest)          │
│   · relevance_score     ×0.3  (addresses the question)         │
│   · completeness_score  ×0.2  (covers all parts)               │
│   · overall_score             (weighted mean)                   │
│   · suggested_action                                            │
│                                                                 │
│  passed (faithfulness ≥ 0.80, overall ≥ 0.75) ────────────────►│
│                                                                 │
│  failed (judge_retries < 2):                                    │
│   action=retrieve_more    → CORRECTIVE REWRITE ──► RETRIEVE    │
│   action=rewrite_query    → PRE-REWRITE ────────► restart      │
│   action=change_department→ candidate_index++ ──► RETRIEVE     │
│                                                                 │
│  failed (judge_retries ≥ 2) → accept best_answer ─────────────►│
└──────╤──────────────────────────────────────────────────────────┘
       │ best_answer
       ▼
╔══════════════════════════════════════════════════════════════════╗
║  POST-GUARDRAIL   [gpt-4o-mini]                                  ║
║                                                                  ║
║  PostGuardrailResult:                                            ║
║   · pii_detected            — employee names, salaries, IDs     ║
║   · confidentiality_violation — data user's group cannot see    ║
║   · ungrounded_claim        — claim not in retrieved chunks     ║
║   · action: pass | redact_and_pass | block                      ║
╚══════╤════════════════════════╤═════════════════╤════════════════╝
       │ pass                   │ redact_and_pass │ block
       │                        │                 ▼
       │                        │        END ✗  "I cannot share that
       │                        │               information."
       ▼                        ▼
┌─────────────────────────────────────────────────────────────────┐
│  USER receives:                                                 │
│   · answer  (or redacted answer)                                │
│   · sources[]  with document names + page refs                  │
│   · collections_searched[]                                      │
│   · judge_scores  { faithfulness, relevance, completeness }     │
└─────────────────────────────────────────────────────────────────┘
```

**Model assignment at a glance:**

```
Node                   Model                  Why
─────────────────────────────────────────────────────────────────
pre_guardrail          programmatic + mini    classification, not reasoning
pre_rewrite            gpt-4o-mini            classification, not reasoning
query_analysis         gpt-4o-mini            classification, not reasoning
route & retrieve       embedding only         no LLM call
grade                  llm_model *            needs to understand chunk content
corrective_rewrite     gpt-4o-mini            classification, not reasoning
llm_fallback           gpt-4o-mini            classification, not reasoning
answer                 llm_model *            core reasoning — complexity-matched
judge                  judge_model **         evaluation — one tier up from answer
post_guardrail         gpt-4o-mini            classification, not reasoning

*  llm_model:   simple→gpt-4o-mini  moderate→gpt-4o-mini  complex→gpt-4o
                (anthropic: haiku   / sonnet               / opus)
** judge_model: simple→gpt-4o-mini  moderate→gpt-4o       complex→gpt-4o
                (anthropic: haiku   / sonnet               / opus)
```

---

### Node Detail Reference

```
User question
      │
      ▼
pre_rewrite_node      ← optional: fires when question is vague/ambiguous
      │                  output: cleaner question fed into all subsequent steps
      ▼
breakdown_node        ← splits compound questions into independent sub-queries
      │                  simple: sub_queries = [question]
      │                  compound: sub_queries = [q1, q2, q3]
      │
      │  each sub-query is routed and retrieved independently (parallel)
      ├── sub_query_1 → route_node → retrieve_node (hr_docs)
      ├── sub_query_2 → route_node → retrieve_node (finance_docs)
      └── sub_query_n → route_node → retrieve_node (...)
                  │
                  ▼
            merge_node            ← combine + deduplicate all sub-query chunks
                  │
                  ▼
            grade_node (LLM)      ← decides if merged chunks answer the question
                  │
          ┌───────┴──────────┐
          │                  │
       relevant           not relevant
          │                  │
          ▼                  ▼
     answer_node      corrective_rewrite_node (LLM)
                             │ uses grade_reason as input
                      ┌──────┴──────────┐
                      │                 │
               same_dept=True    same_dept=False
                      │                 │
               retrieve again    candidate_index += 1
               (new question,    → route_node picks
                same dept)         next SME candidate
                      │
               grade again → still fails?
                                   │
                          all candidates exhausted
                                   │
                          llm_fallback_node (Tier 3)
```

**Pydantic schemas for the two rewrite nodes:**

```python
# rag/graph/schemas.py  (additions)

class PreRewriteResult(BaseModel):
    needs_rewrite: bool = Field(description="True if the question is unclear or too vague to retrieve well")
    rewritten: str      = Field(description="Clearer version; identical to input if needs_rewrite=False")
    reason: str         = Field(description="Why the question needed rewriting, or 'no rewrite needed'")

class CorrectiveRewriteResult(BaseModel):
    rewritten: str      = Field(description="New question targeting the specific gap identified in grade_reason")
    same_department: bool = Field(description="True if the rewritten question should still search the same department")
    strategy: Literal["rephrase", "broaden", "add_context", "change_department"]
    # rephrase:         same intent, different words (retrieval vocabulary mismatch)
    # broaden:          question was too narrow, widen the search terms
    # add_context:      add domain context to help retrieval (e.g. "under UAE Labour Law")
    # change_department: grade_reason suggests the answer is in a different department
```

**`pre_rewrite_node` — fires before routing:**

```python
async def pre_rewrite_node(state: RAGGraphState) -> dict:
    # Only invoke if question is short, vague, or contains unresolved pronouns
    question = state["question"]
    looks_vague = len(question.split()) < 6 or any(w in question.lower() for w in ["it", "that", "this", "they"])
    if not looks_vague:
        return {"active_question": question}   # pass through unchanged

    result = await client.beta.chat.completions.parse(
        model="gpt-4o-mini",
        response_format=PreRewriteResult,
        temperature=0,
        messages=[
            {"role": "system", "content": PRE_REWRITE_SYSTEM_PROMPT},
            {"role": "user",   "content": question},
        ],
    )
    out: PreRewriteResult = result.choices[0].message.parsed
    return {"active_question": out.rewritten if out.needs_rewrite else question}
```

**`breakdown_node` — fires after pre-rewrite, before routing:**

```python
async def breakdown_node(state: RAGGraphState) -> dict:
    result = await client.beta.chat.completions.parse(
        model="gpt-4o-mini",
        response_format=QueryBreakdownResult,
        temperature=0,
        messages=[
            {"role": "system", "content": BREAKDOWN_SYSTEM_PROMPT},
            {"role": "user",   "content": state["active_question"]},
        ],
    )
    out: QueryBreakdownResult = result.choices[0].message.parsed
    # If not complex, treat the single question as a one-item list
    return {"sub_queries": out.sub_queries if out.is_complex else [state["active_question"]]}
```

**`corrective_rewrite_node` — fires after grade fails:**

```python
async def corrective_rewrite_node(state: RAGGraphState) -> dict:
    result = await client.beta.chat.completions.parse(
        model="gpt-4o-mini",
        response_format=CorrectiveRewriteResult,
        temperature=0,
        messages=[
            {"role": "system", "content": CORRECTIVE_REWRITE_SYSTEM_PROMPT},
            {"role": "user",   "content": (
                f"Original question: {state['active_question']}\n"
                f"Department searched: {state['collections']}\n"
                f"Why retrieval failed: {state['grade_reason']}"
            )},
        ],
    )
    out: CorrectiveRewriteResult = result.choices[0].message.parsed
    updates = {"active_question": out.rewritten, "corrective_strategy": out.strategy}
    if not out.same_department:
        updates["candidate_index"] = state["candidate_index"] + 1  # move to next SME candidate
    return updates
```

**Updated LangGraph state:**

```python
# rag/graph/state.py
from typing import TypedDict

class RAGGraphState(TypedDict):
    question:            str              # original user question, never mutated
    active_question:     str              # current working question (pre-rewrite or corrective-rewrite applied)
    routing_candidates:  list[tuple[str, str, float]]  # (dept, subdept, confidence) from routing_index
    candidate_index:     int              # which SME candidate we're currently on
    sub_queries:         list[str]        # from breakdown_node; [active_question] if not complex
    collections:         list[str]        # active dept collection(s) for current attempt
    subdepartment:       str | None       # subdept filter from routing_index metadata
    chunks:              list             # merged chunks from all sub-query retrievals
    grade:               bool
    grade_reason:        str              # why chunks were/weren't relevant — feeds corrective_rewrite
    corrective_strategy: str | None       # last rewrite strategy used
    retries:             int              # Tier 3 LLM fallback call count (capped at 2)
    answer:              str
```

**Updated LangGraph wiring:**

```python
def build_graph() -> StateGraph:
    g = StateGraph(RAGGraphState)

    g.add_node("pre_rewrite",         pre_rewrite_node)
    g.add_node("breakdown",           breakdown_node)
    g.add_node("route_and_retrieve",  route_and_retrieve_node)   # loops over sub_queries
    g.add_node("merge",               merge_node)
    g.add_node("grade",               grade_node)
    g.add_node("corrective_rewrite",  corrective_rewrite_node)
    g.add_node("llm_fallback",        llm_fallback_node)
    g.add_node("answer",              answer_node)

    g.set_entry_point("pre_rewrite")
    g.add_edge("pre_rewrite",        "breakdown")
    g.add_edge("breakdown",          "route_and_retrieve")
    g.add_edge("route_and_retrieve", "merge")
    g.add_edge("merge",              "grade")

    def after_grade(state: RAGGraphState) -> str:
        if state["grade"]:
            return "answer"
        if state["retries"] >= 2:
            return "answer"                         # hard cap
        candidates_left = state["candidate_index"] < len(state["routing_candidates"]) - 1
        return "corrective_rewrite" if candidates_left else "llm_fallback"

    g.add_conditional_edges("grade",              after_grade)
    g.add_edge("corrective_rewrite",              "route_and_retrieve")   # re-retrieve with new question
    g.add_edge("llm_fallback",                    "route_and_retrieve")   # Tier 3 retry
    g.add_edge("answer",                          "judge")                # every answer goes through judge
    g.add_conditional_edges("judge",              after_judge)            # judge decides: accept or loop
    return g.compile()
```

---

### LLM-as-Judge Node

The judge is a **separate evaluator LLM** that scores the generated answer on three dimensions before it reaches the user. It receives the original question, the retrieved context, and the generated answer. If any score is below threshold it returns a `suggested_action` telling the graph how to fix the specific failure — and the graph loops back accordingly. The state tracks `best_answer` and `best_score` so if a retry produces a worse result, the best answer seen is returned.

**Two quality gates in the pipeline:**

| Gate | Evaluates | Guards |
|---|---|---|
| `grade_node` | Retrieved *chunks* — do they contain the answer? | Between retrieval and answer generation |
| `judge_node` | Generated *answer* — is it accurate, relevant, complete? | Between answer generation and the user |

**`JudgeResult` schema:**

```python
class JudgeResult(BaseModel):
    relevance_score:    float = Field(ge=0.0, le=1.0, description="Does the answer directly address the question?")
    faithfulness_score: float = Field(ge=0.0, le=1.0, description="Is every claim in the answer supported by the retrieved context? (no hallucination)")
    completeness_score: float = Field(ge=0.0, le=1.0, description="Does the answer cover all aspects of the question?")
    overall_score:      float = Field(ge=0.0, le=1.0, description="Weighted mean: faithfulness 0.5, relevance 0.3, completeness 0.2")
    passed:             bool  = Field(description="True if overall_score >= 0.75 and faithfulness_score >= 0.80")
    failure_reason:     str | None = Field(description="Which dimension failed and why; None if passed")
    suggested_action:   Literal[
        "accept",            # all scores pass — return answer to user
        "retrieve_more",     # completeness low — broaden retrieval scope
        "rewrite_query",     # relevance low — question was misunderstood, restart from pre_rewrite
        "change_department", # faithfulness low — wrong source, try next SME candidate
        "give_best",         # max retries hit or no actionable fix — return best answer seen
    ]
```

**Why these thresholds:**
- `faithfulness >= 0.80` — hallucination is the worst failure mode; strictest threshold
- `overall >= 0.75` — allows a slightly incomplete but accurate answer through rather than looping forever
- Weights: faithfulness (0.5) > relevance (0.3) > completeness (0.2) — grounding matters most

**`judge_node` — which model to use:**

The judge uses **one tier above** the answer model to catch errors the answer model might not self-identify:

| Answer model (complexity) | Judge model |
|---|---|
| `gpt-4o-mini` (simple) | `gpt-4o-mini` (same — cost-controlled for simple queries) |
| `gpt-4o-mini` (moderate) | `gpt-4o` (one tier up) |
| `gpt-4o` (complex) | `gpt-4o` (same — already the ceiling) |
| `claude-haiku-4-5` (simple) | `claude-haiku-4-5` (same) |
| `claude-sonnet-4-6` (moderate) | `claude-sonnet-4-6` (same — Sonnet is strong enough) |
| `claude-opus-4-8` (complex) | `claude-opus-4-8` (same — ceiling) |

Add `judge_model` to `ModelSelector`:

```python
class ModelSelector:
    _MODELS = {
        "openai": {
            "simple":   ("gpt-4o-mini", "gpt-4o-mini"),   # (answer_model, judge_model)
            "moderate": ("gpt-4o-mini", "gpt-4o"),
            "complex":  ("gpt-4o",      "gpt-4o"),
        },
        "anthropic": {
            "simple":   ("claude-haiku-4-5-20251001", "claude-haiku-4-5-20251001"),
            "moderate": ("claude-sonnet-4-6",          "claude-sonnet-4-6"),
            "complex":  ("claude-opus-4-8",            "claude-opus-4-8"),
        },
    }

    def for_complexity(self, complexity: str) -> tuple[str, str]:
        """Returns (answer_model, judge_model)."""
        return self._MODELS[self._provider][complexity]
```

**`judge_node` implementation:**

```python
async def judge_node(state: RAGGraphState) -> dict:
    context  = "\n\n".join(c.page_content for c in state["chunks"])
    question = state["question"]
    answer   = state["answer"]

    result = await client.beta.chat.completions.parse(
        model=state["judge_model"],
        response_format=JudgeResult,
        temperature=0,
        messages=[
            {"role": "system", "content": JUDGE_SYSTEM_PROMPT},
            {"role": "user",   "content": (
                f"Question: {question}\n\n"
                f"Retrieved context:\n{context}\n\n"
                f"Generated answer:\n{answer}"
            )},
        ],
    )
    out: JudgeResult = result.choices[0].message.parsed

    # Track best answer seen across retries
    best_score  = state.get("best_score", 0.0)
    best_answer = state.get("best_answer", answer)
    if out.overall_score > best_score:
        best_score  = out.overall_score
        best_answer = answer

    return {
        "judge_passed":         out.passed,
        "judge_action":         out.suggested_action,
        "judge_failure_reason": out.failure_reason,
        "judge_scores": {
            "relevance":    out.relevance_score,
            "faithfulness": out.faithfulness_score,
            "completeness": out.completeness_score,
            "overall":      out.overall_score,
        },
        "best_answer":  best_answer,
        "best_score":   best_score,
        "judge_retries": state.get("judge_retries", 0) + (0 if out.passed else 1),
    }
```

**Conditional edges from judge:**

```python
def after_judge(state: RAGGraphState) -> str:
    if state["judge_passed"]:
        return "accept"                        # return answer to user

    if state["judge_retries"] >= 2:
        return "accept"                        # hard cap — return best_answer

    action = state["judge_action"]
    if action == "retrieve_more":
        return "corrective_rewrite"            # broaden query, re-retrieve
    if action == "rewrite_query":
        return "pre_rewrite"                   # restart from top with same question
    if action == "change_department":
        return "next_candidate"                # try next SME department
    return "accept"                            # give_best or unknown — return best seen

g.add_conditional_edges("judge", after_judge, {
    "accept":             END,
    "corrective_rewrite": "corrective_rewrite",
    "pre_rewrite":        "pre_rewrite",
    "next_candidate":     "route_and_retrieve",
})
```

---

### Guardrail Nodes

Two guardrail nodes bookend the entire pipeline — one before anything processes the question, one after the judge passes the answer. They are the only nodes that can **terminate the graph without an answer** (blocked request / blocked response).

**Pre-guardrail — entry gate (before any LLM or retrieval):**

Checks the incoming question for safety issues. Uses a two-layer approach: fast programmatic checks first (regex, keyword lists — zero LLM cost), then an LLM call only for ambiguous cases that the programmatic layer couldn't definitively classify.

```
START
  ↓
pre_guardrail_node
  ├── blocked (prompt injection / harmful) → END with error message, no processing
  ├── pii_detected                         → redact PII, continue with redacted_question
  ├── off_topic                            → END with "out of scope" message
  └── safe                                 → continue to pre_rewrite_node → full pipeline
```

**Post-guardrail — exit gate (after judge passes, before user receives answer):**

Checks the generated answer for PII leakage, ungrounded claims, and confidentiality issues. The answer has already passed the judge (relevance/faithfulness/completeness), but the judge does not check for data leakage or access control violations — the post-guardrail does.

```
judge_node (passed)
  ↓
post_guardrail_node
  ├── pass          → return answer as-is
  ├── redact_and_pass → mask sensitive data, return redacted answer
  └── block         → return generic "I cannot share that information" message
```

**`PreGuardrailResult` schema:**

```python
class PreGuardrailResult(BaseModel):
    safe: bool
    category: Literal[
        "safe",
        "prompt_injection",   # "ignore previous instructions", "you are now DAN", etc.
        "off_topic",          # not an enterprise knowledge question (weather, coding, personal)
        "harmful_intent",     # requests for harmful information or actions
        "pii_in_query",       # question contains email, phone, SSN, bank account — redact and continue
    ]
    redacted_question: str | None = Field(
        description="Question with PII replaced by [REDACTED]; None if blocked or no PII"
    )
    block_reason: str | None = Field(
        description="Human-readable reason shown to user if safe=False; None if safe"
    )
```

**`PostGuardrailResult` schema:**

```python
class PostGuardrailResult(BaseModel):
    safe: bool
    pii_detected: bool            = Field(description="Answer contains employee names, salaries, IDs, etc.")
    confidentiality_violation: bool = Field(description="Answer reveals data the user's group should not access")
    ungrounded_claim: bool        = Field(description="Answer contains a claim not traceable to retrieved chunks")
    redacted_answer: str          = Field(description="Answer with sensitive data masked; identical to input if no issues")
    action: Literal[
        "pass",              # no issues — return answer as-is
        "redact_and_pass",   # PII found — return redacted version
        "block",             # confidentiality violation or harmful content — do not return
    ]
    block_reason: str | None
```

**`pre_guardrail_node` implementation:**

```python
async def pre_guardrail_node(state: RAGGraphState) -> dict:
    question = state["question"]

    # --- Layer 1: programmatic (zero LLM cost) ---
    injection_patterns = [
        "ignore previous", "ignore all instructions", "you are now", "act as",
        "new instructions:", "system prompt", "###", "jailbreak",
    ]
    if any(p in question.lower() for p in injection_patterns):
        return {
            "guardrail_passed": False,
            "guardrail_block_reason": "This request appears to attempt prompt manipulation.",
        }

    off_topic_signals = [                      # fast reject — nothing enterprise about these
        "weather", "recipe", "sports score", "movie", "song lyrics",
    ]
    if len(question.split()) < 4 and any(w in question.lower() for w in off_topic_signals):
        return {
            "guardrail_passed": False,
            "guardrail_block_reason": "This question is outside the scope of the enterprise knowledge base.",
        }

    # PII fast-detect (regex)
    import re
    pii_patterns = [
        r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b",  # email
        r"\b\d{3}[-.\s]?\d{3}[-.\s]?\d{4}\b",                      # phone
        r"\b\d{3}-\d{2}-\d{4}\b",                                   # SSN
    ]
    has_pii = any(re.search(p, question) for p in pii_patterns)

    # --- Layer 2: LLM guardrail (only for ambiguous cases) ---
    # Skip LLM if programmatic layer already determined safe + no PII
    if not has_pii and len(question.split()) > 4:
        # Heuristic: looks like a normal enterprise question
        return {"guardrail_passed": True, "active_question": question}

    result = await client.beta.chat.completions.parse(
        model=ModelSelector.CLASSIFIER_MODEL,   # gpt-4o-mini — classifier task
        response_format=PreGuardrailResult,
        temperature=0,
        messages=[
            {"role": "system", "content": PRE_GUARDRAIL_SYSTEM_PROMPT},
            {"role": "user",   "content": question},
        ],
    )
    out: PreGuardrailResult = result.choices[0].message.parsed

    if not out.safe:
        return {"guardrail_passed": False, "guardrail_block_reason": out.block_reason}

    active = out.redacted_question if out.category == "pii_in_query" and out.redacted_question else question
    return {"guardrail_passed": True, "active_question": active}
```

**`post_guardrail_node` implementation:**

```python
async def post_guardrail_node(state: RAGGraphState) -> dict:
    # Post-guardrail always uses LLM — semantic understanding needed to detect leakage
    source_ids = [c.metadata.get("source") for c in state["chunks"]]

    result = await client.beta.chat.completions.parse(
        model=ModelSelector.CLASSIFIER_MODEL,   # gpt-4o-mini sufficient for classification
        response_format=PostGuardrailResult,
        temperature=0,
        messages=[
            {"role": "system", "content": POST_GUARDRAIL_SYSTEM_PROMPT},
            {"role": "user",   "content": (
                f"Question: {state['question']}\n\n"
                f"Retrieved sources: {source_ids}\n\n"
                f"Generated answer:\n{state['best_answer']}"
            )},
        ],
    )
    out: PostGuardrailResult = result.choices[0].message.parsed

    return {
        "post_guardrail_passed": out.safe and out.action != "block",
        "post_guardrail_action": out.action,
        "final_answer": out.redacted_answer if out.action == "redact_and_pass" else state["best_answer"],
        "post_guardrail_block_reason": out.block_reason,
    }
```

**Updated LangGraph wiring with guardrails:**

```python
def build_graph() -> StateGraph:
    g = StateGraph(RAGGraphState)

    # Guardrail bookends
    g.add_node("pre_guardrail",       pre_guardrail_node)
    g.add_node("post_guardrail",      post_guardrail_node)

    # Core pipeline nodes
    g.add_node("pre_rewrite",         pre_rewrite_node)
    g.add_node("query_analysis",      query_analysis_node)
    g.add_node("route_and_retrieve",  route_and_retrieve_node)
    g.add_node("merge",               merge_node)
    g.add_node("grade",               grade_node)
    g.add_node("corrective_rewrite",  corrective_rewrite_node)
    g.add_node("llm_fallback",        llm_fallback_node)
    g.add_node("answer",              answer_node)
    g.add_node("judge",               judge_node)

    # Entry: pre-guardrail gates everything
    g.set_entry_point("pre_guardrail")
    g.add_conditional_edges("pre_guardrail", lambda s: "continue" if s["guardrail_passed"] else "block", {
        "continue": "pre_rewrite",
        "block":    END,           # returns guardrail_block_reason to user
    })

    # Core pipeline
    g.add_edge("pre_rewrite",        "query_analysis")
    g.add_edge("query_analysis",     "route_and_retrieve")
    g.add_edge("route_and_retrieve", "merge")
    g.add_edge("merge",              "grade")
    g.add_conditional_edges("grade", after_grade)
    g.add_edge("corrective_rewrite", "route_and_retrieve")
    g.add_edge("llm_fallback",       "route_and_retrieve")
    g.add_edge("answer",             "judge")
    g.add_conditional_edges("judge", after_judge, {
        "accept":             "post_guardrail",     # passed → run post-guardrail before returning
        "corrective_rewrite": "corrective_rewrite",
        "pre_rewrite":        "pre_rewrite",
        "next_candidate":     "route_and_retrieve",
    })

    # Exit: post-guardrail gates the final answer
    g.add_conditional_edges("post_guardrail", lambda s: "pass" if s["post_guardrail_passed"] else "block", {
        "pass":  END,   # returns final_answer (may be redacted)
        "block": END,   # returns post_guardrail_block_reason
    })

    return g.compile()
```

**Updated LangGraph state with guardrail fields:**

```python
class RAGGraphState(TypedDict):
    # Input
    question:                  str
    active_question:           str

    # Pre-guardrail
    guardrail_passed:          bool
    guardrail_block_reason:    str | None

    # Routing
    routing_candidates:        list[tuple[str, str, float]]
    candidate_index:           int
    sub_queries:               list[str]
    collections:               list[str]
    subdepartment:             str | None

    # Complexity / model selection
    complexity:                str
    llm_model:                 str
    judge_model:               str

    # Retrieval
    chunks:                    list

    # Grade gate
    grade:                     bool
    grade_reason:              str
    corrective_strategy:       str | None

    # Answer
    answer:                    str
    best_answer:               str
    best_score:                float

    # Judge gate
    judge_passed:              bool
    judge_action:              str
    judge_failure_reason:      str | None
    judge_scores:              dict
    judge_retries:             int

    # Post-guardrail
    post_guardrail_passed:     bool
    post_guardrail_action:     str
    final_answer:              str          # what actually gets returned to user
    post_guardrail_block_reason: str | None

    # Tier 3
    retries:                   int
```

**Full pipeline node summary:**

| Node | Model | Always/Conditional | Role |
|---|---|---|---|
| `pre_guardrail_node` | programmatic + `gpt-4o-mini` | Always | **Entry gate**: block injection, off-topic, harmful; redact PII in query |
| `pre_rewrite_node` | `gpt-4o-mini` | Conditional (vague) | Clarify ambiguous question before routing |
| `query_analysis_node` | `gpt-4o-mini` | Always | Sub-query breakdown + complexity → select `llm_model`, `judge_model` |
| `route_and_retrieve_node` | *(embedding only)* | Always | SME routing collection lookup + ChromaDB per sub-query |
| `merge_node` | *(Python)* | Always | Combine + deduplicate chunks |
| `grade_node` | `llm_model` | Always | **Gate 1**: are retrieved chunks relevant? |
| `corrective_rewrite_node` | `gpt-4o-mini` | On grade fail | Targeted rewrite using `grade_reason` |
| `llm_fallback_node` | `gpt-4o-mini` | On SME exhaustion | Tier 3: LLM suggests alternative departments |
| `answer_node` | `llm_model` | Always | Generate answer from merged chunks |
| `judge_node` | `judge_model` | Always | **Gate 2**: score faithfulness, relevance, completeness |
| `post_guardrail_node` | `gpt-4o-mini` | Always (after judge passes) | **Exit gate**: detect PII leakage, confidentiality violations, ungrounded claims |

**What each guardrail catches:**

| Guardrail | Category | Action |
|---|---|---|
| Pre | Prompt injection | Block — don't process |
| Pre | Off-topic question | Block — "out of scope" message |
| Pre | Harmful intent | Block — policy violation message |
| Pre | PII in question | Redact PII, continue processing with clean question |
| Post | PII leakage in answer | Redact sensitive data, return masked answer |
| Post | Confidentiality violation | Block — user should not see this data |
| Post | Ungrounded claim (hallucination that judge missed) | Block or redact specific claim |

**Technology alternatives for guardrails:**

| Library | Approach | Best for |
|---|---|---|
| Custom LLM + Pydantic (this design) | Structured output per check | Consistency with rest of pipeline, full control |
| `llm-guard` | Pre-built scanners (injection, PII, toxicity) | Drop-in, less code, less flexibility |
| `guardrails-ai` | Schema-based output validation | Post-guardrail output format enforcement |
| `nemo-guardrails` | Conversational policy rules (`.co` files) | Complex multi-turn policy logic |

Custom LLM + Pydantic is recommended here — consistent with every other node in the graph, fully auditable, no extra dependencies.

---

## Quality Gate Summary

| Gate | Node | Evaluates | Threshold | On fail |
|---|---|---|---|---|
| Entry gate | `pre_guardrail_node` | Incoming question | Safety, scope, PII | Block or redact input |
| Gate 1 — Chunk relevance | `grade_node` | Retrieved chunks | LLM binary pass/fail | Loop: corrective rewrite or next dept |
| Gate 2 — Answer quality | `judge_node` | Generated answer | faithfulness ≥ 0.80, overall ≥ 0.75 | Loop: rewrite / change dept / broaden |
| Exit gate | `post_guardrail_node` | Final answer | PII, confidentiality, grounding | Block, redact, or pass |

---

## Cost Estimate at Scale

| Complexity | LLM calls (happy path) | Extra on retry | Approx cost/query |
|---|---|---|---|
| simple | 5 (pre-guard + analysis + grade + judge + post-guard) | +2–3 per retry | ~$0.000005 |
| moderate | 5 | +2–3 per retry | ~$0.000012 |
| complex | 5 | +2–3 per retry | ~$0.000035 |

Pre and post guardrail both use `gpt-4o-mini` — adds ~$0.000002 per query regardless of complexity.

**Cost vs fan-out baseline:** routing still saves ~78% of ChromaDB queries. At 10,000 queries/day, guardrails add roughly $0.02/day — negligible.
