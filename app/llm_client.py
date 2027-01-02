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

    def __init__(self, message: str, *, category: str):
        super().__init__(message, retryable=False, error_type="invalid_response")
        self.category = category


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

    except APIResponseValidationError:
        raise InvalidCompletionError(
            "The AI provider returned a malformed response.", category="sdk_validation",
        ) from None

    except APIStatusError as exc:
        status_code = exc.status_code
        body = getattr(exc, "body", None)
        error = body.get("error", body) if isinstance(body, dict) else None
        if (
            status_code == 400
            and kwargs.get("response_format") == {"type": "json_object"}
            and isinstance(error, dict)
            and error.get("code") == "json_validate_failed"
        ):
            raise InvalidCompletionError(
                "Groq could not produce valid JSON.", category="provider_json_validation",
            ) from None

        retryable = status_code in (408, 409, 429) or status_code >= 500

        raise LLMProviderError(
            f"Groq returned HTTP {status_code}.",
            retryable=retryable,
            error_type="http",
            status_code=status_code,
            request_id=getattr(exc, "request_id", None),
        ) from exc


def complete_text(
    system: str, user: str, *, max_tokens: int = 4000, json_mode: bool = False,
    metrics: dict | None = None,
) -> str:
    options: dict[str, Any] = {}
    if json_mode:
        options["response_format"] = {"type": "json_object"}
        if MODEL in {"openai/gpt-oss-20b", "openai/gpt-oss-120b"}:
            options["include_reasoning"] = False
    response = create_chat_completion(
        model=MODEL,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        temperature=0.2,
        max_completion_tokens=max_tokens,
        **options,
    )
    if metrics is not None:
        usage = getattr(response, "usage", None)
        for field in ("prompt_tokens", "completion_tokens"):
            count = getattr(usage, field, None)
            if type(count) is int and count >= 0:
                metrics[field] = count
        details = getattr(usage, "completion_tokens_details", None)
        reasoning_tokens = getattr(details, "reasoning_tokens", None)
        if type(reasoning_tokens) is int and reasoning_tokens >= 0:
            metrics["reasoning_tokens"] = reasoning_tokens
    choices = getattr(response, "choices", None)
    if not isinstance(choices, list) or not choices:
        raise InvalidCompletionError(
            "The AI provider returned no completion choices.", category="choices",
        )

    choice = choices[0]
    reason = getattr(choice, "finish_reason", None)
    message = getattr(choice, "message", None)
    content = getattr(message, "content", None)
    if metrics is not None:
        metrics["finish_reason"] = reason if reason in (
            "stop", "length", "content_filter", "tool_calls", "function_call",
        ) else "missing" if reason is None else "other"
        if isinstance(content, str):
            metrics["completion_chars"] = len(content)
    if reason != "stop":
        raise InvalidCompletionError(
            "The AI provider did not finish the completion.",
            category="truncated" if reason == "length" else "finish_reason",
        )
    if message is None or (content is not None and not isinstance(content, str)):
        raise InvalidCompletionError("Unexpected completion shape.", category="message_shape")
    if not isinstance(content, str) or not content.strip():
        raise InvalidCompletionError("The AI provider returned no usable text.", category="empty_text")
    if len(content) > 64_000:
        raise InvalidCompletionError("The AI provider returned too much text.", category="oversized_text")
    return content.strip()
