"""Pre-flight briefing — what a senior QA lead would say before a run.

Before APEX touches the browser, a senior tester would mentally walk
through:

  * what the test is meant to validate (one-line scope)
  * what's most likely to go wrong (risk areas in this module)
  * what they'll watch closely (synchronisation? data preconditions?)
  * any prior incident context worth remembering

This module asks Sonnet to write that briefing once per run, in 3–5
sentences. The result lands on the dashboard's Activity Stream AND
gets attached to ``ApexRunResult.briefing`` so the run report can
include it. The user gets a tangible sense that APEX is THINKING
before acting, not just executing.

Cost: ~$0.001 per call (one short Sonnet call, system prompt cached).
Latency: ~1.5–2.5s. Runs in the pre-flight phase so it doesn't extend
the live execution window.

The briefing is purely advisory — it does NOT block execution if Sonnet
is slow or unreachable. We swallow exceptions and return an empty
``Briefing`` so the orchestrator continues normally.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from apex.brain.claude_sonnet import ClaudeSonnetClient
from apex.models.test_case import TestCase
from apex.utils.logger import get_logger


@dataclass
class Briefing:
    """Sonnet-authored pre-flight notes."""

    scope: str = ""             # one-line summary of WHAT this test validates
    risks: List[str] = field(default_factory=list)
    watch_points: List[str] = field(default_factory=list)
    confidence: int = 0
    raw_text: str = ""          # the full conversational briefing as one paragraph

    @property
    def empty(self) -> bool:
        return not (self.scope or self.risks or self.watch_points or self.raw_text)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "scope": self.scope,
            "risks": list(self.risks),
            "watch_points": list(self.watch_points),
            "confidence": self.confidence,
            "raw_text": self.raw_text,
        }


_SYSTEM = """\
You are APEX's senior QA lead. Given a TFS test case, write a brief
pre-flight note that a senior tester would deliver to the room before
running the test. Be terse — 4-6 sentences total.

Cover, in order:
  1. SCOPE — one short sentence: what this test really validates.
  2. RISKS — 2-4 specific things most likely to break in the module
     touched (e.g. flaky search dropdowns, slow login, post-deploy data
     resets). If you don't know the module, generalise.
  3. WATCH-POINTS — 1-3 things to monitor during execution (e.g.
     "watch for the spinner after Save", "the result table refreshes
     asynchronously after the API call").

Output ONLY JSON, no prose, no fences:

{
  "scope": "one short sentence",
  "risks": ["risk 1", "risk 2"],
  "watch_points": ["watch 1"],
  "confidence": 0-100,
  "raw_text": "the briefing as one short paragraph, suitable for reading aloud"
}

Do not invent product details. If the test case description is sparse,
say so in raw_text rather than inventing risk areas.
"""


def build_briefing(
    test_case: TestCase,
    *,
    sonnet: Optional[ClaudeSonnetClient] = None,
    prior_failures: Optional[List[str]] = None,
) -> Briefing:
    """Ask Sonnet for a brief. Returns an empty Briefing on any failure."""
    log = get_logger("QUALITY-BRIEFING")
    client = sonnet or ClaudeSonnetClient()

    prior_block = ""
    if prior_failures:
        prior_block = "\n\nRecent failure context:\n" + "\n".join(
            f"- {p}" for p in prior_failures[:5]
        )

    user = (
        f"Test case under consideration:\n"
        f"  id:      {test_case.id}\n"
        f"  title:   {test_case.title}\n"
        f"  module:  {test_case.module or '(unspecified)'}\n"
        f"  description: {test_case.description or '(none)'}\n"
        f"  steps ({len(test_case.steps)}):\n"
        + "\n".join(f"    {i+1}. {s.action}" for i, s in enumerate(test_case.steps[:10]))
        + prior_block
        + "\n\nWrite the pre-flight briefing."
    )

    try:
        payload = client.complete_json(
            system=_SYSTEM, user=user,
            max_tokens=500, temperature=0.3,
            cache_system=True,
        )
    except Exception as exc:
        log.warning("Pre-flight briefing call failed: %s", exc)
        return Briefing()

    if not isinstance(payload, dict):
        return Briefing()

    brief = Briefing(
        scope=str(payload.get("scope") or "").strip(),
        risks=[str(x) for x in (payload.get("risks") or [])][:5],
        watch_points=[str(x) for x in (payload.get("watch_points") or [])][:5],
        confidence=int(payload.get("confidence") or 60),
        raw_text=str(payload.get("raw_text") or "").strip(),
    )
    log.info(
        "Pre-flight briefing: %s   risks=%d watch=%d",
        brief.scope[:80], len(brief.risks), len(brief.watch_points),
    )
    return brief
