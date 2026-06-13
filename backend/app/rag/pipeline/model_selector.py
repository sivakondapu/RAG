"""ModelSelector — maps query complexity to the appropriate LLM model pair.

Why bother with different models per complexity level?
  - Simple fact lookups (e.g. 'how many vacation days?') need fast, cheap models.
  - Complex multi-step reasoning needs a stronger model.
  - Matching model capability to task saves ~60% on API costs without
    meaningfully reducing quality on simple queries.

The selector returns a (llm_model, judge_model) tuple:
  - llm_model: used by the answer node to generate the response.
  - judge_model: used by the judge node to evaluate the response.
    Usually the same as llm_model for simple/moderate queries, but upgraded
    to a stronger model for complex ones (a weaker judge can't catch
    subtle reasoning errors in complex answers).
"""

from __future__ import annotations

from app.core.config import Settings


class ModelSelector:
    """Selects the right LLM models based on query complexity and the configured provider.

    Supports OpenAI and Anthropic provider families.  The provider is chosen
    automatically: if OPENAI_API_KEY is set, use OpenAI; if only
    ANTHROPIC_API_KEY is set, use Anthropic.
    """

    # Model assignments per provider × complexity level.
    # Format: { provider: { complexity: (answer_model, judge_model) } }
    _MODELS: dict[str, dict[str, tuple[str, str]]] = {
        "openai": {
            # gpt-4o-mini is 10-20× cheaper than gpt-4o and good enough for
            # straightforward lookups.  Both answer and judge use the same model
            # to avoid spending more on judging than on answering.
            "simple":   ("gpt-4o-mini",  "gpt-4o-mini"),
            # Moderate queries get a cheaper answer model but a stronger judge
            # so quality evaluation is accurate even on mid-tier answers.
            "moderate": ("gpt-4o-mini",  "gpt-4o"),
            # Complex queries need the full model for both answer and evaluation.
            "complex":  ("gpt-4o",       "gpt-4o"),
        },
        "anthropic": {
            "simple":   ("claude-haiku-4-5-20251001", "claude-haiku-4-5-20251001"),
            "moderate": ("claude-haiku-4-5-20251001", "claude-sonnet-4-6"),
            "complex":  ("claude-sonnet-4-6",         "claude-sonnet-4-6"),
        },
    }

    # Model used for quick structural tasks: routing, grading, guardrails.
    # Always the cheapest/fastest capable model regardless of query complexity.
    CLASSIFIER_MODEL = "gpt-4o-mini"
    CLASSIFIER_MODEL_ANTHROPIC = "claude-haiku-4-5-20251001"

    def __init__(self, settings: Settings) -> None:
        """Determine which provider to use based on available API keys."""
        if settings.openai_api_key:
            self._provider = "openai"
            self._api_key = settings.openai_api_key
        elif settings.anthropic_api_key:
            self._provider = "anthropic"
            self._api_key = settings.anthropic_api_key
        else:
            # No LLM configured — pipeline will degrade to retrieval-only
            self._provider = "openai"
            self._api_key = None

    @property
    def provider(self) -> str:
        """The active LLM provider ('openai' or 'anthropic')."""
        return self._provider

    @property
    def api_key(self) -> str | None:
        """The API key for the active provider."""
        return self._api_key

    def for_complexity(self, complexity: str) -> tuple[str, str]:
        """Return (answer_model, judge_model) for the given complexity level.

        Args:
            complexity: 'simple', 'moderate', or 'complex'. Unknown values
                fall back to 'moderate'.

        Returns:
            Tuple of (answer_model_id, judge_model_id) strings suitable for
            passing directly to the OpenAI or Anthropic API.
        """
        provider_map = self._MODELS.get(self._provider, self._MODELS["openai"])
        # Unknown complexity levels fall back to 'moderate' — safe middle ground.
        return provider_map.get(complexity, provider_map["moderate"])

    def classifier_model(self) -> str:
        """Return the model ID to use for fast classification tasks.

        Classification tasks (routing, grading, guardrails) have simple
        structured outputs and don't need a strong model.  Using the fastest
        available model here keeps latency low for every query.
        """
        if self._provider == "anthropic":
            return self.CLASSIFIER_MODEL_ANTHROPIC
        return self.CLASSIFIER_MODEL
