"""Scenario intent — what the TC is actually trying to prove.

A test case isn't a list of mechanical steps. It's a scenario that
proves a functional outcome. Step pass/fail is plumbing; the real
verdict is "did APEX prove the functionality the TC was written to
demonstrate?".

Without this layer APEX would happily report "3/3 steps passed" on a
trimmed assertion-only fixture even though the actual feature was
never exercised. That's a misleading green. Senior engineers don't
ship misleading greens.

This module gives every TC a structured intent:

  * ``headline`` — one short sentence: what the TC proves
  * ``success_criterion`` — the SINGLE observable condition that, when
    true after execution, means the test really passed
  * ``must_verify`` — concrete things that have to be confirmed for
    the test to count as truly green (NOT just "all steps passed")
  * ``linchpin_step`` — the index of the step that, if it fails,
    cannot be compensated by later assertions

The orchestrator stores this on the run. The retrospective evaluates
the actual run against the success_criterion + must_verify list to
produce a HONEST functional outcome ("achieved" | "partial" | "failed")
that's independent of step-level pass/fail bookkeeping.

Cost: ~$0.001 per TC (one short Sonnet call). Cached on the run object
so subsequent stages (retro, codegen narrative) reuse it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from apex.brain.claude_sonnet import ClaudeSonnetClient
from apex.models.test_case import TestCase
from apex.utils.logger import get_logger


@dataclass
class ScenarioIntent:
    headline: str = ""
    success_criterion: str = ""
    must_verify: List[str] = field(default_factory=list)
    linchpin_step: int = 0
    raw_text: str = ""

    @property
    def empty(self) -> bool:
        return not (self.headline or self.success_criterion or self.must_verify)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "headline": self.headline,
            "success_criterion": self.success_criterion,
            "must_verify": list(self.must_verify),
            "linchpin_step": self.linchpin_step,
            "raw_text": self.raw_text,
        }


_SYSTEM = """\
You are APEX's scenario intent extractor. A test case is a SCENARIO
that proves a functional outcome — not just a list of mechanical
steps. Read the TC and tell us what it's actually trying to prove.

Return ONLY JSON, this exact shape:

{
  "headline": "one short sentence: what this TC proves about the product",
  "success_criterion": "the SINGLE observable condition that means this test really passed",
  "must_verify": ["concrete observable item 1", "item 2", ...],
  "linchpin_step": <1-based step number whose failure cannot be papered over by later steps>,
  "raw_text": "the same intent as one short conversational paragraph for humans"
}

Rules:
  * The headline must focus on FUNCTIONALITY, not mechanics. Good:
    "Combined Forecast feature can be enabled per property and the toggle
    persists." Bad: "User clicks the Combined Forecast switch."
  * ``success_criterion`` is what would be checked at the end of a real
    QA review to consider the test green. It's a SINGLE sentence.
  * ``must_verify`` lists 2-5 concrete observable conditions. Each
    should be checkable from the post-run evidence (screenshots, DOM,
    DB query, log line).
  * ``linchpin_step`` is the step where the test really happens — the
    one where the feature under test gets EXERCISED. Verification
    steps after the linchpin can fail and still indicate "the action
    happened but verification was incomplete"; failures BEFORE the
    linchpin mean the test never got a real chance to run.
"""


def derive_scenario_intent(
    test_case: TestCase,
    *,
    sonnet: Optional[ClaudeSonnetClient] = None,
) -> ScenarioIntent:
    """One Sonnet call → structured scenario intent for a TC.

    Returns an empty intent on failure — callers should check ``.empty``.
    """
    log = get_logger("QUALITY-SCENARIO")
    client = sonnet or ClaudeSonnetClient()

    user = (
        f"Test case: {test_case.id} — {test_case.title}\n"
        f"Module:    {test_case.module or '(unspecified)'}\n"
        f"Description: {test_case.description or '(none)'}\n"
        f"Steps ({len(test_case.steps)}):\n"
        + "\n".join(
            f"  {i+1}. {s.action}\n     (expected: {s.expected_result})"
            for i, s in enumerate(test_case.steps[:15])
        )
        + "\n\nExtract the scenario intent."
    )

    try:
        payload = client.complete_json(
            system=_SYSTEM, user=user, max_tokens=600, temperature=0.2,
            cache_system=True,
        )
    except Exception as exc:
        log.warning("Scenario intent extraction failed: %s", exc)
        return ScenarioIntent()

    if not isinstance(payload, dict):
        return ScenarioIntent()

    intent = ScenarioIntent(
        headline=str(payload.get("headline") or "").strip(),
        success_criterion=str(payload.get("success_criterion") or "").strip(),
        must_verify=[str(x).strip() for x in (payload.get("must_verify") or [])][:6],
        linchpin_step=int(payload.get("linchpin_step") or 0),
        raw_text=str(payload.get("raw_text") or "").strip(),
    )
    log.info("Scenario intent: %s   linchpin=step %d  must_verify=%d",
             intent.headline[:80], intent.linchpin_step, len(intent.must_verify))
    return intent


# ────────────────────────────────────────────────────────────────────────
# Functional outcome evaluator — used by the retrospective
# ────────────────────────────────────────────────────────────────────────
@dataclass
class FunctionalOutcome:
    """Did the scenario actually achieve what it set out to prove?"""

    verdict: str             # 'achieved' | 'partial' | 'failed' | 'unknown'
    reasoning: str           # one-paragraph explanation
    linchpin_passed: Optional[bool] = None
    verified_items: List[str] = field(default_factory=list)
    unverified_items: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "verdict": self.verdict,
            "reasoning": self.reasoning,
            "linchpin_passed": self.linchpin_passed,
            "verified_items": list(self.verified_items),
            "unverified_items": list(self.unverified_items),
        }


_OUTCOME_SYSTEM = """\
You are APEX's functional-outcome evaluator. You judge whether a test
RUN actually achieved its scenario's success criterion — independent
of how many individual steps passed.

