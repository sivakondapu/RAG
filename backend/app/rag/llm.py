import logging
from dataclasses import dataclass
from typing import Any

from app.core.config import Settings

logger = logging.getLogger(__name__)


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
    mode: str
    model: Any | None = None

    def answer(self, question: str, context: str, chat_history: list[dict[str, str]]) -> str:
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
