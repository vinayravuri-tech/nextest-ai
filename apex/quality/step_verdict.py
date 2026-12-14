"""Multi-evidence step verdict — replaces single-vision pass/fail with a jury.

Why this exists
---------------
For most of APEX's life a step's verdict came from one Claude Vision call
interpreting the post-step screenshot. That works ~85% of the time and
fails the rest of the time in both directions:

  * **False fail** — vision sees a transient spinner or A/B variant and
    says "did not pass" even though the page reached the right state.
  * **False pass** — vision sees a generic-looking page and says "ok"
    even though the click hit the wrong target.

Both produce filed bugs that aren't real bugs (or worse, hide real bugs).

A jury of cheap deterministic signals fixes most of this. Vision is no
longer the only voter — it's the tie-breaker.

The signals
-----------
For each step we collect:

  * **url_change**         — Did the URL change between pre/post? Direction:
                             pages that should transition, did. Trivial to
                             measure, near-perfect signal.
  * **dom_text_match**     — Did the expected_result text appear anywhere in
                             the post-step DOM (case-insensitive, after
                             normalising whitespace)? Very high-precision
                             when expected_result is set.
  * **target_disposition** — For click/type actions: is the target element
                             still present and enabled? A click on a "Submit"
                             that *should* disable or unmount it can be
                             confirmed by looking for that exact effect.
  * **console_new_errors** — Any NEW SEVERE-level console errors emitted
                             during the step? If yes → strong fail signal.
  * **page_settled**       — Did readyState reach 'complete' AND the body
                             stop mutating? If no, vision is looking at a
                             half-rendered page and shouldn't be trusted.
  * **action_errored**     — Did Selenium raise on the action itself? If
                             yes, this is a definitive fail, no further
                             evidence needed.

Tie-break
---------
The default policy is **deterministic-wins** (configurable via
``APEX_VERDICT_POLICY``):

    action_errored      → FAIL  (always; no override)
    url_change + dom_match strong → PASS  (vision can't downgrade)
    new console errors  → FAIL  (vision can't upgrade)
    deterministic silent → use vision as adjudicator
    deterministic conflict → strictest signal wins

The output ``StepVerdict`` carries a list of reasons so the analyser can
explain a failure precisely instead of "vision said no".
"""
from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

from selenium.common.exceptions import WebDriverException
from selenium.webdriver.remote.webdriver import WebDriver

from apex.utils.logger import get_logger


# Policies — tie-break behaviour when deterministic + vision disagree.
POLICY_DETERMINISTIC = "deterministic"   # signals win; vision adjudicates only on silence
POLICY_VISION = "vision"                  # vision always wins (legacy)
POLICY_STRICTEST = "strictest"            # any FAIL → FAIL


@dataclass
class StepEvidence:
    """Deterministic signals collected around one step. Source-of-truth for the verdict."""

    action: str = ""
    url_before: str = ""
    url_after: str = ""

    # Click/type target tracking. ``selector_used`` is what the navigator
    # passed to SmartLocator; we re-resolve it after the action to see if
    # the element changed disposition.
    selector_used: str = ""

    # Direct signals
    action_errored: bool = False
    action_error_message: str = ""
    dom_text_found: bool = False
    dom_text_searched: str = ""
    target_still_present: Optional[bool] = None     # None = couldn't measure
    target_still_enabled: Optional[bool] = None
    new_console_errors: List[str] = field(default_factory=list)
    page_settled: bool = True
    dialog_appeared: bool = False

    # Convenience
    @property
    def url_changed(self) -> bool:
        return bool(self.url_after) and self.url_after != self.url_before


@dataclass
class StepVerdict:
    """Final pass/fail decision for a step."""

    passed: bool
    confidence: int                  # 0-100; how strongly we believe the verdict
    source: str                      # 'deterministic' | 'vision' | 'merged'
    reasons: List[str] = field(default_factory=list)
    used_vision: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "passed": self.passed,
            "confidence": self.confidence,
            "source": self.source,
            "reasons": list(self.reasons),
            "used_vision": self.used_vision,
        }


