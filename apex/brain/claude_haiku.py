"""Claude Haiku client — fast classification + navigation decisions.

The NavigatorAgent makes 25-40 decisions per run. Using Sonnet for those
would multiply latency and cost by 10x with no measurable accuracy gain on
single-action JSON outputs. Haiku is the right tool here.
"""
from __future__ import annotations

from typing import Any, Optional

from apex.brain._base_claude import BaseClaudeClient, build_image_message
from apex.config import get_config


class ClaudeHaikuClient(BaseClaudeClient):
    """Haiku — APEX's fast decision-maker."""

    component = "BRAIN-HAIKU"

    def __init__(self, model: Optional[str] = None) -> None:
        cfg = get_config()
        super().__init__(
            model=model or cfg.model_haiku,
            default_max_tokens=1024,
            default_temperature=0.0,  # we want deterministic single-action decisions
        )

    def decide(self, system: str, user: str, *, max_tokens: int = 1024) -> Any:
        """Return parsed JSON for fast yes/no or action decisions."""
        return self.complete_json(system=system, user=user, max_tokens=max_tokens, temperature=0.0)

    def decide_with_screenshot(
        self,
        *,
        system: str,
        user: str,
        screenshot_b64: str,
        max_tokens: int = 1024,
    ) -> Any:
        """Same as :meth:`decide` but ships a screenshot alongside the prompt."""
        raw = self._complete(
            system=system,
            messages=build_image_message(user, screenshot_b64),
            max_tokens=max_tokens,
            temperature=0.0,
        )
        from apex.brain._base_claude import extract_json
        return extract_json(raw)
