"""CostTracker — record every Anthropic API call's tokens + USD.

Wires
-----
``BaseClaudeClient._complete`` is the chokepoint for every model call.
A small ``record_call`` invocation at the end of that method captures:

  * model id
  * input_tokens, cache_read_input_tokens, output_tokens
  * computed USD cost using the pricing table below
  * latency_ms

The tracker is a process-level singleton. It exposes:

  * ``snapshot()``           — totals for the dashboard / tray
  * ``recent(n)``            — last N calls for the trace view
  * ``check_budget()``       — raises ``BudgetExceeded`` if over ceiling

Budget
------
``APEX_BUDGET_USD`` (default $50) — soft ceiling. When a session crosses
80% of budget we log a warning; when it crosses 100% we set the
``over_budget`` flag, which the shell + orchestrator can consult before
accepting a new job (avoid runaway loops).

Why a singleton
---------------
There is only one Anthropic billing account; aggregating across all the
sub-clients in one place is the only honest answer. Tests can call
``reset()``.

Pricing
-------
Per-million-token list prices for Anthropic models. Stored verbatim so
the source of truth is in code, not a remote dashboard. Update when
Anthropic publishes new tiers.
"""
from __future__ import annotations

import os
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Deque, Dict, List, Optional

from apex.utils.logger import get_logger


# USD per million tokens. Cache-read prices apply when Anthropic's prompt
# cache served the input — about 10% of full input price.
_PRICING: Dict[str, Dict[str, float]] = {
    "claude-opus-4-7":   {"input": 15.00, "cache_read": 1.50, "output": 75.00},
    "claude-opus-4-7[1m]": {"input": 15.00, "cache_read": 1.50, "output": 75.00},
    "claude-sonnet-4-6": {"input": 3.00,  "cache_read": 0.30, "output": 15.00},
    "claude-haiku-4-5":  {"input": 1.00,  "cache_read": 0.10, "output": 5.00},
    "claude-haiku-4-5-20251001": {"input": 1.00,  "cache_read": 0.10, "output": 5.00},
}

# Default budget if not set in env. Generous — APEX runs typically spend
# pennies, but a runaway loop could spike.
DEFAULT_BUDGET_USD = 50.0
WARN_AT_FRACTION = 0.8
HISTORY_LIMIT = 500


class BudgetExceeded(RuntimeError):
    """Raised when the soft budget ceiling is crossed."""


@dataclass
class CallRecord:
    timestamp: float
    model: str
    input_tokens: int
    cache_read_input_tokens: int
    output_tokens: int
    usd: float
    latency_ms: int
    component: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "iso": datetime.fromtimestamp(self.timestamp, tz=timezone.utc).isoformat(),
            "model": self.model,
            "input_tokens": self.input_tokens,
            "cache_read_input_tokens": self.cache_read_input_tokens,
            "output_tokens": self.output_tokens,
            "usd": round(self.usd, 6),
            "latency_ms": self.latency_ms,
            "component": self.component,
        }


@dataclass
class CostSnapshot:
    total_calls: int
    total_input_tokens: int
    total_cache_read_tokens: int
    total_output_tokens: int
    total_usd: float
    budget_usd: float
    over_budget: bool
    by_model: Dict[str, Dict[str, Any]]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_calls": self.total_calls,
            "total_input_tokens": self.total_input_tokens,
            "total_cache_read_tokens": self.total_cache_read_tokens,
            "total_output_tokens": self.total_output_tokens,
            "total_usd": round(self.total_usd, 6),
            "budget_usd": self.budget_usd,
            "over_budget": self.over_budget,
            "by_model": dict(self.by_model),
        }


