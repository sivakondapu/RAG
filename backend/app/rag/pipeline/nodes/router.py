"""Department routing nodes — Tier 1 (SME embeddings) and Tier 3 (LLM fallback).

Routing determines which ChromaDB collection(s) to search.
Each department has its own collection:
  hr → hr_docs
  finance → finance_docs
  legal → legal_docs
  it → it_docs
  operations → operations_docs
  sales → sales_docs
  procurement → procurement_docs
  compliance → compliance_docs
  general → enterprise_rag_docs   (catch-all)

3-Tier cascade:
  Tier 1 (sme_router_node): Query the 'routing_index' ChromaDB collection.
          SMEs contribute example queries tagged with department/subdepartment.
          Embedding similarity finds the closest example → tells us the dept.
          If top confidence >= 0.70, proceed directly to retrieval.

  Tier 2 (handled by graph edges): If Tier 1 confidence < 0.70, iterate
          through multiple candidate departments (LangGraph loop).

  Tier 3 (llm_router_node): If no department scores above threshold after
          trying all SME candidates, ask the LLM to decide.
"""

from __future__ import annotations

import logging

from app.core.audit import QueryAudit
from app.rag.pipeline.llm_caller import LLMCallError, parse_llm
from app.rag.pipeline.model_selector import ModelSelector
from app.rag.pipeline.schemas import RouteResult
from app.rag.pipeline.state import RAGGraphState

logger = logging.getLogger(__name__)

# Maps department code → ChromaDB collection name.
# Keep this in sync with the MinIO bucket → department mapping in minio_connector.py.
DEPARTMENT_TO_COLLECTION: dict[str, str] = {
    "hr": "hr_docs",
    "finance": "finance_docs",
    "legal": "legal_docs",
    "it": "it_docs",
    "operations": "operations_docs",
    "sales": "sales_docs",
    "procurement": "procurement_docs",
    "compliance": "compliance_docs",
    "general": "enterprise_rag_docs",
}

# Minimum SME routing confidence to accept a match without LLM fallback.
SME_CONFIDENCE_THRESHOLD = 0.70

# Maximum number of candidate departments to try before giving up and
# letting the LLM decide.
MAX_CANDIDATES = 4


def _dept_to_collection(dept: str) -> str:
    """Convert a department code to its ChromaDB collection name.

    Falls back to the general collection if the department is unknown,
    rather than crashing — this keeps the pipeline running even if someone
    adds a new department without updating this map.
    """
    return DEPARTMENT_TO_COLLECTION.get(dept.lower(), "enterprise_rag_docs")


def sme_router_node(
    state: RAGGraphState,
    *,
    audit: QueryAudit,
    routing_store=None,  # ChromaVectorStore for the 'routing_index' collection
) -> dict:
    """Tier 1 routing: find the most likely department via SME-seeded embeddings.

    The 'routing_index' ChromaDB collection contains example queries that
    subject-matter experts have tagged with department and subdepartment labels.
    We embed the user's question and find the closest examples — the matched
    department is our routing decision.

    If the routing_index collection is empty or unavailable, skip to Tier 3
    (LLM fallback).

    Reads:
      state['active_question'] — the (rewritten) question to route

    Sets:
      state['routing_candidates'] — ordered list of (dept, subdept, score)
      state['candidate_index']    — starts at 0 (first candidate)
      state['collections']        — ChromaDB collection names for the candidates
    """
    active_question = state.get("active_question", state.get("question", ""))

    with audit.stage("sme_routing", question=active_question) as stage:
        if routing_store is None:
            # No SME collection configured — skip to LLM fallback
            logger.info("[router] No SME routing store configured, using general collection")
            stage.set(candidates=[], top_dept="general", method="no_sme_store")
            return {
                "routing_candidates": [("general", None, 0.0)],
                "candidate_index": 0,
                "collections": ["enterprise_rag_docs"],
            }

        try:
            # Search routing_index collection — no access filter (routing is not access-controlled)
            results = routing_store.similarity_search(
                query=active_question,
                k=MAX_CANDIDATES,
            )
        except Exception as exc:
            logger.warning("[router] SME routing search failed: %s", exc)
            stage.set(candidates=[], top_dept="general", method="search_error")
            return {
                "routing_candidates": [("general", None, 0.0)],
                "candidate_index": 0,
                "collections": ["enterprise_rag_docs"],
            }

        if not results:
            # Empty routing_index — fall through to LLM router
            stage.set(candidates=[], top_dept="general", method="empty_index")
            return {
                "routing_candidates": [("general", None, 0.0)],
                "candidate_index": 0,
                "collections": ["enterprise_rag_docs"],
            }

        # Each routing_index document has metadata: {department, subdepartment}
        candidates: list[tuple[str, str | None, float]] = []
        seen_depts: set[str] = set()
        for doc, score in results:
            dept = doc.metadata.get("department", "general")
            subdept = doc.metadata.get("subdepartment")
            if dept not in seen_depts:
                candidates.append((dept, subdept, float(score)))
                seen_depts.add(dept)

        top_dept, top_subdept, top_score = candidates[0] if candidates else ("general", None, 0.0)
        collections = [_dept_to_collection(dept) for dept, _, _ in candidates]

        stage.set(
            method="sme_embedding",
            candidates=[
                {"department": d, "subdepartment": sub, "confidence": round(s, 4)}
                for d, sub, s in candidates
            ],
            top_dept=top_dept,
            top_confidence=round(top_score, 4),
        )

        logger.info(
            "[router] SME routing: top_dept=%s confidence=%.3f candidates=%s",
            top_dept, top_score, [(d, round(s, 3)) for d, _, s in candidates],
        )

        return {
            "routing_candidates": candidates,
            "candidate_index": 0,
            "collections": collections,
            "subdepartment": top_subdept,
        }


