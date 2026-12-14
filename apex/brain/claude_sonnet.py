"""Claude Sonnet client — deep reasoning, code gen, report writing.

Wraps the shared base client with sensible defaults for long-context tasks.
Used by: Orchestrator (planning), AnalyserAgent (deep bug analysis),
CoderAgent (Java generation + review), ReporterAgent (3 reports),
MemoryAgent (synthesis), VoiceAgent (briefings).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from apex.brain._base_claude import BaseClaudeClient
from apex.config import get_config


class ClaudeSonnetClient(BaseClaudeClient):
    """Sonnet — APEX's reasoning brain."""

    component = "BRAIN-SONNET"

    def __init__(self, model: Optional[str] = None) -> None:
        cfg = get_config()
        super().__init__(
            model=model or cfg.model_sonnet,
            default_max_tokens=4096,
            default_temperature=0.3,
        )

    # Convenience shims so callers don't have to thread system+user themselves
    # through every call site.
    def reason(self, system: str, user: str, *, max_tokens: int = 4096, temperature: float = 0.3) -> str:
        return self.complete_text(system=system, user=user, max_tokens=max_tokens, temperature=temperature)

    def reason_json(self, system: str, user: str, *, max_tokens: int = 4096, temperature: float = 0.2) -> Any:
        return self.complete_json(system=system, user=user, max_tokens=max_tokens, temperature=temperature)

    def write_code(self, system: str, user: str, *, max_tokens: int = 6144, cache_system: bool = True) -> str:
        """Higher token budget, lower temperature for deterministic code gen.

        Caches the system prompt by default — the JAVA_GENERATION_SYSTEM
        prompt is large (~3K tokens with the POM-aware additions) and the
        same in every code-gen call within a run. The 5-minute cache TTL
        means the code-gen + review calls share a cached prefix, saving
        meaningful input-token cost.
        """
        return self.complete_text(
            system=system, user=user, max_tokens=max_tokens, temperature=0.1, cache_system=cache_system,
        )
