"""Unified LLM structured-output caller for the pipeline nodes.

All pipeline nodes need to get a typed Pydantic object back from the LLM.
This module provides a single `parse_llm()` function that:
  1. Tries OpenAI's native structured-output API first (most reliable).
  2. Falls back to Anthropic's JSON mode + manual parsing.
  3. Handles timeouts, rate limits, and parse errors with clean exceptions.

Using this instead of LangChain's chain abstraction keeps the code readable
and makes it easy to see exactly what prompt is being sent to the LLM.
"""

from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING, TypeVar

from pydantic import BaseModel

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class LLMCallError(Exception):
    """Raised when the LLM call fails and no fallback is available."""
    pass


def parse_llm_openai(
    *,
    model: str,
    messages: list[dict],
    schema: type[T],
    api_key: str,
    temperature: float = 0.0,
) -> T:
    """Call OpenAI with structured output and parse directly into a Pydantic model.

    Uses `client.beta.chat.completions.parse()` which guarantees the response
    matches the schema or raises a ParseError — no string manipulation needed.

    The temperature is set to 0.0 for all classification/routing calls to make
    the LLM as deterministic as possible.  Only the answer node uses a slightly
    higher temperature (0.1) for more natural-sounding responses.

    Args:
        model: OpenAI model ID (e.g. 'gpt-4o-mini').
        messages: List of {'role': ..., 'content': ...} dicts.
        schema: The Pydantic model class to parse the response into.
        api_key: OpenAI API key.
        temperature: Sampling temperature (0.0 = deterministic).

    Returns:
        A validated instance of `schema`.

    Raises:
        LLMCallError: If the API call fails or the response cannot be parsed.
    """
    try:
        from openai import OpenAI

        client = OpenAI(api_key=api_key)
        completion = client.beta.chat.completions.parse(
            model=model,
            messages=messages,  # type: ignore[arg-type]
            response_format=schema,
            temperature=temperature,
        )
        result = completion.choices[0].message.parsed
        if result is None:
            raise LLMCallError(f"OpenAI returned None for schema {schema.__name__}")
        return result
    except LLMCallError:
        raise
    except Exception as exc:
        raise LLMCallError(f"OpenAI structured output failed ({schema.__name__}): {exc}") from exc


def parse_llm_anthropic(
    *,
    model: str,
    messages: list[dict],
    schema: type[T],
    api_key: str,
    temperature: float = 0.0,
) -> T:
    """Call Anthropic and parse the JSON response into a Pydantic model.

    Anthropic doesn't have a native structured-output mode like OpenAI, so
    we instruct it to respond with raw JSON matching the schema's field names,
    then parse that JSON with Pydantic.  A system message is prepended to make
    the JSON instruction clear.

    Args:
        model: Anthropic model ID (e.g. 'claude-haiku-4-5-20251001').
        messages: List of {'role': ..., 'content': ...} dicts.
        schema: The Pydantic model class to parse the response into.
        api_key: Anthropic API key.
        temperature: Sampling temperature.

    Returns:
        A validated instance of `schema`.

    Raises:
        LLMCallError: If the API call fails or the JSON cannot be parsed.
    """
    try:
        import anthropic

        client = anthropic.Anthropic(api_key=api_key)

        # Build the JSON schema description so Anthropic knows the exact fields expected.
        schema_desc = json.dumps(schema.model_json_schema(), indent=2)
        json_system = (
            f"Respond ONLY with a valid JSON object matching this schema:\n{schema_desc}\n"
            "Do not include any explanation or markdown — just the raw JSON."
        )

        # Inject JSON instruction as the first system message.
        augmented = [{"role": "user", "content": json_system + "\n\n" + messages[0].get("content", "")}]
        augmented += messages[1:]

        response = client.messages.create(
            model=model,
            max_tokens=1024,
            temperature=temperature,
            messages=augmented,  # type: ignore[arg-type]
        )
        raw_text = response.content[0].text.strip()

        # Strip markdown code fences if the model added them despite instructions.
        if raw_text.startswith("```"):
            raw_text = raw_text.split("```")[1]
            if raw_text.startswith("json"):
                raw_text = raw_text[4:]

        return schema.model_validate_json(raw_text)
    except LLMCallError:
        raise
    except Exception as exc:
        raise LLMCallError(f"Anthropic structured output failed ({schema.__name__}): {exc}") from exc


def parse_llm(
    *,
    model: str,
    messages: list[dict],
    schema: type[T],
    api_key: str | None,
    provider: str = "openai",
    temperature: float = 0.0,
) -> T:
    """Dispatch to the right provider and return a typed Pydantic result.

    This is the single entry point used by all pipeline nodes.  Provider is
    determined by the ModelSelector and passed down.

    Args:
        model: Model ID string.
        messages: Chat messages for the LLM.
        schema: Pydantic class to parse the response into.
        api_key: API key (None in retrieval-only / test mode).
        provider: 'openai' or 'anthropic'.
        temperature: Sampling temperature.

    Returns:
        Validated instance of `schema`.

    Raises:
        LLMCallError: If the call fails.
    """
    if api_key is None:
        raise LLMCallError("No API key configured — cannot call LLM for structured output.")

    if provider == "anthropic":
        return parse_llm_anthropic(
            model=model, messages=messages, schema=schema,
            api_key=api_key, temperature=temperature,
        )
    return parse_llm_openai(
        model=model, messages=messages, schema=schema,
        api_key=api_key, temperature=temperature,
    )
