"""Retrospective — what a senior crew would say after the run lands.

A real senior team holds a 90-second retro after each notable run:

  * what actually happened, in plain terms
  * what we learned that we didn't know going in
  * concrete follow-ups: bugs to dig into, flakes to babysit, tests to
    split or merge

Sonnet writes this in one pass post-run. The text is attached to
``ApexRunResult.retrospective`` so it appears in the HTML report,
on the dashboard, and in the voice briefing the user hears.

Cost: ~$0.002 per call. Latency: ~2-4s. Runs AFTER reports are written
so the user gets the run JSON paths instantly and the retro fills in a
few seconds later. The orchestrator does not block on this — if Sonnet
is slow/unreachable, the retro is empty and the rest of the run is
unaffected.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from apex.brain.claude_sonnet import ClaudeSonnetClient
from apex.models.apex_run_result import ApexRunResult
from apex.utils.logger import get_logger


@dataclass
class Retrospective:
    """Sonnet-authored post-run notes."""

    headline: str = ""                          # one-line verdict
    what_happened: str = ""                     # 1-2 sentence neutral narration
    what_we_learned: str = ""                   # 1-2 sentences of insight
    follow_ups: List[str] = field(default_factory=list)
    raw_text: str = ""                          # the full retro as one paragraph

    @property
    def empty(self) -> bool:
        return not (self.headline or self.what_happened or self.raw_text)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "headline": self.headline,
            "what_happened": self.what_happened,
            "what_we_learned": self.what_we_learned,
            "follow_ups": list(self.follow_ups),
            "raw_text": self.raw_text,
        }


_SYSTEM = """\
You are APEX's senior QA + automation crew running a 90-second retro on
a test run that just landed. Be honest, terse, and useful — like a
senior would brief their team. No marketing language, no padding.

Cover:
  1. HEADLINE — one short sentence: what's the bottom line.
  2. WHAT HAPPENED — 1-2 sentences of factual narration. Mention only
     what's significant: which step failed, which bug was filed, any
     heal that recovered the run.
  3. WHAT WE LEARNED — 1-2 sentences. Something a junior wouldn't have
     noticed. Tie it to specific evidence (a screenshot, a selector
     change, a console error) if you can.
  4. FOLLOW-UPS — 1-4 concrete actions. Each is one phrase. Examples:
     "babysit the RM tile selector — third heal this week",
     "split TC-1003: login + dashboard render are separate concerns",
     "open a ticket on the slow Save response", "no follow-ups — clean".

Output ONLY JSON:

{
  "headline": "one sentence",
  "what_happened": "one to two sentences",
  "what_we_learned": "one to two sentences",
  "follow_ups": ["action 1", "action 2"],
  "raw_text": "the full retro as one short paragraph"
}
"""


def build_retrospective(
    run_result: ApexRunResult,
    *,
    sonnet: Optional[ClaudeSonnetClient] = None,
) -> Retrospective:
    """Sonnet writes a retro from the run's evidence. Falls back to a
    text retro if Sonnet returns non-JSON (it does on ~5% of calls when
    it gets chatty). We'd rather show a text retro than show nothing.
    """
    log = get_logger("QUALITY-RETRO")
    client = sonnet or ClaudeSonnetClient()

    user = _build_user_block(run_result)
    # First try the structured JSON path.
    try:
        payload = client.complete_json(
            system=_SYSTEM, user=user,
            max_tokens=600, temperature=0.3,
            cache_system=True,
        )
        if isinstance(payload, dict) and (payload.get("headline") or payload.get("raw_text")):
            retro = Retrospective(
                headline=str(payload.get("headline") or "").strip(),
                what_happened=str(payload.get("what_happened") or "").strip(),
                what_we_learned=str(payload.get("what_we_learned") or "").strip(),
                follow_ups=[str(x) for x in (payload.get("follow_ups") or [])][:6],
                raw_text=str(payload.get("raw_text") or "").strip(),
            )
            log.info("Retrospective: %s   follow_ups=%d",
                     retro.headline[:90], len(retro.follow_ups))
            return retro
    except Exception as exc:
        log.warning("Retrospective JSON call failed (%s) — trying text fallback", exc)

    # Text fallback — ask Sonnet for plain prose. Always recoverable
    # because the response doesn't have to parse.
    try:
        prose = client.complete_text(
            system=(
                "You are APEX's senior QA + automation crew. Write a 90-second "
                "retro on the test run as ONE short paragraph (2-4 sentences). "
                "Be honest, terse, no marketing language."
            ),
            user=user,
            max_tokens=400, temperature=0.3,
        )
        prose = (prose or "").strip()
        if prose:
            headline = prose.split(".")[0][:200]
            retro = Retrospective(
                headline=headline,
                what_happened=prose,
                raw_text=prose,
            )
            log.info("Retrospective (text fallback): %s", headline[:90])
            return retro
    except Exception as exc:
        log.warning("Retrospective text fallback also failed: %s", exc)

    return Retrospective()


def _build_user_block(run_result: ApexRunResult) -> str:
    log = run_result.execution_log
    tc = run_result.test_case
    failed_steps = [s for s in log.all_steps if not s.passed]
    bugs = run_result.bugs_found

    parts = [
        f"Test case: {tc.id} — {tc.title}",
        f"Module:    {tc.module or '(unspecified)'}",
        f"Session:   {run_result.session_id}",
        f"Steps:     {run_result.passed_steps}/{run_result.total_steps} passed",
        f"Bugs:      {len(bugs)} ({len(run_result.critical_bugs)} critical)",
        f"Duration:  {run_result.duration_seconds}s",
    ]
    if log.console_errors:
        parts.append(f"Console errors: {len(log.console_errors)} (first: "
                     + str(log.console_errors[0])[:120] + ")")
    if failed_steps:
        parts.append("Failed steps:")
        for s in failed_steps[:6]:
            parts.append(
                f"  - Step {s.step_number} ({s.action}): {s.description[:80]}  "
                f"|  observation: {s.actual_result[:120]}  |  error: {s.error[:120]}"
            )
            if s.anomalies:
                parts.append(f"      anomalies: {'; '.join(str(a)[:80] for a in s.anomalies[:3])}")
    if bugs:
        parts.append("Bugs filed:")
        for b in bugs[:4]:
            parts.append(f"  - [{b.severity}] {b.title[:120]}")
    if run_result.generated_script:
        gs = run_result.generated_script
        parts.append(f"Generated Java: {gs.class_name} (confidence {gs.confidence}%, "
                     f"{len(gs.review_comments)} review comments)")
    return "\n".join(parts) + "\n\nWrite the retro."
