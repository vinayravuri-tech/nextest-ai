"""Shared base for the three audience-specific report writers.

Subclasses configure: the Sonnet system prompt, the user-message builder,
and a sensible token budget. The base class handles the actual call,
trimming the response, and a graceful fallback when Sonnet errors so a
half-built report doesn't crash the whole run.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, Optional

from apex.brain.claude_sonnet import ClaudeSonnetClient
from apex.utils.logger import get_logger


class BaseReportWriter(ABC):
    """Abstract writer; subclasses provide audience-specific prompt + fallback."""

    component: str = "REPORTER"
    max_tokens: int = 1500
    temperature: float = 0.3

    def __init__(self, *, sonnet: Optional[ClaudeSonnetClient] = None):
        self.sonnet = sonnet or ClaudeSonnetClient()
        self.log = get_logger(self.component)

    @property
    @abstractmethod
    def system_prompt(self) -> str: ...

    @abstractmethod
    def build_user(self, run_dict: Dict[str, Any]) -> str: ...

    @abstractmethod
    def fallback(self, run_dict: Dict[str, Any]) -> str: ...

    def write(self, run_dict: Dict[str, Any]) -> str:
        try:
            text = self.sonnet.reason(
                system=self.system_prompt,
                user=self.build_user(run_dict),
                max_tokens=self.max_tokens,
                temperature=self.temperature,
            )
            return text.strip()
        except Exception as exc:
            self.log.error("Report generation errored, using fallback: %s", exc)
            return self.fallback(run_dict).strip()
