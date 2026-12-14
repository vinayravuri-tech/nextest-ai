"""AdversaryAgent — controlled red-team probing of forms and flows.

Critical safety properties:

  * The agent will REFUSE to run if the configured product URL looks like
    production AND the operator hasn't both set ``APEX_ADVERSARY_ALLOWED=true``
    and passed ``--i-understand`` to the CLI. This is enforced at construction
    time so a misconfigured run never reaches the attack code path.

  * Attacks are bounded:
      - SQLi/XSS payloads only target form text inputs, never URL parameters
        that could mutate state.
      - Boundary attacks use READ-ONLY value lengths/types — no destructive
        verbs (no rm/drop/delete/wipe/format) are emitted.
      - Race conditions use a small N (10 by default), not the spec's 50,
        because the goal is detection, not denial-of-service.
      - The agent does NOT submit forms unless ``submit_forms=True`` is
        explicitly passed. Default is to fill + observe.

  * Every payload + page response is recorded; nothing is discarded silently.
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import List, Optional

from selenium.common.exceptions import WebDriverException
from selenium.webdriver.common.by import By
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement

from apex.brain.claude_sonnet import ClaudeSonnetClient
from apex.brain.prompt_library import PromptLibrary
from apex.config import get_config
from apex.models.bug_finding import SecurityFinding
from apex.utils.logger import get_logger


class AdversaryRefused(RuntimeError):
    """Raised when the safety interlock blocks a run."""


@dataclass
class _Attack:
    name: str
    category: str
    payload: str
    severity_if_vulnerable: str = "HIGH"
    target_field: str = ""


class AdversaryAgent:
    """Bounded red-team probes for input fields and submission flows."""

    DEFAULT_RACE_N = 10

    SQLI_PAYLOADS = [
        "' OR '1'='1",
        "'; SELECT 1; --",
        "\" OR 1=1 --",
    ]
    XSS_PAYLOADS = [
        "<script>window.__APEX_PROBE__ = true;</script>",
        "\"><img src=x onerror=window.__APEX_PROBE__=1>",
        "<svg onload=window.__APEX_PROBE__=1>",
    ]
    BOUNDARY_PAYLOADS = [
        "",                         # empty
        " ",                        # whitespace only
        "0",
        "-1",
        "9999999999999999",
        "1.7976931348623157e308",   # near max double
        "🙂😀🚀" * 10,              # emoji unicode
        "A" * 5000,                 # long string
    ]

    def __init__(
        self,
        *,
        cli_acknowledged: bool = False,
        sonnet: Optional[ClaudeSonnetClient] = None,
    ) -> None:
        self.cfg = get_config()
        self.log = get_logger("ADVERSARY")
        self._enforce_safety_interlock(cli_acknowledged=cli_acknowledged)
        self.sonnet = sonnet or ClaudeSonnetClient()

    # ─────────────────────────────────────────────────────────────────────
    # Safety
    # ─────────────────────────────────────────────────────────────────────
    def _enforce_safety_interlock(self, *, cli_acknowledged: bool) -> None:
        if self.cfg.adversary_target_is_prod():
            raise AdversaryRefused(
                "AdversaryAgent refused: APEX_PRODUCT_URL appears to be production. "
                "Run against a non-prod environment only."
            )
        if not (self.cfg.adversary_allowed and cli_acknowledged):
            raise AdversaryRefused(
                "AdversaryAgent refused: requires APEX_ADVERSARY_ALLOWED=true in .env "
                "AND --i-understand on the CLI."
            )
        self.log.info("Adversary safety interlock cleared")

    # ─────────────────────────────────────────────────────────────────────
    # Public API
    # ─────────────────────────────────────────────────────────────────────
    def attack(self, *, driver: WebDriver, submit_forms: bool = False) -> List[SecurityFinding]:
        """Probe every text-style input on the current page. Returns findings."""
        findings: List[SecurityFinding] = []
        targets = self._discover_text_inputs(driver)
        if not targets:
            self.log.info("No text inputs discovered on current page; nothing to probe")
            return findings

        self.log.info("Discovered %d input field(s) for probing", len(targets))
        for target in targets:
            findings.extend(self._probe_field(driver, target))

        # Race condition probe — only against a clearly-marked submit button
        # AND only if the caller opted in to submission.
        if submit_forms:
            findings.extend(self._race_submit(driver))

        return findings

    # ─────────────────────────────────────────────────────────────────────
    # Discovery
    # ─────────────────────────────────────────────────────────────────────
    @staticmethod
    def _discover_text_inputs(driver: WebDriver) -> List[WebElement]:
        try:
            elements = driver.find_elements(
                By.CSS_SELECTOR,
                "input[type='text'], input[type='search'], input[type='email'], "
                "input[type='url'], input[type='tel'], input:not([type]), textarea",
            )
        except WebDriverException:
            return []
        return [e for e in elements if e.is_displayed() and e.is_enabled()][:8]  # cap targets

    # ─────────────────────────────────────────────────────────────────────
    # Probing
    # ─────────────────────────────────────────────────────────────────────
    def _probe_field(self, driver: WebDriver, target: WebElement) -> List[SecurityFinding]:
        try:
            field_name = target.get_attribute("name") or target.get_attribute("id") or "(unnamed)"
        except WebDriverException:
            field_name = "(unknown)"

        attacks: List[_Attack] = (
            [_Attack(name=f"SQLi probe #{i + 1}", category="SQLi", payload=p, target_field=field_name)
             for i, p in enumerate(self.SQLI_PAYLOADS)]
            + [_Attack(name=f"XSS probe #{i + 1}", category="XSS", payload=p, target_field=field_name)
               for i, p in enumerate(self.XSS_PAYLOADS)]
            + [_Attack(name=f"Boundary probe #{i + 1}", category="Boundary",
                       severity_if_vulnerable="MEDIUM", payload=p, target_field=field_name)
               for i, p in enumerate(self.BOUNDARY_PAYLOADS)]
        )

        findings: List[SecurityFinding] = []
        for attack in attacks:
            verdict, summary = self._inject_and_observe(driver, target, attack)
            findings.append(SecurityFinding(
                title=f"{attack.category} probe on {field_name}",
                attack_type=attack.category,
                severity=attack.severity_if_vulnerable,
                payload=attack.payload,
                response_summary=summary,
                verdict=verdict,
                description=f"Injected payload into field {field_name}; observed: {summary}",
            ))
        return findings

    def _inject_and_observe(self, driver: WebDriver, target: WebElement, attack: _Attack) -> tuple[str, str]:
        try:
            target.clear()
            target.send_keys(attack.payload)
        except WebDriverException as exc:
            return "inconclusive", f"injection raised: {exc.msg or exc}"

        try:
            value_back = target.get_attribute("value") or ""
        except WebDriverException:
            value_back = ""

        verdict = "safe"
        summary = "no obvious vulnerability indicators"

        if attack.category == "XSS":
            try:
                probe_set = driver.execute_script("return window.__APEX_PROBE__ === true || window.__APEX_PROBE__ === 1;")
            except WebDriverException:
                probe_set = False
            if probe_set:
                verdict = "vulnerable"
                summary = "XSS executed: window.__APEX_PROBE__ was set after injection"
                # Clear the marker so the next probe doesn't get a false positive.
                try:
                    driver.execute_script("delete window.__APEX_PROBE__;")
                except WebDriverException:
                    pass
        elif attack.category == "Boundary":
            if attack.payload and value_back == "":
                verdict = "inconclusive"
                summary = "field silently rejected/truncated input — review max-length policy"
            elif value_back != attack.payload:
                summary = f"field accepted input but mutated it (saw {len(value_back)} chars vs {len(attack.payload)})"
        elif attack.category == "SQLi":
            # Reflected SQL strings rarely tell us anything client-side; we
            # mark verdict=inconclusive and hand to Sonnet later if needed.
            verdict = "inconclusive"
            summary = "payload accepted by client; server-side analysis needed"

        return verdict, summary

    # ─────────────────────────────────────────────────────────────────────
    # Race condition probe
    # ─────────────────────────────────────────────────────────────────────
    def _race_submit(self, driver: WebDriver) -> List[SecurityFinding]:
        try:
            submit = driver.find_element(By.CSS_SELECTOR, "button[type='submit'], input[type='submit']")
        except WebDriverException:
            return []
        if not submit.is_displayed() or not submit.is_enabled():
            return []

        clicks_attempted = 0
        errors = 0

        def click_once() -> bool:
            try:
                submit.click()
                return True
            except WebDriverException:
                return False

        # ThreadPoolExecutor on a single Selenium driver is generally NOT safe;
        # we use sequential rapid-fire here to avoid undefined behaviour. Real
        # parallel race testing requires a server-side test harness — that's
        # tracked as Phase 6+.
        start = time.monotonic()
        for _ in range(self.DEFAULT_RACE_N):
            if click_once():
                clicks_attempted += 1
            else:
                errors += 1
        duration_ms = int((time.monotonic() - start) * 1000)

        return [SecurityFinding(
            title="Rapid duplicate-submit probe",
            attack_type="Race",
            severity="MEDIUM",
            payload=f"{self.DEFAULT_RACE_N} sequential clicks in {duration_ms}ms",
            response_summary=f"clicks_attempted={clicks_attempted}, errors={errors}",
            verdict="inconclusive",
            description="Sequential rapid-fire click probe to surface idempotency issues. "
                        "True parallel race testing requires a dedicated harness.",
        )]
