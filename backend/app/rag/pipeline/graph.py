"""LangGraph state machine — wires all pipeline nodes into an executable graph.

Node execution order (happy path):
  pre_guardrail → query_analysis → sme_router → retrieve → grade
    → answer → judge → post_guardrail → END

Conditional edges handle:
  - pre_guardrail fails → END (return block reason immediately)
  - grade fails, change_department → advance_candidate → sme_router (or llm_router if exhausted)
  - grade fails, retrieve_more → retrieve (try again with same collection, higher k)
  - judge fails, retrieve_more → retrieve
  - judge fails, rewrite_query → query_analysis → retrieve
  - judge fails, change_department → advance_candidate
  - judge fails, give_best → post_guardrail → END

Full pipeline diagram:

  [START]
     │
     ▼
  ┌──────────────────┐  blocked   ┌────────────────────┐
  │  pre_guardrail   │ ─────────► │        END         │
  └────────┬─────────┘            └────────────────────┘
           │ passed
           ▼
  ┌──────────────────┐
  │  query_analysis  │  ← rewrites + classifies complexity
  └────────┬─────────┘
           │
           ▼
  ┌──────────────────┐
  │   sme_router     │  ← Tier 1: SME collection embedding match
  └────────┬─────────┘
           │
           ▼
  ┌──────────────────┐
  │    retrieve      │  ◄──────────────────────────────────────────┐
  └────────┬─────────┘                                             │
           │                                                       │
           ▼                                                       │
  ╔══════════════════╗  not relevant                              │
  ║     grade        ║ ──────────► [advance_candidate]            │
  ╚════════╤═════════╝                   │                        │
           │                            │ candidates left ──────────┘
           │ relevant                   │
           │                            │ all exhausted
           │                            ▼
           │                     [llm_router] ──── retry retrieve ──┘
           ▼
  ┌──────────────────┐
  │     answer       │  ← generates response from graded chunks
  └────────┬─────────┘
           │
           ▼
  ╔══════════════════╗  failed      retrieve_more → retrieve ─────┐
  ║      judge       ║ ──────────► rewrite_query → query_analysis ┤
  ╚════════╤═════════╝              change_dept → advance_candidate┘
           │ passed / give_best
           ▼
  ┌──────────────────┐
  │  post_guardrail  │  ← checks answer for PII / hallucination
  └────────┬─────────┘
           │
           ▼
        [END]
"""

from __future__ import annotations

import logging
from functools import partial
from typing import Any

from langgraph.graph import END, START, StateGraph

from app.core.audit import QueryAudit
from app.rag.pipeline.model_selector import ModelSelector
from app.rag.pipeline.nodes.answer import answer_node, judge_node
from app.rag.pipeline.nodes.guardrails import post_guardrail_node, pre_guardrail_node
from app.rag.pipeline.nodes.query_analysis import query_analysis_node
from app.rag.pipeline.nodes.retrieval import grade_node, retrieve_node
from app.rag.pipeline.nodes.router import (
    advance_candidate_node,
    llm_router_node,
    sme_router_node,
)
from app.rag.pipeline.state import RAGGraphState

logger = logging.getLogger(__name__)

# Maximum total retrieval retries (grade failures) before giving up.
MAX_RETRIEVAL_RETRIES = 3


# ─── Conditional edge functions ───────────────────────────────────────────────
# Each function receives the current state and returns a string that tells
# LangGraph which node to go to next.

def _after_pre_guardrail(state: RAGGraphState) -> str:
    """Route after the pre-guardrail node.

    If the query was blocked (injection, harmful, etc.) → END immediately.
    Otherwise continue to query analysis.
    """
    if not state.get("guardrail_passed", True):
        return "blocked"
    return "continue"


def _after_grade(state: RAGGraphState) -> str:
    """Route after the grade node.

    If chunks are relevant → go to answer node.
    If not relevant:
      - Too many retries → answer anyway (we have some chunks)
      - change_department → advance to next candidate
      - retrieve_more → try retrieval again with same collection
    """
    if state.get("grade", False):
        return "answer"

    retries = state.get("retries", 0)
    if retries >= MAX_RETRIEVAL_RETRIES:
        # Retries exhausted — answer with whatever we have (may produce low-quality answer)
        logger.info("[graph] Max retrieval retries (%s) reached, proceeding to answer", MAX_RETRIEVAL_RETRIES)
        return "answer"

    strategy = state.get("corrective_strategy", "change_department")
    if strategy == "change_department":
        return "advance_candidate"
    return "retrieve_more"


def _after_advance_candidate(state: RAGGraphState) -> str:
    """Route after advancing to the next routing candidate.

    If routing_candidates is empty (all exhausted) → llm_router fallback.
    Otherwise → retrieve again with the new candidate.
    """
    candidates = state.get("routing_candidates", [])
    if not candidates:
        return "llm_router"
    return "retrieve"


