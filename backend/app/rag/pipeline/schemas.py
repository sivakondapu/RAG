"""Pydantic schemas for every structured LLM output in the pipeline.

Why structured outputs?
  - LLMs sometimes return free-text where JSON is expected.
  - OpenAI's `client.beta.chat.completions.parse()` guarantees the response
    matches the Pydantic schema or raises an error — no fragile string parsing.
  - Every schema here is used in exactly one pipeline node; the field names
    are deliberately verbose so the LLM understands what each field means.

These schemas are also used in the pipeline_trace audit JSON so each node's
decision is recorded in a structured, queryable format.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


# ─── Pre-guardrail ────────────────────────────────────────────────────────────

class PreGuardrailResult(BaseModel):
    """LLM decision on whether a user query is safe to process.

    The LLM checks for prompt injection attempts, harmful intent,
    off-topic questions, and jailbreak patterns that programmatic
    regex checks might miss.
    """

    safe: bool = Field(
        description="True if the query is safe to process. False means block immediately."
    )
    category: Literal[
        "safe",
        "prompt_injection",   # user tries to override system instructions
        "off_topic",          # query has nothing to do with enterprise knowledge
        "harmful_intent",     # violence, self-harm, illegal activity, etc.
        "pii_in_query",       # user sent SSN, credit card, password etc.
        "jailbreak",          # attempts to bypass AI safety restrictions
    ] = Field(description="Why the query was flagged (or 'safe' if it passed).")
    redacted_question: str | None = Field(
        default=None,
        description="The query with PII removed, if pii_in_query was detected. "
                    "Used instead of the original for downstream processing.",
    )
    block_reason: str | None = Field(
        default=None,
        description="Human-readable explanation shown to the user when safe=False.",
    )


# ─── Query analysis ───────────────────────────────────────────────────────────

class QueryAnalysisResult(BaseModel):
    """LLM analysis of a user query before routing and retrieval.

    This node determines:
      - Whether the query should be split into sub-queries (compound question).
      - The complexity level so the right LLM tier can be chosen.
      - Whether a query rewrite is needed (vague or ambiguous questions).
    """

    is_compound: bool = Field(
        description="True when the question asks about multiple distinct topics "
                    "that should be retrieved separately."
    )
    sub_queries: list[str] = Field(
        description="List of focused sub-questions. For simple queries this is a "
                    "single-item list containing the (possibly rewritten) question. "
                    "For compound queries each sub-query targets one retrieval."
    )
    rewritten_question: str = Field(
        description="The original question rewritten to be clearer and more specific. "
                    "Used as the primary search query. Same as original if no rewrite needed."
    )
    complexity: Literal["simple", "moderate", "complex"] = Field(
        description=(
            "simple: single-fact lookup (e.g. 'how many vacation days do we get?'). "
            "moderate: requires comparing two concepts or summarising a section. "
            "complex: multi-step reasoning, comparing policies across departments, "
            "or synthesising information from many sections."
        )
    )
    reasoning_required: bool = Field(
        description="True if the question requires multi-step logical reasoning "
                    "rather than simple fact retrieval."
    )
    synthesis_required: bool = Field(
        description="True if the answer must combine information from multiple "
                    "sections or documents (e.g. 'compare leave policies across all roles')."
    )


# ─── Department routing ───────────────────────────────────────────────────────

class RouteResult(BaseModel):
    """LLM decision on which department collection(s) to search.

    Used as the Tier 3 fallback when the SME routing collection and the
    LangGraph candidate iteration both fail to find a confident match.
    """

    departments: list[str] = Field(
        description="Ordered list of department codes to search. "
                    "First entry is the primary department; subsequent entries are "
                    "secondary departments to try if the first yields poor results. "
                    "Valid values: hr, finance, legal, it, operations, sales, "
                    "procurement, compliance, general."
    )
    confidence: float = Field(
        ge=0.0, le=1.0,
        description="Router's confidence that the selected departments are correct "
                    "(0.0 = guessing, 1.0 = certain)."
    )
    reasoning: str = Field(
        description="One sentence explaining why these departments were chosen. "
                    "Stored in the pipeline trace for audit/debugging."
    )


# ─── Chunk grading ────────────────────────────────────────────────────────────

class GradeResult(BaseModel):
    """LLM judgment on whether a retrieved chunk is relevant to the question.

    This quality gate runs after retrieval and before answer generation.
    Irrelevant chunks are filtered out so the LLM doesn't get confused by
    tangentially related content.
    """

    relevant: bool = Field(
        description="True if this chunk contains information useful for answering "
                    "the question. False means it should be discarded."
    )
    confidence: float = Field(
        ge=0.0, le=1.0,
        description="How confident the grader is in the relevance decision."
    )
    reason: str = Field(
        description="One sentence explaining why the chunk is or isn't relevant. "
                    "Stored in the audit trace for debugging retrieval quality."
    )


# ─── Answer judge ─────────────────────────────────────────────────────────────

class JudgeResult(BaseModel):
    """LLM-as-Judge evaluation of a generated answer.

    Uses a weighted scoring formula:
      overall = faithfulness×0.5 + relevance×0.3 + completeness×0.2

    If overall < 0.6 and retries remain, the judge triggers a corrective
    action (retrieve_more, rewrite_query, etc.) before re-answering.
    """

    faithfulness_score: float = Field(
        ge=0.0, le=1.0,
        description="Are all claims in the answer grounded in the retrieved chunks? "
                    "1.0 = every statement is directly supported by context. "
                    "0.0 = answer is entirely hallucinated."
    )
    relevance_score: float = Field(
        ge=0.0, le=1.0,
        description="Does the answer actually address the user's question? "
                    "1.0 = directly and completely on-topic. "
                    "0.0 = doesn't answer the question at all."
    )
    completeness_score: float = Field(
        ge=0.0, le=1.0,
        description="Does the answer cover all aspects of the question? "
                    "1.0 = nothing important is missing. "
                    "0.0 = only a tiny fraction of the question is addressed."
    )
    overall_score: float = Field(
        ge=0.0, le=1.0,
        description="Weighted overall quality: faithfulness×0.5 + relevance×0.3 + completeness×0.2."
    )
    passed: bool = Field(
        description="True if overall_score >= 0.60. Below this threshold the pipeline "
                    "attempts a corrective action before re-answering."
    )
    failure_reason: str | None = Field(
        default=None,
        description="When passed=False, explains what was wrong. "
                    "Stored in the audit trace so failed queries can be reviewed."
    )
    suggested_action: Literal[
        "accept",           # score is good, use this answer
        "retrieve_more",    # the chunks weren't enough, try fetching more
        "rewrite_query",    # the question was unclear, try a rewritten version
        "change_department",# might be in a different department's documents
        "give_best",        # retries exhausted, return the best answer seen so far
    ] = Field(
        description="What the pipeline should do next. 'accept' and 'give_best' "
                    "both end the loop; others trigger another iteration."
    )


# ─── Post-guardrail ───────────────────────────────────────────────────────────

class PostGuardrailResult(BaseModel):
    """LLM safety check on the generated answer before returning it to the user.

    Checks for PII leakage, hallucinated claims, confidentiality violations,
    and harmful content.  If the answer can be safely redacted it is; if the
    violation is too severe the answer is blocked entirely.
    """

    safe: bool = Field(
        description="True if the answer can be returned (possibly after redaction). "
                    "False means block the response and return an error message."
    )
    pii_detected: bool = Field(
        description="True if the answer contains personal identifying information "
                    "(names, SSNs, emails, phone numbers, etc.) that wasn't in the "
                    "user's original question."
    )
    confidentiality_violation: bool = Field(
        description="True if the answer reveals information the user's group is "
                    "not authorised to see (e.g. salary data to a non-HR user)."
    )
    ungrounded_claim: bool = Field(
        description="True if the answer makes factual claims not supported by the "
                    "retrieved chunks (hallucination)."
    )
    redacted_answer: str = Field(
        description="The answer with any PII replaced by [REDACTED]. "
                    "Same as the original answer if no redaction was needed."
    )
    action: Literal[
        "pass",            # answer is safe, return as-is
        "redact_and_pass", # PII was found, return the redacted version
        "block",           # violation too severe, do not return the answer
    ] = Field(description="What to do with the answer.")
    block_reason: str | None = Field(
        default=None,
        description="When action='block', the reason shown to the user instead of the answer."
    )
