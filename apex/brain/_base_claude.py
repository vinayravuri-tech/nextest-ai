"""Shared Claude client plumbing.

A single ``anthropic.Anthropic`` instance is shared across all three
specialised clients. Subclasses configure the model id, default token budget,
and temperature; the base class handles message construction, retries, and
JSON extraction.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any, Dict, Iterable, List, Optional

import anthropic

from apex.config import get_config
from apex.utils.logger import get_logger
from apex.utils.retry import retry_api

_log = get_logger("BRAIN")

_CLIENT: Optional[anthropic.Anthropic] = None


def _client() -> anthropic.Anthropic:
    global _CLIENT
    if _CLIENT is None:
        _CLIENT = anthropic.Anthropic(api_key=get_config().anthropic_api_key)
    return _CLIENT


_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL | re.IGNORECASE)
_DECODER = json.JSONDecoder()


def extract_json(raw: str) -> Any:
    """Best-effort JSON parser for model outputs.

    Handles the four common shapes models emit:
      1. Pure JSON (preferred — what our prompts ask for).
      2. JSON wrapped in a ```json ... ``` fence.
      3. JSON with a stray prose preamble ("Sure, here you go: { ... }").
      4. Multiple JSON objects concatenated — we return the first complete one.
         (Observed in production when Haiku returned both an action JSON and a
         second "alternative" JSON in a single response.)

    Raises ``ValueError`` if no parsable JSON object can be located.
    """
    if raw is None:
        raise ValueError("Empty model response")
    text = raw.strip()

    fence = _FENCE_RE.match(text)
    if fence:
        text = fence.group(1).strip()

    # Whole-string parse first — fast path when the model behaves.
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # Walk to the first '{' and decode from there. raw_decode returns the
    # first complete JSON object plus its end position, so trailing prose or
    # additional JSON objects don't cause "Extra data" failures.
    idx = text.find("{")
    while idx != -1:
        try:
            obj, _end = _DECODER.raw_decode(text[idx:])
            return obj
        except json.JSONDecodeError:
            idx = text.find("{", idx + 1)

    raise ValueError("Model response did not contain valid JSON")


class BaseClaudeClient:
    """Common implementation shared by Sonnet/Haiku/Vision clients."""

    component: str = "BRAIN"

    def __init__(self, model: str, *, default_max_tokens: int, default_temperature: float):
        self.model = model
        self.default_max_tokens = default_max_tokens
        self.default_temperature = default_temperature
        self.log = get_logger(self.component)

    @retry_api()
    def _complete(
        self,
        *,
        system: str,
        messages: List[Dict[str, Any]],
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        cache_system: bool = False,
    ) -> str:
        """Call Anthropic messages API and return the concatenated text content.

        When ``cache_system=True`` and the system prompt is long enough to
        meet Anthropic's caching minimum (~1024 tokens for Sonnet), the
        system message is wrapped with ``cache_control: ephemeral``. Subsequent
        calls within the 5-minute TTL pay ~10% of input cost on the cached
        portion. Saves a lot of money when conventions/PO/sample blocks are
        reused across the run's code-gen + review + report calls.
        """
        sys_payload: Any
        if cache_system and system and len(system) > 2000:
            # Anthropic accepts the system parameter as either a string OR a
            # list of content blocks. Block form is required for cache_control.
            sys_payload = [{
                "type": "text",
                "text": system,
                "cache_control": {"type": "ephemeral"},
            }]
        else:
            sys_payload = system

        started = time.monotonic()
        response = _client().messages.create(
            model=self.model,
            system=sys_payload,
            messages=messages,
            max_tokens=max_tokens or self.default_max_tokens,
            temperature=self.default_temperature if temperature is None else temperature,
        )
        latency_ms = int((time.monotonic() - started) * 1000)

        # Record per-call cost so the dashboard + budget check have ground truth.
        # Failures here must NOT break the API path — cost telemetry is advisory.
        try:
            usage = getattr(response, "usage", None)
            if usage is not None:
                from apex.quality.cost_tracker import get_tracker
                get_tracker().record_call(
                    model=self.model,
                    input_tokens=int(getattr(usage, "input_tokens", 0) or 0),
                    cache_read_input_tokens=int(getattr(usage, "cache_read_input_tokens", 0) or 0),
                    output_tokens=int(getattr(usage, "output_tokens", 0) or 0),
                    latency_ms=latency_ms,
                    component=self.component,
                )
        except Exception:
            pass

        return _join_text_blocks(response.content)

    def complete_text(
        self,
        *,
        system: str,
        user: str,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        cache_system: bool = False,
    ) -> str:
        """Single-turn text completion. ``cache_system`` enables Anthropic
        prompt caching on the system prompt (5-min TTL)."""
        return self._complete(
            system=system,
            messages=[{"role": "user", "content": user}],
            max_tokens=max_tokens,
            temperature=temperature,
            cache_system=cache_system,
        )

    def complete_json(
        self,
        *,
        system: str,
        user: str,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        cache_system: bool = False,
    ) -> Any:
        """Text completion + JSON parsing in one call."""
        raw = self.complete_text(
            system=system,
            user=user,
            max_tokens=max_tokens,
            temperature=temperature,
            cache_system=cache_system,
        )
        return extract_json(raw)


def _join_text_blocks(content: Iterable[Any]) -> str:
    """Concatenate the text blocks from an Anthropic ``MessageContent`` list."""
    parts: List[str] = []
    for block in content or []:
        text = getattr(block, "text", None)
        if text:
            parts.append(text)
        elif isinstance(block, dict) and block.get("type") == "text":
            parts.append(str(block.get("text", "")))
    return "".join(parts)


def build_image_message(user_text: str, image_b64: str, media_type: str = "image/png") -> List[Dict[str, Any]]:
    """Build a single user message containing an image plus accompanying text."""
    return [
        {
            "role": "user",
            "content": [
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": media_type,
                        "data": image_b64,
                    },
                },
                {"type": "text", "text": user_text},
            ],
        }
    ]
