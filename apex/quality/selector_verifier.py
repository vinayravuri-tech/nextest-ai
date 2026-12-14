"""SelectorVerifier — confirm a navigator selector is unique + interactable.

Why this exists
---------------
The navigator decides selectors from a screenshot + Haiku's reasoning.
Two failure modes are common:

  * **Hallucinated selector**   — the CSS/XPath simply doesn't match
    anything on the page. Currently SmartLocator only learns this when
    Selenium raises mid-action, after we've already burned a screenshot
    cycle.
  * **Ambiguous selector**      — the CSS matches 3, 5, 12 elements.
    Selenium's ``find_element`` returns the FIRST one in document order,
    which is often not the one the user meant. The user only sees that
    the test "clicked the wrong thing" with no warning that there was
    ambiguity.

The verifier runs BEFORE the action and either:
  1. confirms exactly one interactable match → returns ok=True, the action proceeds, OR
  2. counts matches and reports the ambiguity → caller asks Sonnet to
     disambiguate against the actual DOM (not just the screenshot), OR
  3. reports zero matches → caller asks the SmartLocator to re-resolve
     via the description instead of the brittle selector.

Cost
----
Verification is a single ``find_elements`` call (~5ms) plus a single
``is_displayed``/``is_enabled`` pair per match. Negligible. Disambiguation
is one Sonnet call (~1-2s) — fired ONLY on ambiguity, ~5% of clicks in
practice.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from selenium.common.exceptions import WebDriverException
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement

from apex.brain.claude_sonnet import ClaudeSonnetClient
from apex.utils.logger import get_logger


# Ambiguity threshold — clicks against more than this many matches are
# treated as definitely ambiguous, even if Sonnet would otherwise pick.
MAX_REASONABLE_MATCHES = 12


@dataclass
class SelectorVerdict:
    """Verdict on a single (css|xpath, description) pair."""

    ok: bool                                  # exactly 1 interactable match
    total_matches: int = 0
    visible_matches: int = 0
    interactable_matches: int = 0
    reason: str = ""
    chosen_index: Optional[int] = None        # index of the match Selenium would click
    candidates: List[Dict[str, Any]] = field(default_factory=list)  # short DOM snippets per match

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "total_matches": self.total_matches,
            "visible_matches": self.visible_matches,
            "interactable_matches": self.interactable_matches,
            "reason": self.reason,
            "chosen_index": self.chosen_index,
            "candidates": list(self.candidates),
        }


class SelectorVerifier:
    """Pre-flight verifier with optional Sonnet-based disambiguation."""

    def __init__(self, *, sonnet: Optional[ClaudeSonnetClient] = None) -> None:
        self.sonnet = sonnet  # injected; lazy if None
        self.log = get_logger("QUALITY-SELECTOR")

    # ─────────────────────────────────────────────────────────────────────
    # Public API
    # ─────────────────────────────────────────────────────────────────────
    def verify(
        self,
        driver: WebDriver,
        *,
        css: str,
        xpath: str,
        description: str,
    ) -> SelectorVerdict:
        """Count matches and decide if the selector is safe to use."""
        candidates_by, candidates_sel = self._pick_strategy(css, xpath)
        if not candidates_sel:
            return SelectorVerdict(ok=False, reason="no css or xpath supplied")

        try:
            elements = driver.find_elements(candidates_by, candidates_sel)
        except WebDriverException as exc:
            return SelectorVerdict(
                ok=False, reason=f"selector raised: {exc.__class__.__name__}",
            )

        total = len(elements)
        if total == 0:
            return SelectorVerdict(
                ok=False, total_matches=0,
                reason=f"no elements match {candidates_sel!r}",
            )

        visible = [e for e in elements if _safe_displayed(e)]
        interactable = [e for e in visible if _safe_enabled(e)]

        verdict = SelectorVerdict(
            ok=False,
            total_matches=total,
            visible_matches=len(visible),
            interactable_matches=len(interactable),
            candidates=[_describe(e, i) for i, e in enumerate(elements[:MAX_REASONABLE_MATCHES])],
        )

        if len(interactable) == 1:
            verdict.ok = True
            verdict.chosen_index = elements.index(interactable[0])
            verdict.reason = "exactly one interactable match"
            _publish_selector_decision(verdict, description=description)
            return verdict

        if len(interactable) == 0:
            verdict.reason = (
                f"{total} match(es) but none are interactable "
                f"(visible={len(visible)}, enabled-and-visible={len(interactable)})"
            )
            _publish_selector_decision(verdict, description=description)
            return verdict

        # >1 interactable matches — definitely ambiguous.
        verdict.reason = (
            f"{len(interactable)} interactable element(s) match — "
            f"caller should disambiguate before acting"
        )
        _publish_selector_decision(verdict, description=description)
        return verdict

    def disambiguate(
        self,
        *,
        description: str,
        step_intent: str,
        candidates: List[Dict[str, Any]],
    ) -> Optional[int]:
        """Ask Sonnet to pick the right candidate. Returns the chosen index, or None.

        Cheaper + more reliable than asking Vision again — we give Sonnet
        the actual DOM snippets so it has the real evidence to decide,
        not a screenshot it has to interpret.
        """
        if not candidates:
            return None
        client = self.sonnet or ClaudeSonnetClient()

        # Keep the prompt compact — only the fields a human would look at.
        labelled = [
            {
                "index": i,
                "tag": c.get("tag", ""),
                "text": _trim(c.get("text", ""), 120),
                "id": c.get("id", ""),
                "class": _trim(c.get("class", ""), 80),
                "data_testid": c.get("data_testid", ""),
                "aria_label": c.get("aria_label", ""),
            }
            for i, c in enumerate(candidates)
        ]
        user = (
            "Pick the candidate that best matches the description below.\n\n"
            f"Description: {description}\n"
            f"Step intent: {step_intent}\n\n"
            f"Candidates (JSON list):\n{json.dumps(labelled, indent=2)}\n\n"
            "Return ONLY a JSON object: {\"chosen_index\": <int>, \"confidence\": <0-100>, "
            "\"reason\": \"why this candidate\"}"
        )
        system = (
            "You are APEX's disambiguator. You pick which DOM candidate best matches "
            "a description. Prefer candidates with explicit ids, data-testid, or aria-label "
            "over those with only positional or class hints. Return only valid JSON."
        )

        try:
            response = client.reason_json(system=system, user=user)
        except Exception as exc:
            self.log.warning("Disambiguation call failed: %s", exc)
            return None

        try:
            idx = int(response.get("chosen_index"))
            confidence = int(response.get("confidence") or 0)
        except (TypeError, ValueError):
            self.log.warning("Disambiguator returned non-int chosen_index: %r", response)
            return None
        if confidence < 50:
            self.log.info(
                "Disambiguator confidence too low (%d%%); skipping override. reason=%s",
                confidence, response.get("reason"),
            )
            return None
        if idx < 0 or idx >= len(candidates):
            self.log.warning("Disambiguator chose out-of-range index %d", idx)
            return None
        self.log.info(
            "Disambiguator picked candidate %d (%d%% confidence): %s",
            idx, confidence, _trim(str(response.get("reason", "")), 100),
        )
        return idx

    # ─────────────────────────────────────────────────────────────────────
    # Internals
    # ─────────────────────────────────────────────────────────────────────
    @staticmethod
    def _pick_strategy(css: str, xpath: str) -> "tuple[Any, str]":
        if xpath:
            return By.XPATH, xpath
        if css:
            return By.CSS_SELECTOR, css
        return By.CSS_SELECTOR, ""


# ────────────────────────────────────────────────────────────────────────
# Element introspection helpers
# ────────────────────────────────────────────────────────────────────────
def _safe_displayed(el: WebElement) -> bool:
    try:
        return bool(el.is_displayed())
    except WebDriverException:
        return False


def _safe_enabled(el: WebElement) -> bool:
    try:
        return bool(el.is_enabled())
    except WebDriverException:
        return False


def _describe(el: WebElement, index: int) -> Dict[str, Any]:
    """Compact element description for the disambiguation prompt + audit logs."""
    out: Dict[str, Any] = {"index": index}
    try:
        out["tag"] = el.tag_name or ""
    except WebDriverException:
        out["tag"] = ""
    for attr in ("id", "class", "data-testid", "aria-label", "href", "name", "type"):
        try:
            val = el.get_attribute(attr) or ""
        except WebDriverException:
            val = ""
        if val:
            out[attr.replace("-", "_")] = _trim(val, 120)
    try:
        out["text"] = _trim(el.text or "", 200)
    except WebDriverException:
        pass
    return out


def _trim(text: str, n: int) -> str:
    text = (text or "").replace("\n", " ").strip()
    return text if len(text) <= n else text[: n - 1] + "..."


def _publish_selector_decision(verdict: SelectorVerdict, *, description: str) -> None:
    """Best-effort publish to the observability bus. Never raises."""
    try:
        from apex.observability import publish
        sev = "success" if verdict.ok else ("warn" if verdict.interactable_matches > 1 else "failure")
        publish(
            agent="selector",
            action=f"verify '{_trim(description, 40)}'",
            why=verdict.reason,
            severity=sev,
            evidence={
                "total_matches": verdict.total_matches,
                "visible_matches": verdict.visible_matches,
                "interactable_matches": verdict.interactable_matches,
                "ok": verdict.ok,
            },
        )
    except Exception:
        pass
