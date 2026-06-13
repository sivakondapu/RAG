"""Query analysis node — rewrites, decomposes, and classifies the user question.

This node runs after the pre-guardrail and before routing/retrieval.
It answers three questions about the incoming query:

  1. Is this a compound question?  (e.g. "What is the leave policy AND overtime pay?")
     If yes → split into sub-queries so each can be retrieved independently.

  2. How complex is this query?
     simple / moderate / complex → drives which LLM tier is selected downstream.

  3. Is the question vague or ambiguous?
     If yes → rewrite it into a clearer, more retrieval-friendly form.
     e.g. "tell me about HR" → "What are the key HR policies for UK employees?"

Why rewrite?
  Embedding models perform best when the query is specific and uses vocabulary
  similar to the indexed documents.  "Tell me about leave" retrieves far fewer
  relevant chunks than "How many days of annual leave are employees entitled to?".
"""

from __future__ import annotations

import logging

from app.core.audit import QueryAudit
from app.rag.pipeline.llm_caller import LLMCallError, parse_llm
from app.rag.pipeline.model_selector import ModelSelector
from app.rag.pipeline.schemas import QueryAnalysisResult
from app.rag.pipeline.state import RAGGraphState

logger = logging.getLogger(__name__)


def query_analysis_node(
    state: RAGGraphState,
    *,
    model_selector: ModelSelector,
    audit: QueryAudit,
) -> dict:
    """Analyse the user query and prepare it for routing and retrieval.

    Reads:
      state['active_question'] — the (possibly PII-redacted) question from the guardrail

    Sets:
      state['sub_queries']    — list of focused search queries (one for simple, multiple for compound)
      state['active_question']— the rewritten question (cleaner version of the original)
      state['is_compound']    — True if multiple sub-queries were generated
      state['complexity']     — 'simple' | 'moderate' | 'complex'
      state['llm_model']      — model ID chosen for the answer node
      state['judge_model']    — model ID chosen for the judge node

    If the LLM is unavailable, falls back to using the original question as-is
    with 'moderate' complexity so the pipeline can still proceed.
    """
    active_question = state.get("active_question", state.get("question", ""))
    original_question = state.get("question", "")

    with audit.stage("query_analysis", original_question=original_question) as stage:
        if model_selector.api_key is None:
            # No LLM — use original question as-is, assume moderate complexity
            logger.warning("[query_analysis] No LLM available, skipping analysis")
            llm_model, judge_model = model_selector.for_complexity("moderate")
            stage.set(
                method="fallback_no_llm",
                is_compound=False,
                sub_queries=[active_question],
                complexity="moderate",
                llm_model=llm_model,
            )
            return {
                "sub_queries": [active_question],
                "active_question": active_question,
                "is_compound": False,
                "complexity": "moderate",
                "llm_model": llm_model,
                "judge_model": judge_model,
            }

        messages = [
            {
                "role": "system",
                "content": (
                    "You are a query analysis expert for an enterprise knowledge-base system. "
                    "The knowledge base contains: HR policies, finance procedures, legal guidelines, "
                    "IT documentation, operations manuals, sales guides, procurement rules, "
                    "and compliance documents. "
                    "Your job is to analyse user questions and prepare them for optimal retrieval."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Analyse this user question:\n\n{active_question}\n\n"
                    "Determine:\n"
                    "1. Is it a compound question covering multiple distinct topics?\n"
                    "2. Break it into focused sub-queries (one per topic).\n"
                    "3. Rewrite the main question to be more specific and retrieval-friendly.\n"
                    "4. Rate complexity: simple (single fact), moderate (comparison/summary), "
                    "complex (multi-step reasoning or cross-department synthesis).\n"
                    "5. Does this need multi-step reasoning? Does it need synthesis across multiple docs?\n"
                    "Respond using the schema."
                ),
            },
        ]

        try:
            result: QueryAnalysisResult = parse_llm(
                model=model_selector.classifier_model(),
                messages=messages,
                schema=QueryAnalysisResult,
                api_key=model_selector.api_key,
                provider=model_selector.provider,
            )
        except LLMCallError as exc:
            logger.warning("[query_analysis] LLM call failed, using original question: %s", exc)
            llm_model, judge_model = model_selector.for_complexity("moderate")
            stage.set(method="fallback_llm_error", is_compound=False, sub_queries=[active_question], complexity="moderate")
            return {
                "sub_queries": [active_question],
                "active_question": active_question,
                "is_compound": False,
                "complexity": "moderate",
                "llm_model": llm_model,
                "judge_model": judge_model,
            }

        llm_model, judge_model = model_selector.for_complexity(result.complexity)

        stage.set(
            method="llm",
            is_compound=result.is_compound,
            sub_queries=result.sub_queries,
            rewritten_question=result.rewritten_question,
            complexity=result.complexity,
            reasoning_required=result.reasoning_required,
            synthesis_required=result.synthesis_required,
            llm_model=llm_model,
            judge_model=judge_model,
        )

        logger.info(
            "[query_analysis] compound=%s complexity=%s sub_queries=%s model=%s",
            result.is_compound, result.complexity, len(result.sub_queries), llm_model,
        )

        return {
            "sub_queries": result.sub_queries,
            "active_question": result.rewritten_question,
            "is_compound": result.is_compound,
            "complexity": result.complexity,
            "llm_model": llm_model,
            "judge_model": judge_model,
        }
