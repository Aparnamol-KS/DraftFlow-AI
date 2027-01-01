"""Shared Groq client and chat-completion entry point.

This module centralises provider construction, API access,
timeout configuration, SDK-level retries, and provider
error normalisation.
"""

import logging
import os
from typing import Any

from dotenv import load_dotenv
from groq import (
    APIConnectionError,
    APIResponseValidationError,
    APIStatusError,
    APITimeoutError,
    Groq,
)

from app.generation import remaining_time

load_dotenv()

MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")


class LLMProviderError(RuntimeError):
    """Normalized error raised when a Groq request fails."""

    def __init__(
        self,
        message: str,
        *,
        retryable: bool,
        error_type: str,
        status_code: int | None = None,
        request_id: str | None = None,
    ):
        super().__init__(message)
        self.retryable = retryable
        self.error_type = error_type
        self.status_code = status_code
        self.request_id = request_id


class InvalidCompletionError(LLMProviderError):
    """The provider response could not be used by the workflow."""

    def __init__(self, message: str):
        super().__init__(message, retryable=False, error_type="invalid_response")


client = Groq(
    api_key=os.getenv("GROQ_API_KEY"),
    max_retries=2,
    timeout=60.0,  # Prevents a request from waiting indefinitely
)

# SDK debug records may contain the completion payload and transport headers.
for logger_name in ("groq", "groq._base_client", "httpx", "httpcore", "httpcore.http11",
                    "httpcore.http2", "httpcore.connection", "httpcore.proxy"):
    logging.getLogger(logger_name).setLevel(logging.CRITICAL + 1)


def create_chat_completion(**kwargs: Any):
    """Create a Groq completion and normalize provider failures."""

    remaining = remaining_time()
    if remaining is not None:
        kwargs.setdefault("timeout", min(60.0, remaining))
    try:
        response = client.chat.completions.create(**kwargs)
        remaining_time()
        return response

    except APITimeoutError as exc:
        raise LLMProviderError(
            "Groq request timed out after the configured retries.",
            retryable=True,
            error_type="timeout",
        ) from exc

    except APIConnectionError as exc:
        raise LLMProviderError(
            "Could not establish a connection to Groq.",
            retryable=True,
            error_type="connection",
        ) from exc

    except APIResponseValidationError as exc:
        raise InvalidCompletionError("The AI provider returned a malformed response.") from exc

    except APIStatusError as exc:
        status_code = exc.status_code

        retryable = status_code in (408, 409, 429) or status_code >= 500

        raise LLMProviderError(
            f"Groq returned HTTP {status_code}.",
            retryable=retryable,
            error_type="http",
            status_code=status_code,
            request_id=getattr(exc, "request_id", None),
        ) from exc


def complete_text(system: str, user: str, *, max_tokens: int = 4000) -> str:
    response = create_chat_completion(
        model=MODEL,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        temperature=0.2,
        max_completion_tokens=max_tokens,
    )
    choices = getattr(response, "choices", None)
    if not isinstance(choices, list) or not choices:
        raise InvalidCompletionError("The AI provider returned no completion choices.")

    choice = choices[0]
    if getattr(choice, "finish_reason", None) != "stop":
        raise InvalidCompletionError("The AI provider did not finish the completion.")

    message = getattr(choice, "message", None)
    content = getattr(message, "content", None)
    if not isinstance(content, str) or not content.strip():
        raise InvalidCompletionError("The AI provider returned no usable text.")
    if len(content) > 64_000:
        raise InvalidCompletionError("The AI provider returned too much text.")
    return content.strip()
