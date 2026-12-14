"""Claude Vision client — multimodal analysis of step screenshots.

Vision and Sonnet share the same model id; the distinction is the message
shape (image block + text block). We keep them as separate clients so callers
can be explicit about intent and so we can tune token budgets per use case.
"""
from __future__ import annotations

from typing import Any, List, Optional

from apex.brain._base_claude import BaseClaudeClient, build_image_message, extract_json
from apex.config import get_config


class ClaudeVisionClient(BaseClaudeClient):
    """Vision — APEX's eyes."""

    component = "BRAIN-VISION"

    def __init__(self, model: Optional[str] = None) -> None:
        cfg = get_config()
        super().__init__(
            model=model or cfg.model_vision,
            default_max_tokens=2048,
            default_temperature=0.2,
        )

    def analyse_screenshot(
        self,
        *,
        system: str,
        user: str,
        screenshot_b64: str,
        max_tokens: int = 2048,
    ) -> Any:
        """Send screenshot + prompt; return parsed JSON."""
        raw = self._complete(
            system=system,
            messages=build_image_message(user, screenshot_b64),
            max_tokens=max_tokens,
        )
        return extract_json(raw)

    def analyse_screenshots(
        self,
        *,
        system: str,
        user: str,
        screenshots_b64: List[str],
        max_tokens: int = 3072,
    ) -> Any:
        """Multi-image variant — useful for sequence/comparison analysis."""
        if not screenshots_b64:
            raise ValueError("analyse_screenshots requires at least one screenshot")
        content: List[dict] = []
        for img in screenshots_b64:
            content.append({
                "type": "image",
                "source": {"type": "base64", "media_type": "image/png", "data": img},
            })
        content.append({"type": "text", "text": user})
        raw = self._complete(
            system=system,
            messages=[{"role": "user", "content": content}],
            max_tokens=max_tokens,
        )
        return extract_json(raw)