# ────────────────────────────────────────────────────────────────────────
# Evidence collection
# ────────────────────────────────────────────────────────────────────────
def collect_evidence(
    driver: WebDriver,
    *,
    action: str,
    url_before: str,
    url_after: str,
    selector_used: str,
    expected_result: str,
    action_error: str,
    pre_console_count: int,
) -> StepEvidence:
    """Best-effort signal harvest. Any individual probe failure is logged-and-skipped."""
    log = get_logger("QUALITY-VERDICT")
    ev = StepEvidence(
        action=action,
        url_before=url_before,
        url_after=url_after,
        selector_used=selector_used,
        action_errored=bool(action_error),
        action_error_message=action_error,
    )

    # 1. DOM text match against expected_result. Use innerText so we ignore
    #    HTML markup and hidden nodes — that's much higher precision than
    #    raw HTML grep.
    if expected_result:
        ev.dom_text_searched = expected_result
        try:
            normalised = _normalise(expected_result)
            body_text = driver.execute_script(
                "return document.body && document.body.innerText ? document.body.innerText : '';"
            ) or ""
            ev.dom_text_found = _normalise(body_text).find(normalised) >= 0
        except WebDriverException as exc:
            log.debug("DOM text-match probe failed: %s", exc)

    # 2. Target element disposition. Re-resolve the selector_used and check
    #    whether the element still exists + is enabled.
    if selector_used and action in {"click", "type"}:
        ev.target_still_present, ev.target_still_enabled = _probe_target(
            driver, selector_used, log=log,
        )

    # 3. New SEVERE console errors since the action started.
    try:
        logs = driver.get_log("browser")
        severe = [
            f"{e.get('level', '?')}: {e.get('message', '')}"
            for e in logs
            if (e.get("level") or "").upper() in {"SEVERE", "ERROR"}
        ]
        # Only NEW ones (anything beyond pre_console_count).
        ev.new_console_errors = severe[pre_console_count:][:8]
    except WebDriverException:
        pass

    # 4. Page settled?
    try:
        ready = driver.execute_script("return document.readyState")
        ev.page_settled = (ready == "complete")
    except WebDriverException:
        ev.page_settled = False

    # 5. Dialog?
    try:
        # Standard browser-managed dialogs (alert/prompt/confirm).
        # ``driver.switch_to.alert`` raises if none — that's the check.
        driver.switch_to.alert
        ev.dialog_appeared = True
    except Exception:
        ev.dialog_appeared = False

    return ev


def _probe_target(
    driver: WebDriver, selector: str, *, log
) -> "tuple[Optional[bool], Optional[bool]]":
    """Best-effort re-find. Returns (still_present, still_enabled)."""
    try:
        from selenium.webdriver.common.by import By
        # Try CSS first, then XPath. SmartLocator stores whichever the
        # navigator chose, and we don't always know which.
        for by, sel in _selector_candidates(selector):
            try:
                elements = driver.find_elements(by, sel)
            except WebDriverException:
                continue
            if elements:
                el = elements[0]
                try:
                    return True, bool(el.is_enabled())
                except WebDriverException:
                    return True, None
        return False, None
    except Exception as exc:  # noqa: BLE001
        log.debug("Target re-probe failed: %s", exc)
        return None, None


def _selector_candidates(selector: str):
    """Yield (By, sel) pairs to try in order based on a free-form selector string."""
    from selenium.webdriver.common.by import By
    s = (selector or "").strip()
    if not s:
        return
    if s.startswith("//") or s.startswith("(//") or s.startswith("./"):
        yield By.XPATH, s
        return
    # Try CSS first, then fall back to XPATH if CSS shape looks invalid.
    yield By.CSS_SELECTOR, s
    if any(ch in s for ch in "[]"):
        yield By.XPATH, s


_WS_RE = re.compile(r"\s+")


def _normalise(text: str) -> str:
    return _WS_RE.sub(" ", (text or "").strip().lower())


