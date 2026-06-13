"""RAGGraphState — the single shared data structure passed through every node.

Every LangGraph node receives the full state dict and returns a partial dict
containing only the fields it updated.  LangGraph merges the partial updates
back into the state automatically before passing it to the next node.

Think of this as the 'clipboard' that every stage reads from and writes to.
All pipeline decisions (routing choice, rewrite, judge score, etc.) live here
so any node can inspect any prior decision.
"""

from __future__ import annotations

from typing import Any
from typing_extensions import TypedDict


class RAGGraphState(TypedDict, total=False):
    # ── Input ────────────────────────────────────────────────────────────────
    question: str
    """The original user question, unchanged throughout the pipeline."""

    user_id: str
    """Clerk user ID — used for audit logging."""

    user_email: str | None
    """User email for audit log readability."""

    user_groups: list[str]
    """Group memberships from the JWT (e.g. ['hr', 'finance']).
    Used to build the ChromaDB access-control filter."""

    ip_address: str | None
    """Client IP for audit forensics."""

    collection: str
    """Starting ChromaDB collection name (usually the department default)."""

    where_filter: dict | None
    """ChromaDB metadata filter derived from user_groups — applied at retrieval."""

    chat_history: list[dict[str, str]]
    """Previous conversation turns for multi-turn context. Max 10 kept."""

    top_k: int
    """Maximum number of chunks to retrieve per search."""

    score_threshold: float | None
    """Minimum similarity score for a chunk to be included."""

    # ── Pre-guardrail ────────────────────────────────────────────────────────
    guardrail_passed: bool
    """True if the pre-guardrail check passed and the query can proceed."""

    guardrail_category: str
    """Why the pre-guardrail fired (e.g. 'prompt_injection', 'safe')."""

    guardrail_block_reason: str | None
    """Message returned to the user when the query is blocked."""

    active_question: str
    """The question used for retrieval — may be rewritten from the original
    by the query analysis node to be clearer or more specific."""

    # ── Query analysis ───────────────────────────────────────────────────────
    is_compound: bool
    """True if the query spans multiple distinct topics that need separate retrieval."""

    sub_queries: list[str]
    """One or more focused sub-questions derived from the original query.
    Simple queries have a single sub-query. Compound queries have multiple."""

    complexity: str
    """'simple' | 'moderate' | 'complex' — drives which LLM tier is chosen."""

    llm_model: str
    """OpenAI/Anthropic model ID chosen by ModelSelector for the answer node."""

    judge_model: str
    """Model ID chosen for the judge node (usually same or stronger than llm_model)."""

    # ── Routing ──────────────────────────────────────────────────────────────
    routing_candidates: list[tuple[str, str, float]]
    """Ordered list of (department, subdepartment, confidence_score) from the
    SME routing collection.  The pipeline iterates through candidates in order,
    trying each department's collection until a good answer is found."""

    candidate_index: int
    """Current position in routing_candidates — incremented when a department
    yields no relevant chunks (grade_node returns relevant=False)."""

    collections: list[str]
    """ChromaDB collection names to search, derived from routing_candidates."""

    subdepartment: str | None
    """Optional sub-collection hint from the SME routing index."""

    # ── Retrieval ────────────────────────────────────────────────────────────
    chunks: list[Any]
    """Retrieved (Document, float) tuples from ChromaDB after grading."""

    grade: bool
    """True if the graded chunks are relevant enough to generate an answer."""

    grade_reason: str
    """Explanation of the grade decision — stored in the audit trace."""

    corrective_strategy: str | None
    """When grade=False, the strategy to try: 'retrieve_more' | 'rewrite_query' |
    'change_department'.  Set by the grade node and acted on by the router."""

    retries: int
    """How many retrieval-grade-answer cycles have been attempted so far.
    Prevents infinite retry loops — capped at max_retries (default 3)."""

    # ── Answer ───────────────────────────────────────────────────────────────
    answer: str
    """The most recently generated LLM answer (may be replaced after a retry)."""

    best_answer: str
    """The best answer seen so far across all judge iterations, kept as a
    fallback if retries are exhausted before the judge is satisfied."""

    best_score: float
    """The highest overall_score seen across all judge evaluations."""

    # ── Judge ────────────────────────────────────────────────────────────────
    judge_passed: bool
    """True if the LLM-as-Judge gave the answer a score >= 0.60."""

    judge_action: str
    """What the judge recommends: 'accept' | 'retrieve_more' | 'rewrite_query' |
    'change_department' | 'give_best'."""

    judge_failure_reason: str | None
    """Why the judge rejected the answer, if judge_passed=False."""

    judge_scores: dict[str, float]
    """Dict with keys: faithfulness, relevance, completeness, overall."""

    judge_retries: int
    """How many judge-triggered retries have been attempted.  Separate from
    the retrieval retries counter."""

    # ── Post-guardrail ───────────────────────────────────────────────────────
    post_guardrail_passed: bool
    """True if the post-guardrail check passed and the answer can be returned."""

    post_guardrail_action: str
    """'pass' | 'redact_and_pass' | 'block'."""

    post_guardrail_block_reason: str | None
    """Message returned to the user when the answer is blocked."""

    # ── Final output ─────────────────────────────────────────────────────────
    final_answer: str
    """The answer that will be returned to the user.  May differ from 'answer'
    if the post-guardrail redacted PII from the original answer."""

    error: str | None
    """Set when an unexpected exception occurs in any node.  The graph exits
    early and returns this message instead of crashing."""
