"""Answer generation and LLM-as-Judge quality evaluation nodes.

answer_node: Synthesises an answer from the graded chunks using the LLM
  model chosen by ModelSelector for this query's complexity level.

judge_node: A separate LLM call evaluates the answer on three dimensions:
  - Faithfulness: Are all claims grounded in the retrieved chunks?
  - Relevance: Does the answer actually address the question?
  - Completeness: Does the answer cover all aspects of the question?

  weighted_score = faithfulness×0.5 + relevance×0.3 + completeness×0.2

  If weighted_score < 0.60, the judge recommends a corrective action and
  the pipeline loops back (up to max_judge_retries times).

The judge uses a potentially stronger model than the answer node — it's
harder to catch subtle errors in an answer than to generate one.
"""

from __future__ import annotations

import logging

from app.core.audit import QueryAudit
from app.rag.pipeline.llm_caller import LLMCallError, parse_llm
from app.rag.pipeline.model_selector import ModelSelector
from app.rag.pipeline.schemas import JudgeResult
from app.rag.pipeline.state import RAGGraphState

logger = logging.getLogger(__name__)

# Judge score threshold — answers below this trigger a retry.
JUDGE_PASS_THRESHOLD = 0.60

# Maximum number of judge-triggered retries before accepting the best answer seen.
MAX_JUDGE_RETRIES = 2

# System prompt for the answer node.
# The triple-quoted context block uses citation markers so the LLM's
# answer naturally includes source references in [filename] format.
ANSWER_SYSTEM_PROMPT = """You are an expert enterprise knowledge-base assistant.
Your role is to answer employee and staff questions using ONLY the retrieved document excerpts.

Rules:
1. Base your answer ONLY on the provided context — do not use training knowledge.
2. Cite your sources using [filename] markers within the answer text.
3. If the context does not contain enough information, clearly say so rather than guessing.
4. Be concise and factual. Use bullet points for lists.
5. If the question has multiple parts, address each part separately.

Prior conversation (for multi-turn context):
{history}

Retrieved context:
{context}

Question: {question}
"""


def _format_context(chunks: list, max_chars: int = 6000) -> str:
    """Build the context string for the LLM prompt from retrieved chunks.

    Formats each chunk as [filename (page N)] followed by the text.
    Respects a total character limit so we don't overflow the context window.
    """
    context_parts: list[str] = []
    total = 0
    for doc, score in chunks:
        source = doc.metadata.get("source", "unknown")
        page = doc.metadata.get("page")
        page_str = f" (page {page})" if page else ""
        header = f"[{source}{page_str}]"
        text = doc.page_content.strip()
        block = f"{header}\n{text}"

        if total + len(block) > max_chars:
            # Include a truncated version of this chunk if there's room
            remaining = max_chars - total - len(header) - 5
            if remaining > 100:
                context_parts.append(f"{header}\n{text[:remaining]}...")
            break

        context_parts.append(block)
        total += len(block) + 2

    return "\n\n".join(context_parts)


def _format_history(chat_history: list[dict]) -> str:
    """Convert chat history to a plain-text string for the prompt."""
    if not chat_history:
        return "None."
    lines = []
    for msg in chat_history[-6:]:  # last 6 turns to save tokens
        role = msg.get("role", "user").capitalize()
        lines.append(f"{role}: {msg.get('content', '').strip()}")
    return "\n".join(lines)