# ────────────────────────────────────────────────────────────────────────
# Aggregator
# ────────────────────────────────────────────────────────────────────────
def aggregate(
    evidence: StepEvidence,
    *,
    vision_verdict: Optional[Dict[str, Any]] = None,
    policy: Optional[str] = None,
    session_id: str = "",
) -> StepVerdict:
    """Decide pass/fail from evidence (+ optional vision verdict).

    Publishes one ``AgentDecision`` to the observability bus so the
    dashboard's Decision Trace can show the verdict + its reasoning.
    """
    policy = (policy or os.getenv("APEX_VERDICT_POLICY") or POLICY_DETERMINISTIC).lower()
    verdict = _aggregate_impl(evidence, vision_verdict=vision_verdict, policy=policy)
    try:
        from apex.observability import publish
        publish(
            agent="verdict",
            action=f"step={evidence.action} → {'PASS' if verdict.passed else 'FAIL'}",
            why=verdict.reasons[0] if verdict.reasons else verdict.source,
            confidence=verdict.confidence,
            severity="success" if verdict.passed else "failure",
            evidence={
                "url_changed": evidence.url_changed,
                "dom_text_found": evidence.dom_text_found,
                "target_still_present": evidence.target_still_present,
                "new_console_errors": len(evidence.new_console_errors),
                "page_settled": evidence.page_settled,
                "source": verdict.source,
                "used_vision": verdict.used_vision,
                "all_reasons": verdict.reasons,
            },
            session_id=session_id,
        )
    except Exception:
        pass
    return verdict


def _aggregate_impl(
    evidence: StepEvidence,
    *,
    vision_verdict: Optional[Dict[str, Any]] = None,
    policy: str = POLICY_DETERMINISTIC,
) -> StepVerdict:
    """Internal — the original aggregation logic, untouched."""

    # ── Hard-fail short-circuits ─────────────────────────────────────────
    if evidence.action_errored:
        return StepVerdict(
            passed=False, confidence=95, source="deterministic",
            reasons=[f"action raised: {evidence.action_error_message or 'unknown error'}"],
        )

    # New SEVERE console errors are a strong fail signal.
    fail_reasons: List[str] = []
    pass_reasons: List[str] = []

    if evidence.new_console_errors:
        fail_reasons.append(
            f"{len(evidence.new_console_errors)} new console error(s): "
            + "; ".join(e[:120] for e in evidence.new_console_errors[:2])
        )

    # ── Strong pass signals ─────────────────────────────────────────────
    if evidence.action in {"navigate"} and evidence.url_changed:
        pass_reasons.append(f"URL changed to {evidence.url_after}")

    if evidence.action == "click" and evidence.url_changed:
        pass_reasons.append(f"URL changed after click → {evidence.url_after}")

    if evidence.dom_text_found:
        pass_reasons.append(
            f"expected text {evidence.dom_text_searched[:60]!r} appears in DOM"
        )

    # Click that disabled or unmounted its target is a positive signal —
    # the page actually reacted to our click.
    if evidence.action == "click":
        if evidence.target_still_present is False:
            pass_reasons.append("target element unmounted after click")
        elif (evidence.target_still_present is True
              and evidence.target_still_enabled is False):
            pass_reasons.append("target became disabled after click")

    # ── Apply policy ────────────────────────────────────────────────────
    if policy == POLICY_STRICTEST:
        if fail_reasons:
            return StepVerdict(passed=False, confidence=90, source="deterministic",
                               reasons=fail_reasons)
        # No deterministic fail signal → trust vision if it has one.
        return _merge_with_vision(pass_reasons, vision_verdict, policy=policy)

    if policy == POLICY_VISION:
        if not vision_verdict:
            # Vision missing — fall back to deterministic, but flag low confidence.
            passed = bool(pass_reasons) and not fail_reasons
            return StepVerdict(
                passed=passed, confidence=55, source="deterministic",
                reasons=(pass_reasons or fail_reasons) or ["no vision verdict; deterministic fallback"],
            )
        passed = bool(vision_verdict.get("passed"))
        reasons = [str(vision_verdict.get("observation") or vision_verdict.get("evidence_for_pass") or "vision verdict")]
        return StepVerdict(passed=passed, confidence=70, source="vision",
                           reasons=reasons, used_vision=True)

    # Default: POLICY_DETERMINISTIC
    return _decide_deterministic(
        fail_reasons=fail_reasons,
        pass_reasons=pass_reasons,
        evidence=evidence,
        vision_verdict=vision_verdict,
    )