def _after_judge(state: RAGGraphState) -> str:
    """Route after the judge node.

    accept / give_best → post_guardrail → END
    retrieve_more → retrieve (same collection, more chunks)
    rewrite_query → query_analysis → retrieve
    change_department → advance_candidate → retrieve
    """
    action = state.get("judge_action", "accept")
    if action in ("accept", "give_best"):
        return "post_guardrail"
    if action == "retrieve_more":
        return "retrieve"
    if action == "rewrite_query":
        return "query_analysis"
    if action == "change_department":
        return "advance_candidate"
    # Unknown action — go to post_guardrail to return whatever we have
    return "post_guardrail"


# ─── Graph builder ────────────────────────────────────────────────────────────

def build_rag_graph(
    *,
    model_selector: ModelSelector,
    vector_stores: dict,   # {collection_name: ChromaVectorStore}
    routing_store=None,    # ChromaVectorStore for routing_index (optional)
    audit: QueryAudit,
) -> Any:
    """Compile and return the LangGraph RAG pipeline.

    The graph is built fresh for each query (because `audit` is per-query).
    The compiled graph is a callable: `graph.invoke(initial_state) → final_state`.

    Args:
        model_selector: Determines which LLM model to use at each node.
        vector_stores: Dict mapping collection name → ChromaVectorStore.
            Must contain at least 'enterprise_rag_docs' for the general collection.
        routing_store: Optional ChromaVectorStore for the SME routing_index collection.
            Pass None to skip Tier 1 routing and go straight to LLM router.
        audit: Per-query audit accumulator — nodes write their trace data here.

    Returns:
        A compiled LangGraph that accepts RAGGraphState and returns RAGGraphState.
    """
    # Use functools.partial to inject dependencies into nodes without
    # making them LangGraph-aware (nodes only receive state).
    graph = StateGraph(RAGGraphState)

    # Register all nodes with their injected dependencies
    graph.add_node(
        "pre_guardrail",
        partial(pre_guardrail_node, model_selector=model_selector, audit=audit),
    )
    graph.add_node(
        "query_analysis",
        partial(query_analysis_node, model_selector=model_selector, audit=audit),
    )
    graph.add_node(
        "sme_router",
        partial(sme_router_node, audit=audit, routing_store=routing_store),
    )
    graph.add_node(
        "llm_router",
        partial(llm_router_node, model_selector=model_selector, audit=audit),
    )
    graph.add_node(
        "advance_candidate",
        partial(advance_candidate_node, audit=audit),
    )
    graph.add_node(
        "retrieve",
        partial(retrieve_node, vector_stores=vector_stores, audit=audit),
    )
    graph.add_node(
        "grade",
        partial(grade_node, model_selector=model_selector, audit=audit),
    )
    graph.add_node(
        "answer",
        partial(answer_node, model_selector=model_selector, audit=audit),
    )
    graph.add_node(
        "judge",
        partial(judge_node, model_selector=model_selector, audit=audit),
    )
    graph.add_node(
        "post_guardrail",
        partial(post_guardrail_node, model_selector=model_selector, audit=audit),
    )

    # ── Entry point ───────────────────────────────────────────────────────────
    graph.add_edge(START, "pre_guardrail")

    # ── After pre-guardrail ───────────────────────────────────────────────────
    graph.add_conditional_edges(
        "pre_guardrail",
        _after_pre_guardrail,
        {
            "blocked": END,         # blocked query → return immediately
            "continue": "query_analysis",
        },
    )

    # ── Linear: analysis → routing ────────────────────────────────────────────
    graph.add_edge("query_analysis", "sme_router")
    graph.add_edge("sme_router", "retrieve")

    # ── After grade ───────────────────────────────────────────────────────────
    graph.add_edge("retrieve", "grade")
    graph.add_conditional_edges(
        "grade",
        _after_grade,
        {
            "answer": "answer",
            "retrieve_more": "retrieve",
            "advance_candidate": "advance_candidate",
        },
    )

    # ── After advancing routing candidate ─────────────────────────────────────
    graph.add_conditional_edges(
        "advance_candidate",
        _after_advance_candidate,
        {
            "retrieve": "retrieve",
            "llm_router": "llm_router",
        },
    )

    # ── LLM router fallback → retrieve ───────────────────────────────────────
    graph.add_edge("llm_router", "retrieve")

    # ── After judge ───────────────────────────────────────────────────────────
    graph.add_edge("answer", "judge")
    graph.add_conditional_edges(
        "judge",
        _after_judge,
        {
            "post_guardrail": "post_guardrail",
            "retrieve": "retrieve",
            "query_analysis": "query_analysis",
            "advance_candidate": "advance_candidate",
        },
    )

    # ── Post-guardrail → done ─────────────────────────────────────────────────
    graph.add_edge("post_guardrail", END)

    return graph.compile()
