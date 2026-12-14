"""Retry decorator for AI / API calls.

Uses tenacity's exponential backoff. Distinguishes retryable transport errors
(timeouts, 5xx, rate limits) from non-retryable client errors (4xx other than
429) so we don't burn budget retrying a malformed request.
"""
from __future__ import annotations

from typing import Any, Callable, Tuple, Type

from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

# Exceptions worth retrying. We import lazily and broadly because the AI SDKs
# move types around between minor versions.
_RETRYABLE: Tuple[Type[BaseException], ...] = (
    TimeoutError,
    ConnectionError,
)

try:  # pragma: no cover — exercised when anthropic is installed
    import anthropic  # type: ignore

    _RETRYABLE = (
        *_RETRYABLE,
        getattr(anthropic, "APITimeoutError", Exception),
        getattr(anthropic, "APIConnectionError", Exception),
        getattr(anthropic, "RateLimitError", Exception),
        getattr(anthropic, "InternalServerError", Exception),
    )
except Exception:  # pragma: no cover
    pass


def retry_api(*, attempts: int = 4, min_wait: float = 1.0, max_wait: float = 16.0) -> Callable[..., Any]:
    """Decorator: retry transient API failures with exponential backoff."""
    return retry(
        retry=retry_if_exception_type(_RETRYABLE),
        stop=stop_after_attempt(attempts),
        wait=wait_exponential(multiplier=min_wait, max=max_wait),
        reraise=True,
    )
