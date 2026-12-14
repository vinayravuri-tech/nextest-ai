"""APEX observability — surface APEX's reasoning, not just its logs.

Logs answer "what happened?". The event bus here answers "WHY did APEX
do what it did?". Every meaningful agent decision (a verdict, a heal, a
selector pick, an intent classification, a code-gen choice) publishes
one structured event that downstream surfaces — the dashboard's
Decision Trace, the run report, the voice retro — can render.

Public API: ``publish(event)``, ``recent(n)``, ``subscribe(callback)``,
``capability_manifest()``.
"""
from apex.observability.event_bus import (
    AgentDecision,
    capability_manifest,
    get_bus,
    publish,
    recent,
    subscribe,
)

__all__ = [
    "AgentDecision",
    "capability_manifest",
    "get_bus",
    "publish",
    "recent",
    "subscribe",
]
