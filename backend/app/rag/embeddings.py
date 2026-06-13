import logging

from langchain_core.embeddings import Embeddings

from app.core.config import Settings

logger = logging.getLogger(__name__)


def build_embeddings(settings: Settings) -> Embeddings:
    """Create the embedding backend used to convert text into vectors.

    Tries providers in priority order and returns the first one that loads
    successfully.  The same embedding model must be used for both indexing
    and querying — mixing models breaks similarity search.

    Priority order:
      1. OpenAI  (text-embedding-3-small by default) — best quality, needs API key
      2. FastEmbed (BAAI/bge-small-en-v1.5) — fast local model, no API key needed
      3. sentence-transformers (all-MiniLM-L6-v2) — CPU-only fallback

    Raises RuntimeError if no backend can be loaded at all.
    """
    if settings.openai_api_key:
        try:
            from langchain_openai import OpenAIEmbeddings

            logger.info("Using OpenAI embeddings model: %s", settings.openai_embedding_model)
            return OpenAIEmbeddings(
                model=settings.openai_embedding_model,
                api_key=settings.openai_api_key,
            )
        except Exception as exc:
            logger.warning("OpenAI embeddings unavailable, falling back to local embeddings: %s", exc)

    if settings.use_fastembed_by_default:
        try:
            from langchain_community.embeddings.fastembed import FastEmbedEmbeddings

            logger.info("Using FastEmbed local embeddings model: %s", settings.fastembed_model)
            return FastEmbedEmbeddings(model_name=settings.fastembed_model)
        except Exception as exc:
            logger.warning("FastEmbed unavailable, trying sentence-transformers fallback: %s", exc)

    try:
        from langchain_community.embeddings import HuggingFaceEmbeddings

        model_name = "sentence-transformers/all-MiniLM-L6-v2"
        logger.info("Using sentence-transformers fallback embeddings model: %s", model_name)
        return HuggingFaceEmbeddings(model_name=model_name)
    except Exception as exc:
        msg = (
            "No embedding backend could be initialized. Install fastembed or sentence-transformers, "
            "or provide OPENAI_API_KEY."
        )
        raise RuntimeError(msg) from exc