Bad: "3/3 steps passed → green". The 3 steps may have only verified
the login page exists. The scenario was 'enable Combined Forecast and
verify the toggle persists' — none of which was actually exercised.

Read the scenario intent, the per-step results, and decide:
  - 'achieved': the success_criterion is observably true after the run
  - 'partial':  the feature was exercised but verification was incomplete
  - 'failed':   the scenario's linchpin step did not actually execute
                OR the success_criterion is observably NOT met
  - 'unknown':  evidence is insufficient to decide

Return ONLY JSON:

{
  "verdict": "achieved|partial|failed|unknown",
  "reasoning": "one paragraph explaining the verdict in plain English",
  "linchpin_passed": true|false|null,
  "verified_items": ["item from must_verify that was confirmed", ...],
  "unverified_items": ["item from must_verify that was NOT confirmed", ...]
}
"""


def evaluate_functional_outcome(
    *,
    scenario_intent: ScenarioIntent,
    step_results: List[Dict[str, Any]],
    sonnet: Optional[ClaudeSonnetClient] = None,
) -> FunctionalOutcome:
    """Sonnet judges whether the scenario was actually proven by the run."""
    log = get_logger("QUALITY-SCENARIO")
    if scenario_intent.empty:
        return FunctionalOutcome(
            verdict="unknown",
            reasoning="No scenario intent was derived for this TC; cannot evaluate "
                      "functional outcome beyond step-level pass/fail.",
        )

    client = sonnet or ClaudeSonnetClient()
    user = (
        f"Scenario headline: {scenario_intent.headline}\n"
        f"Success criterion: {scenario_intent.success_criterion}\n"
        f"Linchpin step #:   {scenario_intent.linchpin_step}\n"
        f"Must verify:\n"
        + "\n".join(f"  • {item}" for item in scenario_intent.must_verify)
        + "\n\nStep-by-step run evidence:\n"
        + "\n".join(
            f"  Step {sr.get('step_number', '?')} "
            f"[{'PASS' if sr.get('passed') else 'FAIL'}] "
            f"{str(sr.get('description', ''))[:100]}\n"
            f"     observed: {str(sr.get('actual_result',''))[:200]}\n"
            + (f"     error:    {str(sr.get('error',''))[:200]}\n" if sr.get('error') else "")
            for sr in step_results[:12]
        )
        + "\n\nEvaluate the functional outcome."
    )

    try:
        payload = client.complete_json(
            system=_OUTCOME_SYSTEM, user=user, max_tokens=500, temperature=0.2,
            cache_system=True,
        )
    except Exception as exc:
        log.warning("Functional outcome evaluation failed: %s", exc)
        return FunctionalOutcome(
            verdict="unknown",
            reasoning=f"Evaluator failed: {exc.__class__.__name__}",
        )

    if not isinstance(payload, dict):
        return FunctionalOutcome(
            verdict="unknown",
            reasoning="Evaluator returned non-dict",
        )

    verdict = str(payload.get("verdict") or "unknown").lower()
    if verdict not in {"achieved", "partial", "failed", "unknown"}:
        verdict = "unknown"

    outcome = FunctionalOutcome(
        verdict=verdict,
        reasoning=str(payload.get("reasoning") or "").strip(),
        linchpin_passed=payload.get("linchpin_passed"),
        verified_items=[str(x) for x in (payload.get("verified_items") or [])][:6],
        unverified_items=[str(x) for x in (payload.get("unverified_items") or [])][:6],
    )
    log.info("Functional outcome: %s — %s", outcome.verdict, outcome.reasoning[:120])
    return outcome