def answer_node(
    state: RAGGraphState,
    *,
    model_selector: ModelSelector,
    audit: QueryAudit,
) -> dict:
    """Generate an answer from the retrieved and graded chunks.

    Uses the LLM model chosen by ModelSelector based on query complexity.
    The context is formatted with source citations so the LLM can reference
    them naturally in the answer (e.g. "According to [HR-Policy.pdf] ...").

    If the LLM call fails, returns a retrieval-only fallback that shows the
    raw chunk text without an LLM-generated response.

    Sets:
      state['answer']      — the generated answer text
      state['best_answer'] — updated if this answer scores higher than previous
      state['best_score']  — the highest judge score seen so far
    """
    chunks = state.get("chunks", [])
    question = state.get("active_question", state.get("question", ""))
    chat_history = state.get("chat_history", [])
    llm_model = state.get("llm_model", model_selector.classifier_model())
    judge_retries = state.get("judge_retries", 0)

    context = _format_context(chunks)
    history = _format_history(chat_history)

    with audit.stage("answer", model=llm_model, context_chunks=len(chunks)) as stage:
        if not context.strip():
            # No context at all — tell the user rather than hallucinating
            answer = (
                "I could not find relevant information in the indexed documents to answer your question. "
                "Please try rephrasing your question or contact the relevant department directly."
            )
            stage.set(fallback="no_context")
            return {
                "answer": answer,
                "best_answer": state.get("best_answer", answer),
                "best_score": state.get("best_score", 0.0),
            }

        if model_selector.api_key is None:
            # No LLM — return raw context as the 'answer'
            answer = f"Retrieval-only mode (no LLM configured).\n\nRelevant context:\n{context[:3000]}"
            stage.set(fallback="no_llm")
            return {
                "answer": answer,
                "best_answer": state.get("best_answer", answer),
                "best_score": state.get("best_score", 0.0),
            }

        prompt = ANSWER_SYSTEM_PROMPT.format(
            history=history,
            context=context,
            question=question,
        )
        messages = [{"role": "user", "content": prompt}]

        try:
            if model_selector.provider == "openai":
                from openai import OpenAI
                client = OpenAI(api_key=model_selector.api_key)
                response = client.chat.completions.create(
                    model=llm_model,
                    messages=messages,  # type: ignore[arg-type]
                    temperature=0.1,
                )
                answer = response.choices[0].message.content or ""
            else:
                import anthropic
                client = anthropic.Anthropic(api_key=model_selector.api_key)
                response = client.messages.create(
                    model=llm_model,
                    max_tokens=2048,
                    temperature=0.1,
                    messages=messages,  # type: ignore[arg-type]
                )
                answer = response.content[0].text

        except Exception as exc:
            logger.warning("[answer] LLM answer generation failed: %s", exc)
            answer = (
                f"The LLM is temporarily unavailable. Here is the relevant context:\n\n{context[:2500]}"
            )
            stage.set(fallback="llm_error", error=str(exc))
            return {
                "answer": answer,
                "best_answer": state.get("best_answer", answer),
                "best_score": state.get("best_score", 0.0),
            }

        stage.set(answer_length=len(answer), model=llm_model)
        logger.info("[answer] Generated: model=%s length=%s chars", llm_model, len(answer))

        # Track best answer across judge retry cycles
        current_best = state.get("best_answer", "")
        current_best_score = state.get("best_score", 0.0)

        return {
            "answer": answer,
            "best_answer": answer if not current_best else current_best,
            "best_score": current_best_score,
        }