def llm_router_node(
    state: RAGGraphState,
    *,
    model_selector: ModelSelector,
    audit: QueryAudit,
) -> dict:
    """Tier 3 routing: ask the LLM which department(s) the query belongs to.

    This node runs when:
      a) The SME routing index is empty / unavailable, OR
      b) All SME candidates were tried and none yielded relevant chunks.

    The LLM sees the question and available department names, then returns
    an ordered list of departments to try with a confidence score.

    Sets:
      state['routing_candidates'] — LLM-suggested (dept, None, confidence) list
      state['collections']        — collection names for those departments
    """
    active_question = state.get("active_question", state.get("question", ""))

    with audit.stage("llm_routing", question=active_question) as stage:
        if model_selector.api_key is None:
            logger.warning("[router] No LLM API key, defaulting to general collection")
            stage.set(method="no_api_key", departments=["general"], confidence=0.0)
            return {
                "routing_candidates": [("general", None, 0.0)],
                "candidate_index": 0,
                "collections": ["enterprise_rag_docs"],
            }

        dept_list = ", ".join(DEPARTMENT_TO_COLLECTION.keys())
        messages = [
            {
                "role": "system",
                "content": (
                    "You are a document routing specialist for an enterprise knowledge base. "
                    f"Available departments: {dept_list}. "
                    "Your job is to identify which department's documents are most likely "
                    "to contain the answer to the user's question."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Which department(s) should I search for:\n\n{active_question}\n\n"
                    "Return the most relevant departments in priority order. "
                    "Include a confidence score (0.0–1.0) and a brief reasoning. "
                    "Respond using the schema."
                ),
            },
        ]

        try:
            result: RouteResult = parse_llm(
                model=model_selector.classifier_model(),
                messages=messages,
                schema=RouteResult,
                api_key=model_selector.api_key,
                provider=model_selector.provider,
            )
        except LLMCallError as exc:
            logger.warning("[router] LLM routing failed, defaulting to general: %s", exc)
            stage.set(method="llm_error", departments=["general"], confidence=0.0)
            return {
                "routing_candidates": [("general", None, 0.0)],
                "candidate_index": 0,
                "collections": ["enterprise_rag_docs"],
            }

        # Build candidates from LLM result — distribute confidence evenly across depts
        score_step = result.confidence / max(len(result.departments), 1)
        candidates = [
            (dept, None, max(0.0, result.confidence - i * score_step * 0.3))
            for i, dept in enumerate(result.departments)
        ]
        collections = [_dept_to_collection(dept) for dept, _, _ in candidates]

        stage.set(
            method="llm",
            departments=result.departments,
            confidence=result.confidence,
            reasoning=result.reasoning,
        )

        logger.info(
            "[router] LLM routing: departments=%s confidence=%.2f reasoning=%s",
            result.departments, result.confidence, result.reasoning,
        )

        return {
            "routing_candidates": candidates,
            "candidate_index": 0,
            "collections": collections,
        }


def advance_candidate_node(state: RAGGraphState, *, audit: QueryAudit) -> dict:
    """Move to the next routing candidate when the current department yields no results.

    This node is called when grade_node returns grade=False and the corrective
    strategy is 'change_department'.  It increments candidate_index so the
    retrieve_node tries the next department in routing_candidates.

    If all candidates are exhausted, it triggers the LLM fallback router by
    returning routing_candidates=[] which the graph edge detects.
    """
    current_index = state.get("candidate_index", 0)
    candidates = state.get("routing_candidates", [])
    next_index = current_index + 1

    with audit.stage("advance_candidate") as stage:
        if next_index >= len(candidates):
            # All SME candidates exhausted — signal for LLM router
            stage.set(exhausted=True, tried_all=len(candidates))
            logger.info("[router] All %s routing candidates exhausted, triggering LLM fallback", len(candidates))
            return {
                "candidate_index": next_index,
                "routing_candidates": [],  # empty → graph edge triggers llm_router_node
            }

        next_dept, next_subdept, next_score = candidates[next_index]
        stage.set(
            exhausted=False,
            next_dept=next_dept,
            next_index=next_index,
            next_confidence=next_score,
        )
        logger.info("[router] Advancing to candidate %s: dept=%s", next_index, next_dept)
        return {"candidate_index": next_index}