class CostTracker:
    """Process-level singleton — call ``get_tracker()`` to access."""

    def __init__(self) -> None:
        self.log = get_logger("QUALITY-COST")
        self._lock = threading.Lock()
        self._history: Deque[CallRecord] = deque(maxlen=HISTORY_LIMIT)
        self._totals: Dict[str, Dict[str, Any]] = {}
        self._total_usd: float = 0.0
        self._over_budget = False
        self._warned_at_fraction = False
        self._budget = float(os.getenv("APEX_BUDGET_USD") or DEFAULT_BUDGET_USD)

    @property
    def budget_usd(self) -> float:
        return self._budget

    def reset(self) -> None:
        with self._lock:
            self._history.clear()
            self._totals.clear()
            self._total_usd = 0.0
            self._over_budget = False
            self._warned_at_fraction = False

    # ─────────────────────────────────────────────────────────────────────
    # Recording
    # ─────────────────────────────────────────────────────────────────────
    def record_call(
        self,
        *,
        model: str,
        input_tokens: int,
        output_tokens: int,
        cache_read_input_tokens: int = 0,
        latency_ms: int = 0,
        component: str = "",
    ) -> CallRecord:
        pricing = _PRICING.get(model) or _pricing_for_unknown(model)
        usd = _compute_usd(
            input_tokens=input_tokens,
            cache_read_input_tokens=cache_read_input_tokens,
            output_tokens=output_tokens,
            pricing=pricing,
        )
        record = CallRecord(
            timestamp=time.time(),
            model=model,
            input_tokens=input_tokens,
            cache_read_input_tokens=cache_read_input_tokens,
            output_tokens=output_tokens,
            usd=usd,
            latency_ms=latency_ms,
            component=component,
        )
        with self._lock:
            self._history.append(record)
            self._total_usd += usd
            bucket = self._totals.setdefault(model, {
                "calls": 0, "input_tokens": 0, "cache_read_tokens": 0,
                "output_tokens": 0, "usd": 0.0,
            })
            bucket["calls"] += 1
            bucket["input_tokens"] += input_tokens
            bucket["cache_read_tokens"] += cache_read_input_tokens
            bucket["output_tokens"] += output_tokens
            bucket["usd"] += usd

            # Budget tripwires.
            if not self._warned_at_fraction and self._total_usd >= WARN_AT_FRACTION * self._budget:
                self._warned_at_fraction = True
                self.log.warning(
                    "APEX has spent $%.2f / $%.2f (%.0f%% of budget)",
                    self._total_usd, self._budget,
                    100.0 * self._total_usd / max(self._budget, 0.01),
                )
            if not self._over_budget and self._total_usd >= self._budget:
                self._over_budget = True
                self.log.error(
                    "APEX OVER BUDGET: $%.2f >= $%.2f. New jobs may be refused.",
                    self._total_usd, self._budget,
                )
        return record

    # ─────────────────────────────────────────────────────────────────────
    # Inspection
    # ─────────────────────────────────────────────────────────────────────
    def snapshot(self) -> CostSnapshot:
        with self._lock:
            total_calls = sum(b["calls"] for b in self._totals.values())
            total_in = sum(b["input_tokens"] for b in self._totals.values())
            total_cache = sum(b["cache_read_tokens"] for b in self._totals.values())
            total_out = sum(b["output_tokens"] for b in self._totals.values())
            return CostSnapshot(
                total_calls=total_calls,
                total_input_tokens=total_in,
                total_cache_read_tokens=total_cache,
                total_output_tokens=total_out,
                total_usd=self._total_usd,
                budget_usd=self._budget,
                over_budget=self._over_budget,
                by_model={
                    m: {"calls": b["calls"], "usd": round(b["usd"], 6),
                        "input_tokens": b["input_tokens"],
                        "cache_read_tokens": b["cache_read_tokens"],
                        "output_tokens": b["output_tokens"]}
                    for m, b in self._totals.items()
                },
            )

    def recent(self, n: int = 20) -> List[Dict[str, Any]]:
        with self._lock:
            items = list(self._history)[-n:]
        return [r.to_dict() for r in items]

    def check_budget(self) -> None:
        """Raise BudgetExceeded if we've crossed the ceiling."""
        with self._lock:
            if self._over_budget:
                raise BudgetExceeded(
                    f"APEX is over the configured ${self._budget:.2f} budget "
                    f"(current spend: ${self._total_usd:.2f}). "
                    "Reset via CostTracker.reset() or raise APEX_BUDGET_USD."
                )


# ────────────────────────────────────────────────────────────────────────
# Module singleton
# ────────────────────────────────────────────────────────────────────────
_INSTANCE: Optional[CostTracker] = None
_INSTANCE_LOCK = threading.Lock()


def get_tracker() -> CostTracker:
    global _INSTANCE
    if _INSTANCE is not None:
        return _INSTANCE
    with _INSTANCE_LOCK:
        if _INSTANCE is None:
            _INSTANCE = CostTracker()
    return _INSTANCE


# ────────────────────────────────────────────────────────────────────────
# Helpers
# ────────────────────────────────────────────────────────────────────────
def _compute_usd(
    *,
    input_tokens: int,
    cache_read_input_tokens: int,
    output_tokens: int,
    pricing: Dict[str, float],
) -> float:
    return (
        input_tokens * pricing["input"]
        + cache_read_input_tokens * pricing["cache_read"]
        + output_tokens * pricing["output"]
    ) / 1_000_000.0


def _pricing_for_unknown(model: str) -> Dict[str, float]:
    """Best-effort fallback for unrecognised model ids.

    We map by family prefix so freshly-released model versions still get
    a reasonable price (close to its tier) instead of $0 which would
    silently hide cost.
    """
    name = (model or "").lower()
    if "opus" in name:
        return _PRICING["claude-opus-4-7"]
    if "sonnet" in name:
        return _PRICING["claude-sonnet-4-6"]
    if "haiku" in name:
        return _PRICING["claude-haiku-4-5"]
    # Last resort — bill at Sonnet rate so we don't pretend a call was free.
    return _PRICING["claude-sonnet-4-6"]
