"""Provider contract and the cached OpenAI structured-output implementation."""

import json
import logging
import time
from functools import lru_cache
from typing import Any, Protocol, TypeVar

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    OpenAI,
    OpenAIError,
    RateLimitError,
)
from pydantic import BaseModel, ValidationError

from app.config import settings

logger = logging.getLogger(__name__)
ModelT = TypeVar("ModelT", bound=BaseModel)


class LLMProviderError(RuntimeError):
    """Safe, user-presentable model provider failure."""


class LLMConfigurationError(LLMProviderError):
    """The selected provider is missing required configuration."""


class LLMProvider(Protocol):
    """Interchangeable interface for validated structured model responses."""

    def complete(
        self,
        task: str,
        system_prompt: str,
        payload: dict[str, Any],
        output_model: type[ModelT],
    ) -> tuple[ModelT, int]:
        """Return a schema-validated output model and token usage."""


@lru_cache(maxsize=1)
def _client() -> OpenAI:
    """Build and retain one provider client for this process."""
    key = settings.openai_api_key
    if key is None or not key.get_secret_value():
        raise LLMConfigurationError(
            "Real model mode is enabled, but OPENAI_API_KEY is not configured."
        )
    return OpenAI(
        api_key=key.get_secret_value(),
        timeout=settings.llm_timeout_seconds,
        max_retries=0,
    )


def _safe_provider_error(error: Exception) -> LLMProviderError:
    if isinstance(error, AuthenticationError):
        return LLMProviderError("The model provider rejected its credentials. Check OPENAI_API_KEY.")
    if isinstance(error, RateLimitError):
        return LLMProviderError("The model provider is temporarily rate limited. Try again shortly.")
    if isinstance(error, APITimeoutError):
        return LLMProviderError("The model provider timed out. Try again.")
    if isinstance(error, APIConnectionError):
        return LLMProviderError("The model provider could not be reached. Check the network and retry.")
    if isinstance(error, BadRequestError):
        return LLMProviderError("The model request was rejected or exceeded the model context limit.")
    if isinstance(error, APIStatusError):
        return LLMProviderError("The model provider returned an error. Try again later.")
    if isinstance(error, OpenAIError):
        return LLMProviderError("The model provider request failed. Try again later.")
    return LLMProviderError("The model returned an invalid structured response.")


class OpenAIProvider:
    """OpenAI chat-completions provider with bounded retries and schema checks."""

    def __init__(self) -> None:
        self._client = _client()

    def complete(
        self,
        task: str,
        system_prompt: str,
        payload: dict[str, Any],
        output_model: type[ModelT],
    ) -> tuple[ModelT, int]:
        total_tokens = 0
        last_error: Exception | None = None
        for attempt in range(settings.llm_max_retries + 1):
            try:
                response = self._client.chat.completions.create(
                    model=settings.llm_model,
                    temperature=settings.llm_temperature if task == "summarize-results" else 0,
                    max_tokens=settings.llm_max_tokens,
                    response_format={"type": "json_object"},
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {
                            "role": "user",
                            "content": json.dumps(payload, default=str, ensure_ascii=True),
                        },
                    ],
                )
                total_tokens += response.usage.total_tokens if response.usage else 0
                content = response.choices[0].message.content
                if not content:
                    raise ValueError("empty model response")
                return output_model.model_validate_json(content), total_tokens
            except ValidationError as error:
                last_error = error
                logger.warning("Structured model output failed validation; attempt=%s", attempt + 1)
            except (AuthenticationError, BadRequestError) as error:
                raise _safe_provider_error(error) from None
            except (RateLimitError, APITimeoutError, APIConnectionError, APIStatusError) as error:
                last_error = error
                logger.warning(
                    "Model provider request failed; category=%s attempt=%s",
                    type(error).__name__,
                    attempt + 1,
                )
            except OpenAIError as error:
                raise _safe_provider_error(error) from None
            except (IndexError, TypeError, ValueError) as error:
                last_error = error
                logger.warning("Model response was malformed; attempt=%s", attempt + 1)
            except Exception as error:
                logger.warning("Unexpected model provider failure; category=%s", type(error).__name__)
                raise LLMProviderError(
                    "The model provider request failed unexpectedly. Try again later."
                ) from None

            if attempt < settings.llm_max_retries:
                time.sleep(min(0.25 * (2**attempt), 2.0))

        if last_error is not None and not isinstance(last_error, ValidationError):
            raise _safe_provider_error(last_error) from None
        raise LLMProviderError(
            "The model returned invalid structured output after the configured retries."
        ) from None