def judge_node(
    state: RAGGraphState,
    *,
    model_selector: ModelSelector,
    audit: QueryAudit,
) -> dict:
    """Evaluate the answer quality using LLM-as-Judge.

    Scores the answer on three dimensions and decides whether to:
      - Accept it (score >= 0.60)
      - Trigger a corrective action and retry (score < 0.60, retries remain)
      - Give the best answer seen so far (retries exhausted)

    If the judge call fails, accepts the current answer (fail-open) to avoid
    blocking the user indefinitely.

    Sets:
      state['judge_passed']       — True if score >= JUDGE_PASS_THRESHOLD
      state['judge_action']       — 'accept' | 'retrieve_more' | ... | 'give_best'
      state['judge_failure_reason']
      state['judge_scores']       — dict with individual dimension scores
      state['judge_retries']      — incremented each time the judge fires
      state['best_answer']        — updated if current score > previous best
      state['best_score']         — highest score seen across all judge iterations
    """
    answer = state.get("answer", "")
    question = state.get("active_question", state.get("question", ""))
    chunks = state.get("chunks", [])
    judge_model = state.get("judge_model", model_selector.classifier_model())
    judge_retries = state.get("judge_retries", 0)
    best_answer = state.get("best_answer", answer)
    best_score = state.get("best_score", 0.0)

    context_preview = "\n".join(
        f"[{doc.metadata.get('source', '?')}]\n{doc.page_content.strip()[:400]}"
        for doc, _ in chunks[:5]
    ) if chunks else "No chunks retrieved."

    with audit.stage("judge", attempt=judge_retries + 1, model=judge_model) as stage:
        if model_selector.api_key is None:
            # No LLM — accept whatever answer was generated
            stage.set(method="no_llm_accept", passed=True, overall_score=1.0)
            return {
                "judge_passed": True,
                "judge_action": "accept",
                "judge_failure_reason": None,
                "judge_scores": {"faithfulness": 1.0, "relevance": 1.0, "completeness": 1.0, "overall": 1.0},
                "judge_retries": judge_retries + 1,
                "best_answer": answer,
                "best_score": 1.0,
            }

        messages = [
            {
                "role": "system",
                "content": (
                    "You are an expert evaluator of RAG (Retrieval Augmented Generation) answers. "
                    "Your job is to evaluate the quality of an AI-generated answer by scoring it "
                    "on three dimensions: faithfulness, relevance, and completeness. "
                    "Be strict and objective — users rely on these answers for business decisions."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"QUESTION:\n{question}\n\n"
                    f"RETRIEVED CONTEXT (first 5 chunks):\n{context_preview}\n\n"
                    f"GENERATED ANSWER:\n{answer}\n\n"
                    "Evaluate this answer:\n"
                    "- Faithfulness (0-1): Are all claims grounded in the retrieved context?\n"
                    "- Relevance (0-1): Does the answer address the question?\n"
                    "- Completeness (0-1): Does the answer cover all aspects of the question?\n"
                    f"- Overall = faithfulness×0.5 + relevance×0.3 + completeness×0.2\n"
                    f"- Passed: True if overall >= {JUDGE_PASS_THRESHOLD}\n"
                    "- If not passed, suggest: retrieve_more, rewrite_query, change_department, or give_best.\n"
                    "Respond using the schema."
                ),
            },
        ]

        try:
            result: JudgeResult = parse_llm(
                model=judge_model,
                messages=messages,
                schema=JudgeResult,
                api_key=model_selector.api_key,
                provider=model_selector.provider,
            )
        except LLMCallError as exc:
            logger.warning("[judge] Judge LLM call failed, accepting current answer: %s", exc)
            stage.set(method="fail_open_accept", passed=True, overall_score=0.0)
            return {
                "judge_passed": True,
                "judge_action": "accept",
                "judge_failure_reason": None,
                "judge_scores": {},
                "judge_retries": judge_retries + 1,
                "best_answer": answer,
                "best_score": best_score,
            }

        scores = {
            "faithfulness": result.faithfulness_score,
            "relevance": result.relevance_score,
            "completeness": result.completeness_score,
            "overall": result.overall_score,
        }
        overall = result.overall_score

        # Update best answer tracking
        new_best_answer = answer if overall > best_score else best_answer
        new_best_score = max(overall, best_score)

        # Override the LLM's suggested_action to 'give_best' when retries are exhausted
        action = result.suggested_action
        if not result.passed and judge_retries >= MAX_JUDGE_RETRIES:
            action = "give_best"
            logger.info("[judge] Retries exhausted (%s), returning best answer (score=%.2f)", judge_retries, new_best_score)

        stage.set(
            passed=result.passed,
            overall_score=round(overall, 3),
            faithfulness=round(result.faithfulness_score, 3),
            relevance=round(result.relevance_score, 3),
            completeness=round(result.completeness_score, 3),
            action=action,
            failure_reason=result.failure_reason,
        )

        logger.info(
            "[judge] attempt=%s score=%.2f (F=%.2f R=%.2f C=%.2f) passed=%s action=%s",
            judge_retries + 1, overall,
            result.faithfulness_score, result.relevance_score, result.completeness_score,
            result.passed, action,
        )

        return {
            "judge_passed": result.passed or action in ("accept", "give_best"),
            "judge_action": action,
            "judge_failure_reason": result.failure_reason,
            "judge_scores": scores,
            "judge_retries": judge_retries + 1,
            "best_answer": new_best_answer,
            "best_score": new_best_score,
            # When giving the best answer, overwrite the current answer
            "answer": new_best_answer if action == "give_best" else answer,
        }