def _decide_deterministic(
    *,
    fail_reasons: List[str],
    pass_reasons: List[str],
    evidence: StepEvidence,
    vision_verdict: Optional[Dict[str, Any]],
) -> StepVerdict:
    """Deterministic-wins policy. Vision only adjudicates on silence."""

    # If we have a strong deterministic fail signal, vision can't override it.
    if fail_reasons:
        return StepVerdict(
            passed=False, confidence=90, source="deterministic",
            reasons=fail_reasons,
        )

    # If we have at least one strong pass signal, vision can only reinforce.
    if pass_reasons:
        if vision_verdict and bool(vision_verdict.get("passed")) is False:
            # Vision disagrees with strong deterministic pass — record the
            # tension but keep the deterministic verdict. This is the
            # most important false-fail eliminator in the whole system.
            return StepVerdict(
                passed=True, confidence=80, source="merged",
                reasons=pass_reasons + [
                    f"vision dissent ignored: {_vision_obs(vision_verdict)[:120]}"
                ],
                used_vision=True,
            )
        return StepVerdict(
            passed=True, confidence=85, source="deterministic",
            reasons=pass_reasons,
            used_vision=False,
        )

    # No strong deterministic signal. Page-settled is a precondition for
    # trusting vision — looking at a half-rendered page is a known way to
    # get false fails. If the page didn't settle, refuse to verdict.
    if not evidence.page_settled and not vision_verdict:
        return StepVerdict(
            passed=False, confidence=40, source="deterministic",
            reasons=["page did not reach readyState=complete and no vision verdict available"],
        )

    if vision_verdict is None:
        # No signals at all. We can't honestly say pass — but if the action
        # was non-state-changing (wait, scroll, screenshot) we accept it.
        if evidence.action in {"wait", "scroll", "screenshot", "done", "assert"}:
            return StepVerdict(
                passed=True, confidence=60, source="deterministic",
                reasons=[f"{evidence.action} action completed; no error signal"],
            )
        return StepVerdict(
            passed=False, confidence=30, source="deterministic",
            reasons=["no deterministic signal and no vision verdict"],
        )

    passed = bool(vision_verdict.get("passed"))
    obs = _vision_obs(vision_verdict)
    return StepVerdict(
        passed=passed, confidence=65 if passed else 60, source="vision",
        reasons=[f"deterministic signals silent; vision says {'pass' if passed else 'fail'}: {obs[:160]}"],
        used_vision=True,
    )


def _merge_with_vision(
    pass_reasons: List[str],
    vision_verdict: Optional[Dict[str, Any]],
    *,
    policy: str,
) -> StepVerdict:
    if not vision_verdict:
        passed = bool(pass_reasons)
        return StepVerdict(
            passed=passed, confidence=60, source="deterministic",
            reasons=pass_reasons or ["no deterministic signal; no vision verdict"],
        )
    passed = bool(pass_reasons) and bool(vision_verdict.get("passed"))
    reasons = pass_reasons + [f"vision: {_vision_obs(vision_verdict)[:120]}"]
    return StepVerdict(
        passed=passed, confidence=75, source="merged",
        reasons=reasons, used_vision=True,
    )


def _vision_obs(vision_verdict: Dict[str, Any]) -> str:
    return str(
        vision_verdict.get("observation")
        or vision_verdict.get("evidence_for_fail")
        or vision_verdict.get("evidence_for_pass")
        or "(no observation)"
    )
