"""NavigatorAgent — drives Selenium using AI navigation decisions.

For each step in a test case the navigator:
  1. Captures a "before" screenshot.
  2. Asks Claude Haiku for the next browser action (small JSON output).
  3. Executes that action via SmartLocator.
  4. Captures an "after" screenshot.
  5. Asks Claude Vision whether the step passed.
  6. Records an ExecutionStep with all evidence on disk.

After the written steps complete, Sonnet is asked to suggest additional
scenarios worth testing; those are stored as plain strings in
``ExecutionLog.exploratory_ideas`` for human review. They are NOT executed
in this build — an honest exploratory executor lands in Phase 3.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from selenium.common.exceptions import (
    ElementClickInterceptedException,
    StaleElementReferenceException,
    TimeoutException,
    WebDriverException,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from apex.brain.claude_haiku import ClaudeHaikuClient
from apex.brain.claude_sonnet import ClaudeSonnetClient
from apex.brain.claude_vision import ClaudeVisionClient
from apex.brain.prompt_library import PromptLibrary
from apex.browser.screen_capture import ScreenCapture
from apex.browser.smart_locator import ElementNotFoundError, SmartLocator
from apex.config import get_config
from apex.models.execution_step import ExecutionLog, ExecutionStep
from apex.models.test_case import TestCase, TestStep
from apex.utils.file_utils import truncate
from apex.utils.logger import get_logger


_VALID_ACTIONS = {"click", "type", "navigate", "scroll", "wait", "assert", "screenshot", "done", "error", "db_query"}


class NavigatorAgent:
    """Drives the browser through a TestCase using AI-decided actions."""

    def __init__(
        self,
        *,
        driver: WebDriver,
        capture: ScreenCapture,
        haiku: Optional[ClaudeHaikuClient] = None,
        vision: Optional[ClaudeVisionClient] = None,
        sonnet: Optional[ClaudeSonnetClient] = None,
        page_object_index: Optional[object] = None,
        db_agent: Optional[object] = None,
        selector_oracle: Optional[object] = None,
    ):
        self.driver = driver
        self.capture = capture
        self.haiku = haiku or ClaudeHaikuClient()
        self.vision = vision or ClaudeVisionClient()
        self.sonnet = sonnet or ClaudeSonnetClient()
        # Team selector oracle — looks up @FindBy locators from the team's
        # Page Objects that match the current step's intent and feeds them
        # to Haiku as hints. Without it APEX re-learns selectors from
        # screenshots every step (fragile). With it, APEX leans on the
        # team's stable selectors first.
        try:
            from apex.codegen.team_selector_oracle import TeamSelectorOracle
            self.selector_oracle = selector_oracle or TeamSelectorOracle(pom_index=page_object_index)
        except Exception:
            self.selector_oracle = None
        # db_agent is optional. When attached, ``action="db_query"`` steps
        # dispatch through it. When absent, the navigator records the step
        # as skipped with a clear reason — so DB-heavy tests degrade
        # gracefully on machines without a DB driver installed.
        self.db_agent = db_agent
        self.locator = SmartLocator(
            driver,
            vision_client=self.vision,
            page_object_index=page_object_index,
        )
        self.log = get_logger("NAVIGATOR")
        self.cfg = get_config()

    # ─────────────────────────────────────────────────────────────────────
    # Top-level entry points
    # ─────────────────────────────────────────────────────────────────────
    def execute(self, test_case: TestCase) -> ExecutionLog:
        """Execute every step of the test case and the exploratory phase."""
        log = ExecutionLog(session_id=self.capture.session_id, test_case_id=test_case.id)
        self.capture.start_recording()

        try:
            # Login is a precondition unless the URL is already authenticated.
            login_failed_hard = False
            if self.cfg.product_url and self.cfg.product_username:
                logged_in = self._login()
                if not logged_in:
                    # If login plainly failed (couldn't submit, or we're
                    # still on the login page after submit), running the
                    # steps against a login page produces 100% false fails
                    # and pollutes the run report. Mark every written step
                    # as a precondition failure with a clear reason and
                    # skip execution entirely.
                    login_failed_hard = True
                    self.log.error(
                        "Login could not be completed. Skipping execution; reporting "
                        "every step as a precondition failure so the run report is honest."
                    )
                    for written_step in test_case.steps:
                        log.steps.append(self._login_precondition_failure(written_step))

            # Pre-pass: decompose any compound steps ("navigate to A → click
            # B → toggle C") into atomic sub-steps so each one fits the
            # navigator's one-action-per-step contract. Cheap one-Sonnet
            # call upfront beats burning a whole run on a step that the
            # navigator could only partially execute.
            expanded_steps = (
                self._decompose_compound_steps(test_case.steps)
                if not login_failed_hard else []
            )

            for written_step in expanded_steps:
                step_result = self._execute_step(written_step, run_goal=test_case.title)
                log.steps.append(step_result)
                if not step_result.passed and step_result.error:
                    # Hard failure: abort early. AnalyserAgent will pick this up.
                    self.log.warning(
                        "Step %d failed hard (%s) — stopping written steps",
                        written_step.step_number,
                        truncate(step_result.error, 80),
                    )
                    break

            log.exploratory_ideas = self._collect_exploratory_ideas(test_case, max_scenarios=8)
            log.final_url = self._safe_current_url()
            log.console_errors = self._collect_console_errors()
        finally:
            log.finished_at = datetime.now(timezone.utc).isoformat()
            video_path = self.capture.stop_recording()
            log.video_path = str(video_path) if video_path else ""

        return log

    # ─────────────────────────────────────────────────────────────────────
    # Login
    # ─────────────────────────────────────────────────────────────────────
    def _login(self) -> bool:
        url = self.cfg.product_url
        username = self.cfg.product_username
        password = self.cfg.product_password
        assert url and username  # guarded at caller
        self.log.info("Navigating to product URL %s", url)
        self.driver.get(url)
        # Tiny wait for the network to settle. Anything more refined needs
        # product knowledge (a known DOM marker), which we don't have here.
        try:
            WebDriverWait(self.driver, 30).until(
                lambda d: d.execute_script("return document.readyState") == "complete"
            )
        except TimeoutException:
            self.log.debug("readyState did not reach 'complete' within 30s")

        # Probe for a login form. Selectors are ordered most-specific-first
        # and cover the team's product surfaces (an admin configuration page uses
        # placeholder='Username'; other apps use name/id; corporate SSO
        # screens use type='email'). If a Sign-In button is visible we
        # KNOW we're on a login page even if the inputs are exotic — in
        # that case we ALWAYS try, because silently saying "already
        # authenticated" while staring at a login form burns the entire run.
        username_field = self._first_present([
            (By.CSS_SELECTOR, "input[type='email']"),
            (By.CSS_SELECTOR, "input[name='username']"),
            (By.CSS_SELECTOR, "input[name='email']"),
            (By.CSS_SELECTOR, "input[id*='user' i]"),
            (By.CSS_SELECTOR, "input[placeholder*='user' i]"),
            (By.CSS_SELECTOR, "input[placeholder*='email' i]"),
            (By.CSS_SELECTOR, "input[aria-label*='user' i]"),
            (By.CSS_SELECTOR, "input[aria-label*='email' i]"),
            (By.CSS_SELECTOR, "input[autocomplete*='username' i]"),
        ])
        password_field = self._first_present([
            (By.CSS_SELECTOR, "input[type='password']"),
            (By.CSS_SELECTOR, "input[name='password']"),
            (By.CSS_SELECTOR, "input[placeholder*='password' i]"),
            (By.CSS_SELECTOR, "input[aria-label*='password' i]"),
            (By.CSS_SELECTOR, "input[autocomplete*='password' i]"),
        ])
        sign_in_visible = self._sign_in_button_visible()

        if not username_field or not password_field:
            if sign_in_visible:
                # We're definitely on a login page — but our selectors
                # missed. Fail LOUDLY rather than ploughing into step 1
                # against a login form the test wasn't written for.
                self.log.error(
                    "Login form visible (Sign-In button detected) but APEX could "
                    "not locate username/password fields with any known selector. "
                    "Aborting run rather than running steps against the login page."
                )
                return False
            self.log.info("Login form not detected — assuming session is already authenticated")
            return True

        try:
            username_field.clear()
            username_field.send_keys(username)
            password_field.clear()
            password_field.send_keys(password or "")
            password_field.send_keys(Keys.RETURN)
        except WebDriverException as exc:
            self.log.error("Login submission errored: %s", exc)
            return False

        try:
            WebDriverWait(self.driver, 30).until(EC.staleness_of(password_field))
        except TimeoutException:
            self.log.debug("Login page did not navigate away within 30s")

        # Wait for the post-login landing page to actually render before
        # handing control to the first step. SPAs commonly transition routes
        # twice during auth, leaving the DOM blank for several seconds.
        self._wait_for_page_settle(timeout=15.0)

        # Sanity check: did we ACTUALLY leave the login page? If a
        # Sign-In button is still on screen, the login didn't take —
        # better to fail loudly than to run steps against a login page.
        if self._sign_in_button_visible():
            self.log.error(
                "Login appeared to submit but a Sign-In button is still visible — "
                "credentials may be wrong, an additional step (MFA?) is required, "
                "or the page hasn't navigated. Current URL=%s",
                self._safe_current_url(),
            )
            return False

        self.log.info("Login submitted; current URL=%s", self._safe_current_url())
        return True

    def _decompose_compound_steps(self, steps: List[TestStep]) -> List[TestStep]:
        """Split any compound step into atomic sub-steps via one Sonnet call.

        A TFS step like "Navigate to Settings → Feature Activation → Enable
        Combined Forecast" combines 3 atomic UI actions. The navigator
        emits one action per step, so a compound step always partially
        executes. By splitting upfront we get clean per-action verdicts.

        Heuristic for "compound": multiple verbs (navigate/click/select/...)
        in one step.action, OR an arrow ``→``/``->``/``then``/``,``/``;``
        joining clauses. We let Sonnet make the final call.

        If decomposition fails, we return the original steps unchanged.
        Step numbering is preserved as ``<n>.<sub>`` so reports + the
        Test Case Steps panel show the relationship.
        """
        if not steps:
            return steps
        compound_indices = []
        for i, s in enumerate(steps):
            t = s.action or ""
            verb_hits = sum(1 for v in (
                " click ", " navigate ", " select ", " enter ", " type ",
                " verify ", " toggle ", " open ", " choose ", " press "
            ) if v in (" " + t.lower() + " "))
            structural_hits = sum(t.count(sep) for sep in ("→", "->", " then ", ";"))
            if verb_hits >= 2 or structural_hits >= 1:
                compound_indices.append(i)
        if not compound_indices:
            return list(steps)

        try:
            payload = self.sonnet.reason_json(
                system=(
                    "You are APEX's step decomposer. Some test case steps "
                    "bundle multiple UI actions ('navigate to A then click "
                    "B then toggle C'). Split each compound step into "
                    "atomic sub-steps where each sub-step is exactly ONE "
                    "UI action (one click, one type, one navigate, one "
                    "verify). Return ONLY JSON of shape:\n\n"
                    "{ \"decompositions\": { \"<index>\": [ {\"action\": "
                    "\"...\", \"expected_result\": \"...\"}, ... ] } }\n\n"
                    "Keys are the 0-based indices we ask about; values are "
                    "the ordered atomic sub-steps. If a step is already "
                    "atomic, omit its index from the output."
                ),
                user=(
                    "Original steps (with 0-based indices):\n"
                    + "\n".join(
                        f"  [{i}] {s.action}  (expected: {s.expected_result})"
                        for i, s in enumerate(steps)
                    )
                    + f"\n\nIndices to consider decomposing: "
                    + ", ".join(str(i) for i in compound_indices)
                    + ".\n\nReturn the JSON."
                ),
                max_tokens=1500,
            )
        except Exception as exc:
            self.log.debug("Step decomposition planner failed: %s", exc)
            return list(steps)

        decompositions = (payload or {}).get("decompositions") or {}
        if not isinstance(decompositions, dict):
            return list(steps)

        expanded: List[TestStep] = []
        for i, s in enumerate(steps):
            subs = decompositions.get(str(i))
            if not subs or not isinstance(subs, list) or len(subs) < 2:
                expanded.append(s)
                continue
            self.log.info(
                "Step %d decomposed into %d atomic sub-step(s)",
                s.step_number, len(subs),
            )
            for j, sub in enumerate(subs, start=1):
                if not isinstance(sub, dict):
                    continue
                action = str(sub.get("action") or "").strip()
                expected = str(sub.get("expected_result") or "").strip()
                if not action:
                    continue
                # Sub-step number 100*N + j keeps ordering monotonic without
                # colliding with the next root step.
                expanded.append(TestStep(
                    step_number=s.step_number * 100 + j,
                    action=action,
                    expected_result=expected or s.expected_result,
                ))
        return expanded

    def _attempt_drift_recovery(self, *, step_intent: str, page_hint: str) -> bool:
        """Try to recover from a drift detection.

        Strategy: ask Sonnet to propose ONE recovery action — either a URL
        to navigate to or a visible link text to click — that gets us
        from the current page to where this step expects to operate.
        Execute the proposal, then return True if the page actually
        changed (URL transition).

        Capped at one recovery per step. Recovery failures fall through
        and let the original step run + fail honestly.
        """
        log = self.log
        try:
            from apex.observability import publish

            current_url = self._safe_current_url()
            system = (
                "You are APEX's drift-recovery planner. The navigator landed "
                "on the wrong page for the current step. Propose EXACTLY ONE "
                "recovery action that will get us to the right page. Return "
                "JSON only.\n\n"
                "Allowed actions:\n"
                "  - {\"action\": \"navigate\", \"value\": \"<absolute URL>\"} — "
                "    when you know a URL that's almost certainly the target page\n"
                "  - {\"action\": \"click\", \"link_text\": \"<visible text>\"} — "
                "    when there is a visible link/button on the CURRENT page that "
                "    would lead to the target\n"
                "  - {\"action\": \"give_up\"} — when neither applies\n\n"
                "Return ONLY one of these shapes. No prose, no fences."
            )
            user = (
                f"Step we are TRYING to execute:\n  {step_intent}\n\n"
                f"Page Haiku sees right now:\n  {page_hint or '(no hint)'}\n"
                f"Current URL:\n  {current_url}\n\n"
                "Propose the recovery action."
            )
            plan = self.sonnet.reason_json(system=system, user=user, max_tokens=400)
        except Exception as exc:
            log.debug("Drift recovery planner crashed: %s", exc)
            return False

        plan_action = str((plan or {}).get("action", "")).lower()
        url_before = self._safe_current_url()

        try:
            if plan_action == "navigate":
                target = str(plan.get("value") or "").strip()
                if not target.startswith(("http://", "https://")):
                    log.debug("Drift recovery: bad URL %r", target)
                    return False
                log.info("Drift recovery: navigating to %s", target)
                self.driver.get(target)
                self._wait_for_page_settle(timeout=8.0)
            elif plan_action == "click":
                link_text = str(plan.get("link_text") or "").strip()
                if not link_text:
                    return False
                log.info("Drift recovery: clicking link %r", link_text)
                # Build a tolerant XPath that matches buttons, anchors, and
                # other clickable elements containing the text.
                xpath = (
                    f"//*[self::a or self::button or @role='button' or @role='link']"
                    f"[contains(normalize-space(.), {self._xpath_literal(link_text)})]"
                )
                try:
                    elem = self.driver.find_element(By.XPATH, xpath)
                except WebDriverException as exc:
                    log.debug("Drift recovery: link %r not found: %s", link_text, exc)
                    return False
                self._safe_click(elem)
                self._wait_for_page_settle(timeout=8.0)
            else:
                # give_up or unknown
                log.info("Drift recovery: planner suggested no actionable recovery")
                return False
        except WebDriverException as exc:
            log.warning("Drift recovery action raised: %s", exc)
            return False

        # Did we actually move? Recovery is only useful if state changed.
        url_after = self._safe_current_url()
        moved = bool(url_after) and url_after != url_before
        try:
            publish(
                agent="navigator",
                action="drift recovery",
                why=(f"{plan_action} → "
                     + ("page changed" if moved else "no page change")),
                severity="success" if moved else "warn",
                evidence={
                    "url_before": url_before, "url_after": url_after,
                    "plan_action": plan_action,
                },
                session_id=self.capture.session_id,
            )
        except Exception:
            pass
        return moved

    @staticmethod
    def _xpath_literal(text: str) -> str:
        """Escape arbitrary text for embedding in an XPath literal.

        XPath has no escape syntax, so a string containing both ``'`` and
        ``"`` must be assembled via ``concat()``. This handles all three
        cases cleanly.
        """
        if "'" not in text:
            return f"'{text}'"
        if '"' not in text:
            return f'"{text}"'
        parts = text.split("'")
        return "concat(" + ", \"'\", ".join(f"'{p}'" for p in parts) + ")"

    def _login_precondition_failure(self, written: TestStep) -> ExecutionStep:
        """Build a fail ExecutionStep marking a step as 'login never happened'.

        Used when ``_login()`` returned False — we report every TC step as
        a hard precondition failure with a clear reason so the analyser /
        crew / dashboard see the real cause rather than a wall of bogus
        click failures against a login page.
        """
        return ExecutionStep(
            step_number=written.step_number,
            action="error",
            description=written.action,
            passed=False,
            actual_result="login precondition failed",
            expected_result=written.expected_result,
            url=self._safe_current_url(),
            duration_ms=0,
            screenshot_path="",
            screenshot_post_path="",
            selector_used="",
            error=("Could not authenticate before running steps. APEX_USERNAME / "
                   "APEX_PASSWORD may be wrong, the login form uses unknown selectors, "
                   "or an extra step (MFA) is required. See navigator logs."),
        )

    def _sign_in_button_visible(self) -> bool:
        """Is a Sign-In / Login button visible on the current page right now?

        We use this as a "still on the login page" tripwire. Visibility
        of one of these strongly implies the test should NOT proceed.
        """
        candidates = [
            (By.CSS_SELECTOR, "button[type='submit']"),
            (By.CSS_SELECTOR, "button[id*='login' i]"),
            (By.CSS_SELECTOR, "button[id*='signin' i]"),
            (By.XPATH, "//button[contains(translate(normalize-space(.), 'SIGNL', 'signl'), 'sign in')]"),
            (By.XPATH, "//a[contains(translate(normalize-space(.), 'SIGNL', 'signl'), 'sign in') "
                       "or contains(translate(normalize-space(.), 'LOGIN', 'login'), 'login')]"),
        ]
        for by, sel in candidates:
            try:
                for el in self.driver.find_elements(by, sel):
                    try:
                        if el.is_displayed():
                            return True
                    except WebDriverException:
                        continue
            except WebDriverException:
                continue
        return False

    def _first_present(self, locators):
        """Return the first VISIBLE + INTERACTABLE element matching any locator.

        Real login pages often have multiple inputs sharing a CSS shape
        (an admin configuration page has 7 ``input[type='password']`` elements,
        only one of which is the visible form input). ``find_element``
        returns the first in document order — frequently an invisible
        helper input — and ``send_keys`` then silently fails on
        Angular's stale-element guard. We iterate matches and prefer
        the first one that's displayed and enabled.
        """
        for by, sel in locators:
            try:
                for el in self.driver.find_elements(by, sel):
                    try:
                        if el.is_displayed() and el.is_enabled():
                            return el
                    except WebDriverException:
                        continue
            except WebDriverException:
                continue
        return None

    # ─────────────────────────────────────────────────────────────────────
    # Step execution loop
    # ─────────────────────────────────────────────────────────────────────
    def _execute_step(self, written: TestStep, *, run_goal: str) -> ExecutionStep:
        step_label = f"step-{written.step_number}-pre"
        pre_path, pre_b64 = self.capture.capture(step_label)
        self.log.info("Step %d/%s — %s", written.step_number, "?", truncate(written.action, 100))

        # Remember the URL before the action so we can later detect whether
        # the page actually transitioned (a deterministic success signal
        # that lets us skip the expensive Vision verdict). Also snapshot
        # the console-log count so the verdict aggregator can spot NEW
        # errors emitted DURING the step instead of pre-existing noise.
        self._url_at_step_start = self._safe_current_url()
        try:
            pre_logs = self.driver.get_log("browser")
            self._console_count_at_step_start = sum(
                1 for e in pre_logs
                if (e.get("level") or "").upper() in {"SEVERE", "ERROR"}
            )
        except WebDriverException:
            self._console_count_at_step_start = 0

        decision = self._decide_action(
            screenshot_b64=pre_b64,
            run_goal=run_goal,
            step_intent=written.action,
        )

        action = (decision.get("action") or "error").lower()
        if action not in _VALID_ACTIONS:
            action = "error"
        target_css = decision.get("target_css") or ""
        target_xpath = decision.get("target_xpath") or ""
        target_desc = decision.get("target_description") or written.action
        value = decision.get("value") or ""
        reason = decision.get("reason") or ""
        confidence = int(decision.get("confidence") or 0)

        # Pre-step intent verification — Haiku tells us whether the page we
        # see matches what the step expects. When it doesn't, we publish a
        # high-visibility decision-trace event so the dashboard can flag
        # the drift before we burn the action.
        on_expected_page = decision.get("on_expected_page")
        page_hint = (decision.get("page_context_hint") or "").strip()
        if on_expected_page is False:
            self.log.warning(
                "Pre-step verify (step %d): NOT on expected page — Haiku sees %r",
                written.step_number, page_hint[:120],
            )
            try:
                from apex.observability import publish
                publish(
                    agent="navigator",
                    action=f"step {written.step_number}: drift detected",
                    why=f"Page context mismatch — model sees: {page_hint[:120] or '(no hint)'}",
                    confidence=confidence,
                    severity="warn",
                    evidence={
                        "step_intent": written.action[:120],
                        "chosen_action": action,
                        "page_context_hint": page_hint[:200],
                    },
                    session_id=self.capture.session_id,
                )
            except Exception:
                pass

            # ── Drift recovery: ask Haiku to plan ONE recovery action that
            # will get us back to where this step expects to operate, then
            # re-fetch the navigator's decision against the new state.
            # Capped at one recovery attempt per step to avoid loops.
            recovered = self._attempt_drift_recovery(
                step_intent=written.action,
                page_hint=page_hint,
            )
            if recovered:
                self.log.info(
                    "Step %d: drift recovery succeeded; re-deciding action against new page",
                    written.step_number,
                )
                # Capture a fresh screenshot + re-decide.
                _, post_recovery_b64 = self.capture.capture(
                    f"step-{written.step_number}-recovery"
                )
                decision = self._decide_action(
                    screenshot_b64=post_recovery_b64,
                    run_goal=run_goal,
                    step_intent=written.action,
                )
                # Re-extract the recovered decision into local vars.
                action = (decision.get("action") or "error").lower()
                if action not in _VALID_ACTIONS:
                    action = "error"
                target_css = decision.get("target_css") or ""
                target_xpath = decision.get("target_xpath") or ""
                target_desc = decision.get("target_description") or written.action
                value = decision.get("value") or ""
                reason = decision.get("reason") or ""
                confidence = int(decision.get("confidence") or 0)

        started = time.monotonic()
        error_msg = ""
        actual_observation = ""
        _db_result_payload: Dict[str, Any] = {}
        try:
            if action == "click":
                elem = self._resolve_target(
                    description=target_desc, css=target_css, xpath=target_xpath,
                    step_intent=written.action,
                )
                self._safe_click(elem)
                actual_observation = f"clicked {target_desc}"
            elif action == "type":
                elem = self._resolve_target(
                    description=target_desc, css=target_css, xpath=target_xpath,
                    step_intent=written.action,
                )
                elem.clear()
                elem.send_keys(value)
                actual_observation = f"typed into {target_desc}"
            elif action == "navigate":
                if not value:
                    raise ValueError("navigate action requires value=URL")
                self.driver.get(value)
                actual_observation = f"navigated to {value}"
            elif action == "scroll":
                # value is either 'top'/'bottom' or a CSS selector to scroll into view.
                if value.lower() in {"top", ""}:
                    self.driver.execute_script("window.scrollTo(0, 0);")
                elif value.lower() == "bottom":
                    self.driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
                else:
                    elem = self.locator.find(description=target_desc, css=value)
                    self.driver.execute_script("arguments[0].scrollIntoView({block:'center'});", elem)
                actual_observation = f"scrolled ({value or 'top'})"
            elif action == "wait":
                seconds = float(value or "5")
                seconds = max(1.0, min(15.0, seconds))
                try:
                    WebDriverWait(self.driver, seconds).until(
                        lambda d: d.execute_script("return document.readyState") == "complete"
                    )
                except TimeoutException:
                    pass  # vision verdict still runs; it'll flag if state is wrong
                actual_observation = f"waited for page settlement (≤{seconds:.1f}s)"
            elif action == "assert":
                # Use vision in the post-step analysis; here we record the intent.
                actual_observation = f"assertion: {value}"
            elif action == "screenshot":
                actual_observation = "screenshot captured"
            elif action == "done":
                actual_observation = "step considered complete by navigator"
            elif action == "db_query":
                db_observation, db_payload = self._execute_db_query(decision)
                actual_observation = db_observation
                _db_result_payload = db_payload
            else:
                error_msg = reason or "navigator returned action=error"
        except ElementNotFoundError as exc:
            error_msg = f"element not found: {exc}"
        except (ElementClickInterceptedException, StaleElementReferenceException) as exc:
            error_msg = f"interaction failed: {exc.__class__.__name__}"
        except TimeoutException as exc:
            error_msg = f"timeout: {exc.__class__.__name__}"
        except WebDriverException as exc:
            error_msg = f"webdriver error: {exc.msg or exc}"
        except Exception as exc:  # noqa: BLE001 — capture any planner-level error
            error_msg = f"unexpected error: {exc}"

        duration_ms = int((time.monotonic() - started) * 1000)

        # Let the page settle before the post-screenshot.
        # SPAs (Angular/React) commonly transition routes after form interactions;
        # capturing during the transition shows a blank page and confuses vision.
        # We wait for readyState=complete plus a short cushion. Best-effort —
        # if the page never settles within the budget we capture what we have
        # and let vision flag the state.
        self._wait_for_page_settle(timeout=6.0)

        post_label = f"step-{written.step_number}-post"
        post_path, post_b64 = self.capture.capture(post_label)
        post_url = self._safe_current_url()

        # ── Multi-evidence verdict (deterministic signals win) ─────────
        # Replaces the old single-vision verdict. We gather cheap
        # deterministic signals first; Vision only adjudicates when those
        # signals are silent. See apex/quality/step_verdict.py.
        from apex.quality.step_verdict import aggregate, collect_evidence

        evidence = collect_evidence(
            self.driver,
            action=action,
            url_before=self._url_at_step_start,
            url_after=post_url,
            selector_used=target_css or target_xpath,
            expected_result=written.expected_result,
            action_error=error_msg,
            pre_console_count=getattr(self, "_console_count_at_step_start", 0),
        )

        haiku_confidence = int(decision.get("confidence") or 0)
        haiku_on_expected_page = decision.get("on_expected_page")
        strong_pass_signal = (
            (evidence.action in {"navigate", "click"} and evidence.url_changed)
            or evidence.dom_text_found
            or (evidence.action == "click" and evidence.target_still_present is False)
            # For "assert" actions, Haiku's DECISION (looking at the screenshot,
            # confirming the page matches the step intent, picking action=assert
            # with high confidence) IS the assertion. Re-asking Vision on the
            # same screenshot is a redundant second opinion that produces
            # false-fails when the two models slightly disagree.
            or (
                action == "assert"
                and haiku_confidence >= 75
                and haiku_on_expected_page is not False
            )
        )
        skip_vision = bool(
            error_msg
            or (strong_pass_signal and haiku_confidence >= 60)
            or (action in {"type", "wait", "scroll", "done", "screenshot"} and haiku_confidence >= 60)
            or action == "db_query"
            # Same reasoning as above — high-confidence assert is self-verifying.
            or (action == "assert" and haiku_confidence >= 75 and haiku_on_expected_page is not False)
        )

        if skip_vision:
            self.log.debug(
                "Step %d skipped vision verdict (action=%s, strong_pass=%s, haiku_conf=%d)",
                written.step_number, action, strong_pass_signal, haiku_confidence,
            )
            vision_verdict_payload: Optional[Dict[str, Any]] = None
        else:
            vision_verdict_payload = self._vision_verdict(
                screenshot_b64=post_b64,
                step_intent=written.action,
                expected_result=written.expected_result,
            )

        verdict = aggregate(
            evidence,
            vision_verdict=vision_verdict_payload,
            session_id=self.capture.session_id,
        )
        passed = verdict.passed
        anomalies: List[str] = list(verdict.reasons)
        if vision_verdict_payload and vision_verdict_payload.get("anomalies"):
            anomalies.extend(str(a) for a in vision_verdict_payload["anomalies"])
        observation = (
            (vision_verdict_payload and vision_verdict_payload.get("observation"))
            or "; ".join(verdict.reasons)
            or actual_observation
        )
        frustration = float(
            (vision_verdict_payload or {}).get("ux_frustration_score") or 0.0
        )

        # For db_query, the DB result owns the verdict — override.
        if action == "db_query" and not error_msg:
            db_passed = bool(_db_result_payload.get("passed", True))
            if not db_passed:
                passed = False
                if _db_result_payload.get("error"):
                    error_msg = str(_db_result_payload["error"])
                anomalies.append("db_query failed: " + str(_db_result_payload.get("error", ""))[:120])

        result = ExecutionStep(
            step_number=written.step_number,
            action=action,
            description=written.action,
            passed=passed,
            actual_result=str(observation),
            expected_result=written.expected_result,
            url=self._safe_current_url(),
            duration_ms=duration_ms,
            frustration_score=frustration,
            anomalies=anomalies,
            screenshot_path=str(pre_path),
            screenshot_post_path=str(post_path),
            selector_used=target_css or target_xpath or target_desc,
            intended_value=value if action in {"type", "navigate", "assert"} else "",
            error=error_msg,
            db_result=_db_result_payload,
        )

        status = "PASS" if passed else "FAIL"
        self.log.info(
            "Step %d %s (%dms) action=%s confidence=%d%% reason=%s",
            written.step_number, status, duration_ms, action, confidence, truncate(reason, 80),
        )

        # Push step outcome to the shell runtime so the dashboard's
        # Test Case Steps panel updates LIVE — green check / red X / etc.
        try:
            from apex.shell.runtime import get_runtime
            get_runtime().record_step_result(
                written.step_number,
                passed=passed,
                action=action,
                duration_ms=duration_ms,
            )
        except Exception:
            pass

        # Decision trace — one event per step. Captures Haiku's choice +
        # confidence + outcome so the dashboard's Decision Trace can show
        # exactly what the Navigator decided and why.
        try:
            from apex.observability import publish
            publish(
                agent="navigator",
                action=f"step {written.step_number}: {action}",
                why=f"{truncate(reason, 120) or '(no reason)'}  → {status}",
                confidence=confidence,
                severity="success" if passed else "failure",
                evidence={
                    "intent": truncate(written.action, 100),
                    "action": action,
                    "selector": (target_css or target_xpath or target_desc)[:120],
                    "value": value[:60] if value else "",
                    "duration_ms": duration_ms,
                    "error": (error_msg or "")[:120],
                },
                session_id=self.capture.session_id,
            )
        except Exception:
            pass
        return result

    # ─────────────────────────────────────────────────────────────────────
    # Pre-click selector verification + Sonnet disambiguation
    # ─────────────────────────────────────────────────────────────────────
    def _resolve_target(self, *, description: str, css: str, xpath: str, step_intent: str):
        """Verify selector before resolving.

        Three outcomes:
          1. exactly one interactable match → SmartLocator.find returns that element
          2. zero matches → fall back to description-only lookup (SmartLocator
             owns vision + alternative selector strategies)
          3. ambiguous (multiple matches) → ask Sonnet to pick a candidate; if
             confident enough, return THAT specific element; otherwise log and
             let SmartLocator pick its default (Selenium's first hit)
        """
        from apex.quality.selector_verifier import SelectorVerifier
        verifier = SelectorVerifier(sonnet=self.sonnet)
        verdict = verifier.verify(self.driver, css=css, xpath=xpath, description=description)

        if verdict.ok:
            return self.locator.find(description=description, css=css, xpath=xpath)

        # Zero matches: hand to SmartLocator which can re-resolve via the
        # description (vision + PO fallback + text-label probes).
        if verdict.total_matches == 0:
            self.log.debug(
                "Selector empty (%r / %r); falling back to description-only lookup",
                css, xpath,
            )
            return self.locator.find(description=description, css="", xpath="")

        # Ambiguous match — ask Sonnet to pick.
        from selenium.webdriver.common.by import By
        chosen_idx = verifier.disambiguate(
            description=description,
            step_intent=step_intent,
            candidates=verdict.candidates,
        )
        if chosen_idx is not None:
            try:
                by, sel = (By.XPATH, xpath) if xpath else (By.CSS_SELECTOR, css)
                elements = self.driver.find_elements(by, sel)
                if 0 <= chosen_idx < len(elements):
                    self.log.info(
                        "Selector ambiguous (%d matches); disambiguator picked index %d",
                        verdict.interactable_matches, chosen_idx,
                    )
                    return elements[chosen_idx]
            except WebDriverException as exc:
                self.log.debug("Disambiguation re-find failed: %s", exc)

        # Fall through: let SmartLocator pick (Selenium's first hit). Log a
        # warning so the run report shows that we acted on an ambiguous
        # selector — the analyser can flag this as a quality issue.
        self.log.warning(
            "Acting on ambiguous selector (%d interactable matches): %r",
            verdict.interactable_matches, css or xpath,
        )
        return self.locator.find(description=description, css=css, xpath=xpath)

    def _safe_click(self, elem) -> None:
        """Production-grade click with progressive fallback strategies.

        Real-world web apps fail clicks for multiple reasons:
          - overlay intercepts the click (loading spinner, modal backdrop)
          - element is offscreen (no auto-scroll)
          - element has a custom click handler that needs synthetic events
          - element is animating and bounding-box shifts mid-click
          - Angular SPA elements have ``routerLink`` instead of ``href``,
            and standard click() doesn't always trigger the route handler

        We try strategies in order; first to succeed without raising wins.
        If every click variant runs without raising but the page state
        doesn't change, the caller (navigator/healer/reflective loop)
        detects that via vision verdict — but as a last-ditch effort we
        check the element for a ``routerLink`` / ``href`` and navigate
        the driver to that URL directly. That bypasses framework-level
        click interception entirely.
        """
        from selenium.webdriver.common.action_chains import ActionChains

        url_before = self._safe_current_url()
        strategies = [
            ("native", lambda: elem.click()),
            ("scroll+native", lambda: (
                self.driver.execute_script("arguments[0].scrollIntoView({block:'center', inline:'center'});", elem),
                elem.click(),
            )),
            ("javascript", lambda: self.driver.execute_script("arguments[0].click();", elem)),
            ("action-chains", lambda: ActionChains(self.driver).move_to_element(elem).pause(0.1).click().perform()),
            ("event-dispatch", lambda: self.driver.execute_script(
                "arguments[0].dispatchEvent(new MouseEvent('click', {bubbles:true, cancelable:true, view:window}));",
                elem,
            )),
        ]

        last_exc: Optional[Exception] = None
        for name, fn in strategies:
            try:
                fn()
                if name != "native":
                    self.log.debug("Click via fallback strategy %r succeeded", name)
                return
            except (ElementClickInterceptedException, StaleElementReferenceException, WebDriverException) as exc:
                last_exc = exc
                self.log.debug("Click strategy %r failed: %s", name, str(exc)[:140])

        # Last-ditch Angular/SPA escape hatch: if every click strategy
        # raised, attempt to extract a routerLink/href attribute from the
        # element (or any ancestor up to 5 levels) and navigate explicitly.
        # This bypasses framework-level click interception that some Angular
        # apps use to make tile clicks no-ops without an extra handler.
        href_url = self._extract_href_or_router_link(elem)
        if href_url and href_url != url_before:
            self.log.info("Click via href-navigate fallback: %s", href_url)
            try:
                self.driver.get(href_url)
                return
            except WebDriverException as exc:
                last_exc = exc

        if last_exc is not None:
            raise last_exc

    # ─────────────────────────────────────────────────────────────────────
    # DB query dispatch (action=db_query)
    # ─────────────────────────────────────────────────────────────────────
    def _execute_db_query(self, decision: Dict[str, Any]) -> tuple[str, Dict[str, Any]]:
        """Run a navigator-decided DB query through ``self.db_agent``.

        The decision payload follows the schema the prompt declares:
          - ``db_template``   JdbcTemplate bean id (e.g. ``ukpo2JdbcTemplate``)
          - ``db_query_name`` named query key from queries XML, or empty
          - ``db_sql``        raw SQL if ``db_query_name`` is empty
          - ``db_parameters`` dict of ``:name`` → value bindings
          - ``db_expectation`` short text the analyser uses as a heuristic
                              (e.g. "expect exactly 1 row with status='ACTIVE'")

        Returns (observation_text, db_result_payload). The payload is
        attached verbatim to ``ExecutionStep.db_result``.
        """
        if self.db_agent is None:
            payload = {"passed": False, "error": "db_agent not attached to navigator"}
            return ("DB query skipped — no DB executor configured for this run", payload)

        template = (decision.get("db_template") or "").strip()
        query_name = (decision.get("db_query_name") or "").strip()
        sql = (decision.get("db_sql") or "").strip()
        params = decision.get("db_parameters") or {}
        if not isinstance(params, dict):
            params = {}
        if not template:
            payload = {"passed": False, "error": "missing db_template in navigator decision"}
            return ("DB query refused — no template specified", payload)

        try:
            if query_name:
                qr = self.db_agent.execute_named(
                    template=template, query_name=query_name, parameters=params,
                )
            elif sql:
                qr = self.db_agent.execute(
                    template=template, sql=sql, parameters=params,
                )
            else:
                payload = {"passed": False, "error": "neither db_query_name nor db_sql provided"}
                return ("DB query refused — empty SQL", payload)
        except Exception as exc:  # noqa: BLE001 — surface any agent error
            payload = {"passed": False, "error": f"db_agent raised: {exc}"}
            return (f"DB query errored: {exc}", payload)

        payload = qr.to_dict()
        summary = (
            f"db_query template={qr.template} engine={qr.engine} "
            f"rows={qr.row_count}{' (truncated)' if qr.truncated else ''} "
            f"duration={qr.duration_ms}ms"
        )
        if not qr.passed and qr.error:
            summary += f"  error={qr.error}"
        return (summary, payload)

    def _extract_href_or_router_link(self, elem) -> str:
        """Walk up the DOM looking for an actionable navigation attribute.

        Looks for (in priority order):
          1. ``href`` attribute
          2. ``routerLink`` attribute (Angular)
          3. ``ng-href`` attribute (AngularJS)
          4. ``data-route`` / ``data-href`` attributes (custom frameworks)

        Returns an absolute URL (resolving relative paths against
        ``driver.current_url``), or empty string if none found.
        """
        js = r"""
        const el = arguments[0];
        const ATTRS = ['href', 'routerLink', 'ng-href', 'data-route', 'data-href', 'data-link'];
        let current = el;
        let depth = 0;
        while (current && current !== document.body && depth < 6) {
            for (const a of ATTRS) {
                const v = current.getAttribute(a);
                if (v && v.trim() && v.trim() !== '#') return v.trim();
            }
            current = current.parentElement;
            depth++;
        }
        return '';
        """
        try:
            raw = self.driver.execute_script(js, elem) or ""
        except WebDriverException:
            return ""
        if not raw:
            return ""
        # Absolute URL? Use as-is.
        if raw.startswith(("http://", "https://")):
            return raw
        # Relative path: resolve against current origin.
        try:
            current = self.driver.current_url
            from urllib.parse import urljoin
            return urljoin(current, raw)
        except Exception:
            return raw

    # ─────────────────────────────────────────────────────────────────────
    # AI-decided action / verdict
    # ─────────────────────────────────────────────────────────────────────
    def _decide_action(self, *, screenshot_b64: str, run_goal: str, step_intent: str) -> Dict[str, Any]:
        # Team-selector RAG: look up @FindBy locators from the team's Page
        # Objects that match this step intent. Attach as hints to the Haiku
        # prompt so Haiku prefers stable team selectors over invented ones.
        team_hints = self._team_selector_hints(step_intent)
        try:
            return self.haiku.decide_with_screenshot(
                system=PromptLibrary.NAVIGATOR_SYSTEM,
                user=PromptLibrary.user_navigator(
                    goal=run_goal,
                    step_intent=step_intent,
                    current_url=self._safe_current_url(),
                    last_action=None,
                    attempt=1,
                ) + team_hints,
                screenshot_b64=screenshot_b64,
            )
        except Exception as exc:
            self.log.error("Navigator decision failed: %s", exc)
            return {"action": "error", "reason": f"decision failed: {exc}"}

    def _team_selector_hints(self, step_intent: str) -> str:
        """Build a prompt-suffix listing team @FindBy locators relevant to the step.

        Returns "" when the oracle is unavailable or finds nothing — Haiku
        then falls back to learning from the screenshot alone.
        """
        if not self.selector_oracle:
            return ""
        try:
            hints = self.selector_oracle.find_selectors_for(step_intent=step_intent, n=6)
        except Exception as exc:
            self.log.debug("Team selector oracle failed: %s", exc)
            return ""
        if not hints:
            return ""
        # Publish to Decision Trace so the dashboard can show what knowledge
        # APEX has pulled from team code for this step.
        try:
            from apex.observability import publish
            publish(
                agent="selector-oracle",
                action=f"{len(hints)} team selector hint(s) for step",
                why=f"Top hint: {hints[0].page_object}.{hints[0].field_name}",
                confidence=hints[0].confidence,
                severity="info",
                evidence={"top_3": [h.to_dict() for h in hints[:3]]},
                session_id=self.capture.session_id,
            )
        except Exception:
            pass
        return (
            "\n\n=========================================================================\n"
            "TEAM SELECTOR HINTS — the team's existing Java tests use these "
            "locators for elements that look related to this step. When the "
            "screenshot shows an element that matches one of these, PREFER "
            "the team's locator over inventing a new one. If a hint clearly "
            "doesn't apply to what you see on screen, ignore it.\n\n"
            + "\n".join(h.as_prompt_line for h in hints)
            + "\n========================================================================="
        )

    def _vision_verdict(
        self, *, screenshot_b64: str, step_intent: str, expected_result: str
    ) -> Dict[str, Any]:
        try:
            return self.vision.analyse_screenshot(
                system=PromptLibrary.VISION_ANALYSER_SYSTEM,
                user=PromptLibrary.user_vision_analyser(
                    step_intent=step_intent,
                    expected_result=expected_result,
                ),
                screenshot_b64=screenshot_b64,
            )
        except Exception as exc:
            self.log.warning("Vision verdict failed (assuming pass-through): %s", exc)
            return {"passed": False, "observation": f"vision unavailable: {exc}"}

    # ─────────────────────────────────────────────────────────────────────
    # Page-state settling — defends against SPA transition blanks
    # ─────────────────────────────────────────────────────────────────────
    def _wait_for_page_settle(self, *, timeout: float = 6.0, quiet_window: float = 0.4) -> None:
        """Best-effort wait for the page to be navigation-stable.

        Two-phase check:
          1. Wait for ``document.readyState === 'complete'``.
          2. Then poll briefly to confirm the document body has non-trivial
             content (defends against the SPA mid-route case where readyState
             is technically complete but the new view hasn't rendered yet).

        Returns silently on timeout — the post-screenshot still happens, the
        vision verdict will flag a transient state if one was captured.
        """
        try:
            WebDriverWait(self.driver, timeout).until(
                lambda d: d.execute_script("return document.readyState") == "complete"
            )
        except TimeoutException:
            return  # whatever we have, we capture
        except WebDriverException:
            return

        # Quiet-window sample: if the page has very little visible content
        # (likely mid-transition), wait a moment and check again. We cap the
        # additional wait at half the original timeout.
        try:
            deadline = time.monotonic() + min(timeout / 2.0, 3.0)
            last_size = -1
            while time.monotonic() < deadline:
                try:
                    size = int(self.driver.execute_script(
                        "return (document.body && document.body.innerText) ? document.body.innerText.length : 0;"
                    ))
                except WebDriverException:
                    return
                # Stable & content-bearing → done. Stable & still empty → also
                # done (the page legitimately is blank/loading; vision will say so).
                if size == last_size:
                    return
                last_size = size
                # Use Selenium's wait helper to poll without time.sleep noise.
                try:
                    WebDriverWait(self.driver, quiet_window, poll_frequency=quiet_window).until(
                        lambda _d: False
                    )
                except TimeoutException:
                    pass
        except WebDriverException:
            return

    # ─────────────────────────────────────────────────────────────────────
    # Exploratory ideas (suggestions only — NOT execution)
    # ─────────────────────────────────────────────────────────────────────
    def _collect_exploratory_ideas(self, test_case: TestCase, *, max_scenarios: int) -> List[str]:
        """Ask Sonnet for additional scenarios worth testing. Phase 1+2 just
        records them as text; an honest exploratory *executor* lands in Phase 3.

        Critically, we do NOT take a screenshot and ask Vision to "verify" each
        scenario — that previously generated false-positive bugs (Vision saw a
        Wikipedia homepage and was asked "did the mobile-viewport regression
        test pass?", correctly said no, and the analyser turned the no into a
        bug). That bug class is now structurally impossible.
        """
        try:
            plan = self.sonnet.reason_json(
                system=PromptLibrary.PLANNER_SYSTEM,
                user=PromptLibrary.user_planner(test_case_dict=test_case.to_dict()),
            )
        except Exception as exc:
            self.log.warning("Exploratory plan generation failed: %s", exc)
            return []

        scenarios = [str(s) for s in (plan.get("exploratory_scenarios") or [])][:max_scenarios]
        if scenarios:
            self.log.info("Recorded %d exploratory ideas (not executed)", len(scenarios))
        return scenarios

    # ─────────────────────────────────────────────────────────────────────
    # Helpers
    # ─────────────────────────────────────────────────────────────────────
    def _safe_current_url(self) -> str:
        try:
            return self.driver.current_url
        except WebDriverException:
            return ""

    def _collect_console_errors(self) -> List[str]:
        """Collect SEVERE-level console messages where supported."""
        try:
            logs = self.driver.get_log("browser")
        except WebDriverException:
            return []
        errors: List[str] = []
        for entry in logs:
            level = (entry.get("level") or "").upper()
            if level in {"SEVERE", "ERROR"}:
                errors.append(f"{level}: {entry.get('message', '')}")
        return errors[:50]
