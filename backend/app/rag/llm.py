import logging
from dataclasses import dataclass
from typing import Any

from app.core.config import Settings

logger = logging.getLogger(__name__)


# System prompt sent to the LLM on every query.
# {history}, {context}, and {question} are filled in at call time.
# The instruction "Use ONLY the retrieved context" is the core RAG contract —
# it tells the model not to answer from its training data alone.
SYSTEM_PROMPT = """You are an enterprise RAG assistant.
Use ONLY the retrieved context to answer the question.
If details are missing, clearly say what is missing.
Prefer concise, factual answers and include citation markers like [source-file.ext].

Conversation history:
{history}

Retrieved context:
{context}

Question:
{question}
"""


def _stringify_history(chat_history: list[dict[str, str]]) -> str:
    """Convert the last 10 chat messages into a plain-text string for the prompt.

    Only the last 10 messages are included to avoid token overflows.
    Each message is formatted as "role: content" on its own line.
    Returns a static 'No prior history.' string when the list is empty.
    """
    if not chat_history:
        return "No prior history."
    lines: list[str] = []
    for message in chat_history[-10:]:
        role = message.get("role", "user")
        content = message.get("content", "").strip()
        lines.append(f"{role}: {content}")
    return "\n".join(lines)


@dataclass
class LLMBackend:
    """Wraps a LangChain chat model with a degradation path to retrieval-only mode.

    When the LLM is unavailable (bad key, network error, quota exceeded),
    this class degrades gracefully by returning the raw retrieved context
    instead of an LLM-generated answer.  The 'mode' field records which
    provider + model is currently active — it is written to the audit log
    so every query's LLM choice is traceable.
    """

    mode: str          # e.g. "openai:gpt-4o-mini", "anthropic:claude-sonnet-4-6", "retrieval_only"
    model: Any | None  # LangChain ChatModel instance, or None in retrieval_only mode

    def answer(self, question: str, context: str, chat_history: list[dict[str, str]]) -> str:
        """Generate an answer from the retrieved context using the configured LLM.

        If running in retrieval_only mode (no LLM), returns the raw context text
        directly.  If the LLM call fails mid-session, automatically downgrades
        this instance to retrieval_only mode and logs a warning so subsequent
        calls also degrade without crashing.

        Args:
            question: The user's original question.
            context: Concatenated text of retrieved chunks, prefixed with citations.
            chat_history: Previous conversation turns for multi-turn context.

        Returns:
            LLM-generated answer string, or raw context excerpt in fallback mode.
        """
        if self.mode == "retrieval_only" or self.model is None:
            if not context.strip():
                return "I could not find relevant context in the indexed documents."
            return (
                "I am running in retrieval-only mode (no external LLM configured).\n\n"
                f"Relevant context:\n{context[:2200]}"
            )

        prompt = SYSTEM_PROMPT.format(
            history=_stringify_history(chat_history),
            context=context,
            question=question,
        )
        try:
            response = self.model.invoke(prompt)
            content = getattr(response, "content", None)
            return content if isinstance(content, str) and content else str(response)
        except Exception as exc:
            # LLM call failed — downgrade this session to retrieval_only so we
            # don't keep hammering a broken endpoint on subsequent queries.
            logger.warning("LLM invocation failed, falling back to retrieval-only mode: %s", exc)
            self.mode = "retrieval_only"
            self.model = None
            if not context.strip():
                return "I could not find relevant context in the indexed documents."
            return (
                "The configured LLM endpoint is unavailable, so I switched to retrieval-only mode.\n\n"
                f"Relevant context:\n{context[:2200]}"
            )


def build_llm_backend(settings: Settings) -> LLMBackend:
    """Construct the best available LLM backend for the current environment.

    Tries providers in order: OpenAI → Anthropic → Ollama → retrieval_only.
    The first provider with a valid API key / reachable endpoint wins.

    This is used at startup to create the singleton LLM instance that
    all chat requests share.  The pipeline nodes use their own OpenAI client
    for structured outputs (Pydantic parsing); this backend is the simpler
    'just generate text' path for the final answer node.
    """
    if settings.openai_api_key:
        try:
            from langchain_openai import ChatOpenAI

            model = ChatOpenAI(
                model=settings.openai_chat_model,
                api_key=settings.openai_api_key,
                temperature=0.1,
            )
            logger.info("Using OpenAI chat model: %s", settings.openai_chat_model)
            return LLMBackend(mode=f"openai:{settings.openai_chat_model}", model=model)
        except Exception as exc:
            logger.warning("OpenAI chat model unavailable, trying Anthropic fallback: %s", exc)

    if settings.anthropic_api_key:
        try:
            from langchain_anthropic import ChatAnthropic

            model = ChatAnthropic(
                model=settings.anthropic_chat_model,
                api_key=settings.anthropic_api_key,
                temperature=0.1,
            )
            logger.info("Using Anthropic chat model: %s", settings.anthropic_chat_model)
            return LLMBackend(mode=f"anthropic:{settings.anthropic_chat_model}", model=model)
        except Exception as exc:
            logger.warning("Anthropic chat model unavailable, trying Ollama fallback: %s", exc)

    try:
        from langchain_ollama import ChatOllama

        model = ChatOllama(
            model=settings.ollama_chat_model,
            base_url=settings.ollama_base_url,
            temperature=0.1,
        )
        logger.info("Using Ollama chat model: %s", settings.ollama_chat_model)
        return LLMBackend(mode=f"ollama:{settings.ollama_chat_model}", model=model)
    except Exception as exc:
        logger.warning("Ollama unavailable, switching to retrieval-only mode: %s", exc)
        return LLMBackend(mode="retrieval_only", model=None)
