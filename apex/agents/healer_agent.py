"""HealerAgent — repair broken selectors with cache → vision → DOM verification.

Three layers, each cheaper than the last:

  1. **Memory cache** (free, instant). If we've previously healed an element
     with the same description on a similar URL, try the cached selector first.
     Confirmed against the live DOM before being trusted.

  2. **Claude Vision** (API spend). Take a fresh screenshot, ask for 3 ranked
     replacement selectors, test each against the live DOM, return the first
     that matches. Persist the winner to memory so the next break is free.

  3. **DOM verification gate**. Every candidate (cached or fresh) is verified
     by actually finding the element on the page. We never return a selector
     we haven't proven works against the current DOM.

After a successful heal, ``recover()`` optionally re-executes the original
action with the healed selector — turning "we know how to find it" into
"we actually clicked it and the test passed." Recovery is currently
implemented for ``click`` only; type/select/scroll recoveries are tracked
as a follow-up because they need the original action's value, which
``ExecutionStep`` doesn't carry today.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from selenium.common.exceptions import (
    ElementClickInterceptedException,
    StaleElementReferenceException,
    WebDriverException,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from apex.brain.claude_vision import ClaudeVisionClient
from apex.brain.prompt_library import PromptLibrary
from apex.models.execution_step import ExecutionStep
from apex.utils.logger import get_logger


@dataclass
class HealResult:
    step_number: int
    original_selector: str
    healed_selector: str = ""
    strategy: str = ""           # data-testid | id | name | css | xpath
    stability: str = ""          # high | medium | low
    reasoning: str = ""
    why_original_broke: str = ""
    success: bool = False
    from_cache: bool = False     # True if memory short-circuited the vision call
    candidates_tried: List[Dict[str, Any]] = field(default_factory=list)
    # ── Page-Object self-evolving repair (marvel boost) ──────────────────
    # When a heal succeeds via vision AND we can reverse-match the
    # description to a Page Object field, populate these so the
    # PORepairAgent can emit a Java patch that makes the heal permanent.
    po_class_name: str = ""         # e.g. "LoginPage"
    po_package: str = ""            # e.g. "com.example.app.pages"
    po_file_path: str = ""          # e.g. "/src/test/java/com/example/app/pages/LoginPage.java"
    po_field_name: str = ""         # e.g. "signInBtn"
    po_field_strategy: str = ""     # e.g. "xpath"
    po_field_old_selector: str = "" # the @FindBy value the team currently has
    repair_confidence: int = 0      # 0-100 — how confident we are the heal should be applied


class HealerAgent:
    """Selector healing via Memory cache → Claude Vision → live DOM verification."""

    DEFAULT_TIMEOUT = 5.0

    def __init__(
        self,
        *,
        vision: Optional[ClaudeVisionClient] = None,
        memory: Optional["object"] = None,  # apex.agents.MemoryAgent at runtime
        pom_index: Optional["object"] = None,  # apex.codegen.PageObjectIndex at runtime
    ) -> None:
        self.vision = vision or ClaudeVisionClient()
        self._memory = memory
        self._pom_index = pom_index
        self.log = get_logger("HEALER")

    # ─────────────────────────────────────────────────────────────────────
    # Public API
    # ─────────────────────────────────────────────────────────────────────
    def heal(self, *, driver: WebDriver, broken_steps: List[ExecutionStep]) -> List[HealResult]:
        """Attempt to heal every step that failed with a missing-element error."""
        results: List[HealResult] = []
        for step in broken_steps:
            if not self._is_locator_failure(step):
                continue
            try:
                results.append(self._heal_one(driver=driver, step=step))
            except Exception as exc:
                self.log.error("Healing step %d errored: %s", step.step_number, exc)
                results.append(HealResult(
                    step_number=step.step_number,
                    original_selector=step.selector_used,
                    success=False,
                    reasoning=f"healer crashed: {exc}",
                ))
        if results:
            healed = sum(1 for r in results if r.success)
            cached = sum(1 for r in results if r.success and r.from_cache)
            self.log.info(
                "Healing complete: %d of %d steps healed (%d from cache)",
                healed, len(results), cached,
            )
            # Publish one decision per heal so the Decision Trace shows
            # exactly how each recovery was reasoned.
            try:
                from apex.observability import publish
                for r in results:
                    publish(
                        agent="healer",
                        action=f"step {r.step_number}: "
                               + ("healed" if r.success else "could not heal"),
                        why=(r.reasoning or "")[:160],
                        confidence=(80 if r.success and not r.from_cache
                                    else 95 if r.success and r.from_cache
                                    else 30),
                        severity="success" if r.success else "warn",
                        evidence={
                            "original_selector": r.original_selector[:120],
                            "healed_selector": (r.healed_selector or "")[:120],
                            "strategy": r.strategy,
                            "from_cache": r.from_cache,
                        },
                    )
            except Exception:
                pass
        return results

    def recover(self, *, driver: WebDriver, step: ExecutionStep, heal: HealResult) -> bool:
        """Re-execute the failed action with the healed selector.

        Supports ``click`` and ``type`` recoveries. For ``type``, the navigator
        records the intended value on ``step.intended_value`` so we can
        clear + re-type into the healed input field. For other action types
        (scroll/assert/etc.) we verify the locator works but don't simulate
        the higher-level action — those are rare locator-failure cases and
        the navigator will re-run them on the next pass anyway.

        Returns True if the recovered action ran to completion. The CURRENT
        page state matters — if the run drifted past the step, the action
        may legitimately fail even with a working selector. The orchestrator
        then re-verdicts post-recovery state via vision.
        """
        if not heal.success or not heal.healed_selector:
            return False

        action = (step.action or "").lower()
        try:
            element = self._find_with(driver, strategy=heal.strategy, value=heal.healed_selector)
            if element is None:
                self.log.debug("Recovery: healed element no longer locatable on current page")
                return False

            if action == "click":
                self._safe_click(driver, element)
                self.log.info("Recovered step %d: click via %s", step.step_number, heal.healed_selector)
                return True

            if action == "type":
                value = step.intended_value
                if not value:
                    self.log.info(
                        "Step %d type recovery skipped — intended_value not recorded; "
                        "healed selector verified but original keystrokes are unknown",
                        step.step_number,
                    )
                    return False
                try:
                    element.clear()
                except WebDriverException:
                    pass  # some inputs disallow clear; try send_keys anyway
                element.send_keys(value)
                self.log.info(
                    "Recovered step %d: typed %d chars into healed selector %s",
                    step.step_number, len(value), heal.healed_selector,
                )
                return True

            # scroll / assert / wait — we proved the locator works; that's
            # all action-level recovery means for these types.
            self.log.info(
                "Step %d action %r: healed selector verified (no separate replay needed for this action)",
                step.step_number, action,
            )
            return True
        except (ElementClickInterceptedException, StaleElementReferenceException, WebDriverException) as exc:
            self.log.warning("Recovery for step %d errored: %s", step.step_number, exc)
            return False

    # ─────────────────────────────────────────────────────────────────────
    # Resolution chain
    # ─────────────────────────────────────────────────────────────────────
    @staticmethod
    def _is_locator_failure(step: ExecutionStep) -> bool:
        """A step is locator-healable if either:
          - it raised a clear element-not-found exception, OR
          - it failed silently — the click/type completed but vision said the
            expected state didn't appear. The latter is the "matched wrong
            element" case (e.g. //div[contains(text(),...)] hit a label rather
            than the clickable tile ancestor). Healing tries alternative
            selectors that should hit the intended target.
        """
        msg = (step.error or "").lower()
        if any(token in msg for token in ("element not found", "no such element", "not found:")):
            return True
        if not step.passed and step.action in {"click", "type"} and step.selector_used:
            return True
        return False

    def _heal_one(self, *, driver: WebDriver, step: ExecutionStep) -> HealResult:
        # ── 1. Cache lookup ─────────────────────────────────────────────
        cached = self._cache_lookup(step=step, driver=driver)
        if cached is not None:
            return cached

        # ── 2. Vision call ──────────────────────────────────────────────
        try:
            png = driver.get_screenshot_as_png()
            screenshot_b64 = base64.b64encode(png).decode("ascii")
        except WebDriverException as exc:
            return HealResult(
                step_number=step.step_number,
                original_selector=step.selector_used,
                success=False,
                reasoning=f"could not capture live screenshot: {exc.msg or exc}",
            )

        try:
            payload = self.vision.analyse_screenshot(
                system=PromptLibrary.HEALER_SYSTEM,
                user=PromptLibrary.user_healer(
                    element_description=step.description or step.action,
                    original_selector=step.selector_used,
                ),
                screenshot_b64=screenshot_b64,
                max_tokens=900,
            )
        except Exception as exc:
            return HealResult(
                step_number=step.step_number,
                original_selector=step.selector_used,
                success=False,
                reasoning=f"vision call failed: {exc}",
            )

        candidates = list(payload.get("selectors") or [])
        why = str(payload.get("why_original_broke") or "")
        reasoning = str(payload.get("reasoning") or "")

        # ── 3. DOM verification ─────────────────────────────────────────
        for candidate in candidates:
            strategy = (candidate.get("strategy") or "").lower()
            value = candidate.get("value") or ""
            if not value:
                continue
            elem = self._find_with(driver, strategy=strategy, value=value)
            if elem is None:
                continue
            self.log.info(
                "Healed step %d (vision): %s -> %s (%s)",
                step.step_number, step.selector_used or "(none)", value, strategy,
            )
            stability = str(candidate.get("stability") or "medium")
            self._cache_record(step=step, driver=driver, selector=value,
                               strategy=strategy, stability=stability)

            result = HealResult(
                step_number=step.step_number,
                original_selector=step.selector_used,
                healed_selector=value,
                strategy=strategy,
                stability=stability,
                reasoning=reasoning,
                why_original_broke=why,
                success=True,
                from_cache=False,
                candidates_tried=candidates,
            )
            # ── 4. Reverse-match for Page Object repair (marvel boost) ──
            # If this heal corresponds to a known PO @FindBy field, record
            # the repair candidate so PORepairAgent can emit a Java patch
            # that makes the heal permanent in the team's source code.
            self._populate_repair_candidate(step, result)
            return result

        return HealResult(
            step_number=step.step_number,
            original_selector=step.selector_used,
            reasoning=reasoning or "no candidate selector matched the live DOM",
            why_original_broke=why,
            success=False,
            candidates_tried=candidates,
        )

    # ─────────────────────────────────────────────────────────────────────
    # Page Object repair reverse-match (self-evolving codebase boost)
    # ─────────────────────────────────────────────────────────────────────
    def _populate_repair_candidate(self, step: ExecutionStep, result: HealResult) -> None:
        """If this heal corresponds to a known Page Object @FindBy field,
        populate the repair fields on the HealResult.

        Strategy:
          1. Query the PO index for pages relevant to the step's description.
          2. For each, find the field whose name best matches the description.
          3. If we find a confident match AND the field's declared selector
             differs from what worked, that's a repair candidate — the
             team's PO has drifted from production reality.

        Confidence is derived from PO retrieval distance + field-name token
        overlap. Below 50% we don't record (too speculative).
        """
        if self._pom_index is None:
            return
        try:
            if not getattr(self._pom_index, "available", False):
                return
            query = step.description or step.action or ""
            page_objects = self._pom_index.retrieve_relevant(
                query_text=query, n_results=5,
            )
        except Exception as exc:
            self.log.debug("PO reverse-match retrieval failed: %s", exc)
            return

        best_score = 0
        best: Optional[Dict[str, Any]] = None
        for po in page_objects:
            if not getattr(po, "fields", None):
                continue
            try:
                field = self._pom_index.retrieve_field_for(
                    description=step.description or step.action,
                    page_object=po,
                )
            except Exception:
                continue
            if not field:
                continue
            # Skip if PO's selector is already what got healed to — already correct.
            if (field.selector or "").strip() == (result.healed_selector or "").strip():
                continue
            # Score based on description-token overlap with field name.
            score = _heuristic_match_score(step.description or step.action or "", field.name)
            if score > best_score:
                best_score = score
                best = {"po": po, "field": field}

        if best is None or best_score < 50:
            return

        po = best["po"]
        field = best["field"]
        result.po_class_name = po.class_name
        result.po_package = po.package
        result.po_file_path = po.file_path
        result.po_field_name = field.name
        result.po_field_strategy = field.strategy
        result.po_field_old_selector = field.selector
        result.repair_confidence = best_score
        self.log.info(
            "PO repair candidate: %s.%s @%s='%s' → '%s' (confidence %d%%)",
            po.class_name, field.name, field.strategy,
            (field.selector or "")[:50], (result.healed_selector or "")[:50],
            best_score,
        )

    # ─────────────────────────────────────────────────────────────────────
    # Cache helpers
    # ─────────────────────────────────────────────────────────────────────
    def _cache_lookup(self, *, step: ExecutionStep, driver: WebDriver) -> Optional[HealResult]:
        if self._memory is None or not getattr(self._memory, "available", False):
            return None
        try:
            cached = self._memory.lookup_heal(
                element_description=step.description or step.action,
                url=step.url or self._safe_url(driver),
            )
        except Exception as exc:
            self.log.debug("Cache lookup errored: %s", exc)
            return None
        if not cached or not cached.get("selector"):
            return None

        # Verify the cached selector still resolves on the live DOM. If it
        # doesn't, treat as a cache miss — don't trust stale heals.
        elem = self._find_with(driver, strategy=cached["strategy"], value=cached["selector"])
        if elem is None:
            self.log.debug("Cache hit found but selector no longer resolves; falling through to vision")
            return None

        self.log.info(
            "Healed step %d (cache hit): %s -> %s (%s, distance=%.3f)",
            step.step_number, step.selector_used or "(none)", cached["selector"],
            cached["strategy"], cached.get("distance") or 0.0,
        )
        return HealResult(
            step_number=step.step_number,
            original_selector=step.selector_used,
            healed_selector=cached["selector"],
            strategy=cached["strategy"],
            stability=cached.get("stability", "medium"),
            reasoning=f"cache hit (recorded {cached.get('recorded_at', '?')})",
            success=True,
            from_cache=True,
        )

    def _cache_record(
        self,
        *,
        step: ExecutionStep,
        driver: WebDriver,
        selector: str,
        strategy: str,
        stability: str,
    ) -> None:
        if self._memory is None or not getattr(self._memory, "available", False):
            return
        try:
            self._memory.record_heal(
                element_description=step.description or step.action,
                url=step.url or self._safe_url(driver),
                selector=selector,
                strategy=strategy,
                stability=stability,
            )
        except Exception as exc:
            self.log.debug("Cache record errored: %s", exc)

    @staticmethod
    def _safe_url(driver: WebDriver) -> str:
        try:
            return driver.current_url
        except WebDriverException:
            return ""

    # ─────────────────────────────────────────────────────────────────────
    # DOM resolution
    # ─────────────────────────────────────────────────────────────────────
    def _find_with(self, driver: WebDriver, *, strategy: str, value: str) -> Optional[WebElement]:
        if not value:
            return None
        strategy = (strategy or "").lower()
        if strategy == "xpath":
            by = By.XPATH
        elif strategy == "id":
            by, value = By.CSS_SELECTOR, f"#{_css_escape_id(value)}"
        elif strategy == "name":
            by, value = By.CSS_SELECTOR, f"[name='{value}']"
        elif strategy == "data-testid":
            by, value = By.CSS_SELECTOR, value if value.startswith("[") else f"[data-testid='{value}']"
        else:
            by = By.CSS_SELECTOR
        try:
            return WebDriverWait(driver, self.DEFAULT_TIMEOUT).until(
                EC.presence_of_element_located((by, value))
            )
        except WebDriverException:
            return None

    @staticmethod
    def _safe_click(driver: WebDriver, element: WebElement) -> None:
        try:
            element.click()
        except (ElementClickInterceptedException, WebDriverException):
            driver.execute_script("arguments[0].click();", element)


def _heuristic_match_score(description: str, field_name: str) -> int:
    """Score how well a Page Object field name matches a step description.

    Returns 0–100. Above 50 we treat as a repair candidate; lower is
    too speculative to risk a Java patch.
    """
    import re
    desc_tokens = {t for t in re.findall(r"[a-z]{3,}", description.lower())}
    if not desc_tokens:
        return 0
    # Split CamelCase field names: signInBtn → {"sign", "btn"} (after >=3 chars)
    parts = re.findall(r"[a-z][a-z0-9]+", re.sub(r"([A-Z])", r" \1", field_name).lower())
    field_tokens = {t for t in parts if len(t) >= 3}
    if not field_tokens:
        return 0
    overlap = desc_tokens & field_tokens
    if not overlap:
        return 0
    # Score: overlap fraction over the union of the two sets, scaled.
    union = desc_tokens | field_tokens
    return min(100, int(100 * len(overlap) / max(1, len(union))))


def _css_escape_id(value: str) -> str:
    """Escape an id value for use in a CSS selector. Handles digits + special chars."""
    escaped = []
    for ch in value:
        if ch.isalnum() or ch in {"-", "_"}:
            escaped.append(ch)
        else:
            escaped.append(f"\\{ch}")
    return "".join(escaped)
