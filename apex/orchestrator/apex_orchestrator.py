"""ApexOrchestrator — the master coordinator.

Pipeline shape:

    fetch / synthesise → predict → memory pre-flight → execute → analyse →
        heal → adversary (parallel) → code-gen → integrator writes → report →
        memory post-flight → voice → persist run JSON → summary

Every Phase-X agent slots in via dependency injection; failures in any
single stage are logged and skipped — APEX always produces a usable
``ApexRunResult`` even if individual agents are unavailable.
"""
from __future__ import annotations

import os
import threading
import time
from datetime import datetime, timezone
from typing import List, Optional

from rich.panel import Panel
from rich.table import Table

from apex.agents.adversary_agent import AdversaryAgent, AdversaryRefused
from apex.agents.analyser_agent import AnalyserAgent
from apex.agents.coder_agent import CoderAgent
from apex.agents.healer_agent import HealerAgent
from apex.agents.integrator_agent import IntegratorAgent
from apex.agents.memory_agent import MemoryAgent
from apex.agents.navigator_agent import NavigatorAgent
from apex.agents.predictor_agent import PredictorAgent
from apex.agents.reporter_agent import ReporterAgent
from apex.brain.claude_haiku import ClaudeHaikuClient
from apex.brain.claude_sonnet import ClaudeSonnetClient
from apex.brain.claude_vision import ClaudeVisionClient
from apex.brain.gemini_video import GeminiVideoClient
from apex.browser.apex_driver import build_driver
from apex.browser.screen_capture import ScreenCapture
from apex.codegen.pom_index import PageObjectIndex
from apex.config import get_config
from apex.models.apex_run_result import ApexRunResult
from apex.models.bug_finding import SecurityFinding
from apex.models.test_case import TestCase, TestStep
from apex.utils.file_utils import session_id, truncate, write_json
from apex.utils.logger import get_console, get_logger
from apex.voice.voice_output import VoiceOutput


class ApexOrchestrator:
    """Coordinates a full APEX run."""

    def __init__(
        self,
        *,
        sonnet: Optional[ClaudeSonnetClient] = None,
        haiku: Optional[ClaudeHaikuClient] = None,
        vision: Optional[ClaudeVisionClient] = None,
        integrator: Optional[IntegratorAgent] = None,
        analyser: Optional[AnalyserAgent] = None,
        coder: Optional[CoderAgent] = None,
        reporter: Optional[ReporterAgent] = None,
        memory: Optional[MemoryAgent] = None,
        predictor: Optional[PredictorAgent] = None,
        healer: Optional[HealerAgent] = None,
        voice_output: Optional[VoiceOutput] = None,
        gemini_video: Optional[GeminiVideoClient] = None,
        adversary_acknowledged: bool = False,
    ):
        self.cfg = get_config()
        self.log = get_logger("ORCHESTRATOR")
        self.console = get_console()

        self.sonnet = sonnet or ClaudeSonnetClient()
        self.haiku = haiku or ClaudeHaikuClient()
        self.vision = vision or ClaudeVisionClient()

        self.integrator = integrator or IntegratorAgent()
        self.analyser = analyser or AnalyserAgent(sonnet=self.sonnet, vision=self.vision)
        # PageObjectIndex is constructed eagerly so the navigator can use
        # team-canonical @FindBy locators during execution + the coder can
        # request relevant PageObjects for code generation.
        self.pom_index = PageObjectIndex()
        self.coder = coder or CoderAgent(sonnet=self.sonnet, pom_index=self.pom_index)
        self.reporter = reporter or ReporterAgent(sonnet=self.sonnet)
        self.memory = memory or MemoryAgent(sonnet=self.sonnet)
        self.predictor = predictor or PredictorAgent(sonnet=self.sonnet)
        # Memory threads into the healer so the cache layer is active; the
        # PO index threads in so heals can reverse-match to a known field
        # and become a self-evolving repair candidate.
        self.healer = healer or HealerAgent(
            vision=self.vision,
            memory=self.memory,
            pom_index=self.pom_index,
        )
        self.voice_output = voice_output or VoiceOutput(sonnet=self.sonnet)
        # PO repair pipeline (self-evolving codebase). No constructor args.
        from apex.agents.po_repair_agent import PORepairAgent
        self.po_repair = PORepairAgent()
        self.gemini_video = gemini_video or GeminiVideoClient()
        self.adversary_acknowledged = adversary_acknowledged

    # ─────────────────────────────────────────────────────────────────────
    # Public entry points
    # ─────────────────────────────────────────────────────────────────────
    def run_test_case(self, tc_id: str) -> ApexRunResult:
        """Resolve a test case + run it. Resolution order:

          1. Local fixture under ``apex/fixtures/test_cases/<id>.json`` —
             gives us a known, hand-validated set of steps for demo runs
             that don't depend on TFS reachability.
          2. TFS (Azure Test Plans). When VPN/corp firewall is up.
          3. Goal-synthesis fallback. When neither source works.

        The resolved TC + its source are pushed onto the shell runtime
        so the dashboard's Test Case Steps panel can show the audience
        WHAT APEX is about to execute and WHERE the steps came from.
        """
        self.log.info("Starting run for %s", tc_id)

        # ── 1. Fixture
        fixture_case = self._load_fixture_test_case(tc_id)
        if fixture_case is not None:
            self.log.info("Loaded TC %s from local fixture (%d step(s))",
                          tc_id, len(fixture_case.steps))
            self._publish_test_case(fixture_case, source="fixture")
            self._announce_test_case(fixture_case)
            return self._run(fixture_case)

        # ── 2. TFS
        try:
            test_case = self.integrator.fetch_test_case(tc_id)
            self.log.info("Fetched TC %s from TFS (%d step(s))", tc_id, len(test_case.steps))
            self._publish_test_case(test_case, source="tfs")
        except Exception as exc:
            self.log.warning(
                "TFS fetch failed for %s (%s) — synthesising a test case from the id "
                "so the run can proceed. Connect VPN / verify TFS reachability OR "
                "drop a fixture at apex/fixtures/test_cases/%s.json for a deterministic "
                "demo flow.", tc_id, exc.__class__.__name__, tc_id,
            )
            fallback_goal = (
                f"Test case {tc_id}: log into the Example Portal and "
                "verify the post-login dashboard renders."
            )
            test_case = self._synthesise_test_case(fallback_goal)
            test_case.id = tc_id  # preserve the id the user asked for
            self._publish_test_case(test_case, source="synthesis")
        self._announce_test_case(test_case)
        return self._run(test_case)

    def _publish_test_case(self, test_case: TestCase, *, source: str) -> None:
        """Push the resolved TC onto the shell runtime so the dashboard's
        Test Case Steps panel can render it. Best-effort — never raises."""
        try:
            from apex.shell.runtime import get_runtime
            get_runtime().set_current_test_case(test_case, source=source)
        except Exception:
            pass

    def _load_fixture_test_case(self, tc_id: str) -> Optional[TestCase]:
        """Look for a hand-validated TC JSON under apex/fixtures/test_cases/.

        Returns None if no fixture exists. Crashes on a malformed fixture
        — better to fail loudly than to silently fall back to TFS and
        confuse the operator.
        """
        from pathlib import Path
        import json as _json
        # Search the fixtures dir plus a built-in repo location so demos
        # work whether the user keeps fixtures inside or outside apex/.
        candidates = [
            Path(self.cfg.fixtures_dir) / "test_cases" / f"{tc_id}.json",
            Path(self.cfg.fixtures_dir) / f"{tc_id}.json",
        ]
        for path in candidates:
            if not path.exists():
                continue
            try:
                data = _json.loads(path.read_text(encoding="utf-8"))
            except Exception as exc:
                raise RuntimeError(f"fixture {path} is unreadable: {exc}") from exc
            return TestCase.from_dict(data)
        return None

    def run_goal(self, goal: str) -> ApexRunResult:
        self.log.info("Synthesising test case from goal: %s", truncate(goal, 120))
        test_case = self._synthesise_test_case(goal)
        self._announce_test_case(test_case)
        return self._run(test_case)

    def predict_only(self, tc_id_or_goal: str) -> None:
        """``apex predict`` — fetch/synthesise + run predictor; no browser."""
        try:
            test_case = self.integrator.fetch_test_case(tc_id_or_goal)
        except Exception:
            test_case = self._synthesise_test_case(tc_id_or_goal)
        prediction = self.predictor.predict(test_case)
        self.console.print(Panel(
            f"[bold]{test_case.id}[/bold] · {test_case.title}\n\n"
            f"Failure probability: [bold]{prediction.failure_probability * 100:.0f}%[/bold]  ·  "
            f"Band: [bold]{prediction.risk_band}[/bold]\n"
            f"Top factors: {', '.join(prediction.top_risk_factors) or '(none)'}\n\n"
            f"{prediction.explanation}",
            title="APEX PREDICTION",
            border_style="cyan",
        ))

    # ─────────────────────────────────────────────────────────────────────
    # Run pipeline
    # ─────────────────────────────────────────────────────────────────────
    def _run(self, test_case: TestCase) -> ApexRunResult:
        sid = session_id()
        started = time.monotonic()
        driver = None
        log = None
        bugs = []
        security_findings: List[SecurityFinding] = []
        adversary_thread: Optional[threading.Thread] = None
        adversary_results: List[SecurityFinding] = []

        # ── Pre-flight: predictor + memory ──────────────────────────────
        prediction = None
        try:
            prediction = self.predictor.predict(test_case)
        except Exception as exc:
            self.log.warning("Predictor failed: %s", exc)

        memory_hits = []
        prior_failures: List[str] = []
        try:
            memory_hits = self.memory.search_similar(test_case)
            if memory_hits:
                synthesis = self.memory.synthesise_context(test_case, memory_hits)
                if synthesis:
                    self.log.info("Memory context: %s", truncate(synthesis, 200))
                # Pluck short failure summaries for the briefing.
                prior_failures = [
                    str(h.get("summary") or "")[:120]
                    for h in memory_hits[:5]
                    if isinstance(h, dict) and h.get("summary")
                ]
        except Exception as exc:
            self.log.debug("Memory pre-flight failed: %s", exc)

        # ── Scenario intent — what is this TC actually trying to PROVE? ─
        # A test case isn't a list of steps, it's a SCENARIO that proves
        # a functional outcome. We derive that intent upfront so the
        # retro can later judge "did the scenario succeed?" honestly,
        # independent of step-level pass/fail bookkeeping.
        scenario_payload: Dict[str, Any] = {}
        scenario_obj = None
        try:
            from apex.quality.scenario_intent import derive_scenario_intent
            scenario_obj = derive_scenario_intent(test_case=test_case, sonnet=self.sonnet)
            if not scenario_obj.empty:
                scenario_payload = scenario_obj.to_dict()
                self.console.print(Panel(
                    f"[bold]Scenario:[/bold] {scenario_obj.headline}\n"
                    f"[dim]Success:[/dim] {scenario_obj.success_criterion}\n"
                    f"[dim]Linchpin:[/dim] step {scenario_obj.linchpin_step}\n"
                    + ("[dim]Must verify:[/dim] " + " | ".join(scenario_obj.must_verify)
                       if scenario_obj.must_verify else ""),
                    border_style="cyan", title="SCENARIO INTENT",
                ))
                # Also push to the shell runtime so the dashboard's
                # Test Case Steps panel can show the scenario above the steps.
                try:
                    from apex.shell.runtime import get_runtime
                    rt = get_runtime()
                    cur = rt.get_current_test_case() or {}
                    cur["scenario_intent"] = scenario_payload
                    rt._lock.acquire()  # type: ignore[attr-defined]
                    try:
                        rt._current_test_case = cur  # type: ignore[attr-defined]
                    finally:
                        rt._lock.release()  # type: ignore[attr-defined]
                except Exception:
                    pass
        except Exception as exc:
            self.log.debug("Scenario intent extraction failed (non-fatal): %s", exc)

        # ── Pre-flight briefing — senior QA voice before execution ─────
        briefing_payload: Dict[str, Any] = {}
        try:
            from apex.quality.preflight_briefing import build_briefing
            brief = build_briefing(
                test_case=test_case,
                sonnet=self.sonnet,
                prior_failures=prior_failures or None,
            )
            if not brief.empty:
                briefing_payload = brief.to_dict()
                self.console.print(Panel(
                    f"[bold]Briefing:[/bold] {brief.raw_text or brief.scope}\n"
                    + ("\n[dim]Risks:[/dim] " + " | ".join(brief.risks) if brief.risks else "")
                    + ("\n[dim]Watch:[/dim] " + " | ".join(brief.watch_points) if brief.watch_points else ""),
                    border_style="cyan",
                ))
        except Exception as exc:
            self.log.debug("Briefing failed (non-fatal): %s", exc)

        # ── Execute ─────────────────────────────────────────────────────
        try:
            driver = build_driver()
            capture = ScreenCapture(driver=driver, session_id=sid)
            # DBAgent is per-session: it owns the audit log file scoped to
            # this run. Constructed lazily so APEX still runs on boxes
            # without a DB driver — DBAgent itself logs and disables if
            # the team's DBConfig can't be discovered.
            db_agent = self._build_db_agent(session_id=sid)
            navigator = NavigatorAgent(
                driver=driver,
                capture=capture,
                haiku=self.haiku,
                vision=self.vision,
                sonnet=self.sonnet,
                page_object_index=self.pom_index,
                db_agent=db_agent,
            )

            # Adversary runs in parallel (read-only safety: the agent skips
            # state-changing submits unless explicitly opted in).
            if self.adversary_acknowledged:
                adversary_thread, adversary_results = self._start_adversary(driver)

            log = navigator.execute(test_case)

            # Heal any locator failures BEFORE the analyser runs, while the
            # driver is still alive. When recovery succeeds, the step gets
            # promoted from FAIL → PASS so the analyser doesn't file a bug
            # against a failure APEX already self-corrected.
            po_repair_candidates: list = []
            if any(self._is_locator_failure(s) for s in log.steps):
                try:
                    heals = self.healer.heal(driver=driver, broken_steps=log.steps)
                    # Harvest PO repair candidates from heals BEFORE recovery
                    # runs (recovery doesn't change the repair signal).
                    for h in heals:
                        if h.success and h.po_class_name and h.po_field_name:
                            from apex.agents.po_repair_agent import POPatch
                            po_repair_candidates.append(POPatch(
                                session_id=sid,
                                po_class_name=h.po_class_name,
                                po_package=h.po_package,
                                po_file_path=h.po_file_path,
                                po_field_name=h.po_field_name,
                                old_strategy=h.po_field_strategy,
                                old_selector=h.po_field_old_selector,
                                new_strategy=h.strategy,
                                new_selector=h.healed_selector,
                                confidence=h.repair_confidence,
                                rationale=(h.why_original_broke or h.reasoning)[:280],
                            ))
                    for heal in heals:
                        if not heal.success:
                            continue
                        # Update the failed step with the healed selector so
                        # the generated Java + reports reflect the rescue.
                        target = next(
                            (s for s in log.steps if s.step_number == heal.step_number),
                            None,
                        )
                        if target is None:
                            continue
                        target.selector_healed = True
                        target.selector_used = heal.healed_selector
                        # Try to re-execute the failed action on the current
                        # page. CRITICAL: recovery only proves we clicked SOME
                        # element — not that the test reached the intended
                        # state. We MUST re-verdict via vision afterwards;
                        # otherwise a heal that clicked a wrong "Settings"
                        # link instead of the RM tile would falsely pass.
                        try:
                            recovered = self.healer.recover(driver=driver, step=target, heal=heal)
                            target.recovered_after_heal = recovered
                            if recovered:
                                # Re-verdict the page state after recovery.
                                # Force a fresh vision call — no skipping
                                # heuristics. State change is the only
                                # honest signal that the test moved forward.
                                verified = self._verify_after_recovery(
                                    navigator=navigator,
                                    capture=capture,
                                    step=target,
                                )
                                if verified:
                                    target.passed = True
                                    target.error = ""
                                    target.actual_result = (
                                        f"APEX healed: original selector broke; "
                                        f"healed to {heal.healed_selector} and "
                                        f"verified post-state matches expected"
                                    )
                                    self.log.info(
                                        "Step %d PASS after heal + recover + verify",
                                        target.step_number,
                                    )
                                else:
                                    # Click happened on the healed selector
                                    # but state didn't transition. Trigger
                                    # the reflective ReAct loop: Sonnet
                                    # reflects on WHY and proposes a NEW
                                    # approach. This is the agentic core.
                                    self.log.warning(
                                        "Step %d recovery clicked but post-state failed verification — "
                                        "entering reflective retry loop", target.step_number,
                                    )
                                    reflection_success = self._reflective_retry(
                                        navigator=navigator,
                                        driver=driver,
                                        capture=capture,
                                        step=target,
                                        heal=heal,
                                    )
                                    if reflection_success:
                                        target.passed = True
                                        target.error = ""
                                    else:
                                        target.actual_result = (
                                            f"APEX heal+recover+reflect: tried multiple strategies "
                                            f"({heal.healed_selector}) — page state never reached the "
                                            f"expected outcome. This is a real navigation failure."
                                        )
                        except Exception as exc:
                            self.log.debug("Recovery raised on step %d: %s", target.step_number, exc)
                except Exception as exc:
                    self.log.warning("Healer failed: %s", exc)

            # Analyse AFTER healing so successful recoveries don't generate
            # false-positive bugs.
            bugs = self.analyser.analyse(log, test_case=test_case)
        finally:
            if adversary_thread is not None:
                adversary_thread.join(timeout=30)
                security_findings = list(adversary_results)
            if driver is not None:
                try:
                    driver.quit()
                except Exception as exc:
                    self.log.debug("driver.quit() raised: %s", exc)

        from apex.models.execution_step import ExecutionLog
        if log is None:
            log = ExecutionLog(session_id=sid, test_case_id=test_case.id)
            log.finished_at = datetime.now(timezone.utc).isoformat()

        # Optional Gemini video pass — only when configured + key set.
        video_findings = []
        if self.gemini_video.available and log.video_path:
            try:
                video_findings = self.gemini_video.analyse_session(log.video_path)
            except Exception as exc:
                self.log.warning("Gemini video analysis failed: %s", exc)

        # Functional outcome — judge whether the scenario was actually
        # proven, not whether N/N steps passed. THIS is the honest verdict.
        functional_outcome_payload: Dict[str, Any] = {}
        try:
            if scenario_obj is not None and not scenario_obj.empty:
                from apex.quality.scenario_intent import evaluate_functional_outcome
                outcome = evaluate_functional_outcome(
                    scenario_intent=scenario_obj,
                    step_results=[s.to_dict() for s in log.all_steps],
                    sonnet=self.sonnet,
                )
                functional_outcome_payload = outcome.to_dict()
                # If the FUNCTIONAL outcome failed, downgrade goal_achieved
                # — a "3/3 steps passed but feature wasn't actually verified"
                # run is NOT green and APEX should say so.
                if outcome.verdict in {"failed"}:
                    # We don't override step results — they remain truthful —
                    # but the run's headline verdict reflects the scenario.
                    headline_passed = False
                elif outcome.verdict == "achieved":
                    headline_passed = True
                else:  # partial / unknown
                    headline_passed = (log.failed_count == 0 and not bugs)
            else:
                headline_passed = (log.failed_count == 0 and not bugs)
        except Exception as exc:
            self.log.debug("Functional outcome evaluation failed (non-fatal): %s", exc)
            headline_passed = (log.failed_count == 0 and not bugs)

        result = ApexRunResult(
            session_id=sid,
            test_case=test_case,
            execution_log=log,
            bugs_found=bugs,
            security_findings=security_findings,
            video_findings=video_findings,
            prediction_result=prediction,
            duration_seconds=int(time.monotonic() - started),
            goal_achieved=headline_passed,
            briefing=briefing_payload,
            scenario_intent=scenario_payload,
            functional_outcome=functional_outcome_payload,
        )

        # ── Code-gen ────────────────────────────────────────────────────
        try:
            result.generated_script = self.coder.produce(
                test_case=test_case,
                execution_log=log,
                bugs=bugs,
                session_id=sid,
            )
        except Exception as exc:
            self.log.error("Code generation step failed: %s", exc)

        # ── Senior crew code review (3-reviewer panel + refactor loop) ─
        # Replaces the single-reviewer pass. Comments + revised source
        # are attached to result.generated_script; aggregated outcome
        # lands on result.review_panel for the dashboard + report.
        if result.generated_script:
            try:
                from apex.quality.code_review_panel import CodeReviewPanel
                panel = CodeReviewPanel(sonnet=self.sonnet)
                panel_outcome = panel.review(result.generated_script)
                result.review_panel = panel_outcome.to_dict()
                # Re-persist if refactor changed the source on disk.
                if panel_outcome.refactored:
                    from pathlib import Path
                    out_path = Path(self.cfg.generated_dir) / result.generated_script.file_name
                    try:
                        out_path.write_text(result.generated_script.java_source, encoding="utf-8")
                        self.log.info("Panel-refactored source re-persisted to %s", out_path)
                    except OSError as exc:
                        self.log.warning("Could not re-persist refactored source: %s", exc)
            except Exception as exc:
                self.log.warning("Code review panel failed (non-fatal): %s", exc)

        # ── Code delivery (auto-place into team repo + open IDE) ───────
        # Gated by APEX_AUTO_DELIVER (default true). The deliverer writes
        # exclusively under the apex/ subpackage so team files are safe.
        # IDE auto-open is gated separately by APEX_AUTO_OPEN_IDE (default true);
        # over RDP or for headless runs, set it to false to skip the launch.
        if result.generated_script:
            try:
                auto_deliver = os.getenv("APEX_AUTO_DELIVER", "true").lower() in {"1", "true", "yes"}
                auto_open = os.getenv("APEX_AUTO_OPEN_IDE", "true").lower() in {"1", "true", "yes"}
                if auto_deliver:
                    from apex.integration.code_deliverer import CodeDeliverer
                    deliverer = CodeDeliverer()
                    if deliverer.available:
                        delivery = deliverer.deliver(
                            result.generated_script,
                            feature=test_case.module,
                            open_ide=auto_open,
                        )
                        result.delivery = delivery.to_dict() if hasattr(delivery, "to_dict") else {}
                        if delivery.delivered:
                            self.log.info(
                                "Auto-delivered to team repo: %s%s",
                                delivery.target_path,
                                "  [IDE opened]" if delivery.ide_opened else "",
                            )
                    else:
                        self.log.debug("Deliverer unavailable; skipping auto-delivery")
            except Exception as exc:
                self.log.warning("Auto-delivery failed (non-fatal): %s", exc)

        # ── Integrator writes ───────────────────────────────────────────
        if self.cfg.has_azure:
            try:
                result.tfs_updated = self.integrator.update_tfs_results(test_case=test_case, log=log)
            except Exception as exc:
                self.log.warning("TFS update failed: %s", exc)
            for bug in result.bugs_found:
                try:
                    url = self.integrator.file_bug(bug, test_case=test_case)
                    if url:
                        result.bug_ticket_urls.append(url)
                except Exception as exc:
                    self.log.warning("Bug filing failed: %s", exc)
            if result.generated_script and self.cfg.azure_repo_name:
                try:
                    pr_url = self.integrator.raise_pr(
                        script=result.generated_script,
                        test_case=test_case,
                        session_id=sid,
                    )
                    result.pr_url = pr_url
                except Exception as exc:
                    self.log.warning("PR raise failed: %s", exc)

        # ── Reports ─────────────────────────────────────────────────────
        try:
            self.reporter.generate(result)
        except Exception as exc:
            self.log.error("Report generation step failed: %s", exc)

        # ── Senior crew retrospective ────────────────────────────────────
        # One Sonnet call that summarises what happened and proposes
        # concrete follow-ups. Attached to the run; surfaced on dashboard.
        try:
            from apex.quality.retrospective import build_retrospective
            retro = build_retrospective(result, sonnet=self.sonnet)
            if not retro.empty:
                result.retrospective = retro.to_dict()
                self.console.print(Panel(
                    f"[bold]Retro:[/bold] {retro.headline}\n"
                    + (retro.what_happened + "\n" if retro.what_happened else "")
                    + (retro.what_we_learned + "\n" if retro.what_we_learned else "")
                    + ("[dim]Follow-ups:[/dim]\n  - " + "\n  - ".join(retro.follow_ups)
                       if retro.follow_ups else ""),
                    border_style="green" if result.goal_achieved else "yellow",
                ))
        except Exception as exc:
            self.log.debug("Retrospective failed (non-fatal): %s", exc)

        # ── Memory post-flight ──────────────────────────────────────────
        try:
            self.memory.store_run(result)
            self.predictor.record_outcome(test_case, failed=not result.goal_achieved)
        except Exception as exc:
            self.log.debug("Memory post-flight failed: %s", exc)

        # ── Voice briefing ──────────────────────────────────────────────
        if self.cfg.voice_enabled:
            try:
                self.voice_output.speak_run_summary(result)
            except Exception as exc:
                self.log.debug("Voice briefing failed: %s", exc)

        # ── Self-evolving codebase: emit Page Object repair patches ─────
        # Marvel-grade: every heal that reverse-matched to a known PO field
        # becomes a candidate Java patch the team can review + commit. The
        # codebase literally gets smarter every time APEX runs.
        if 'po_repair_candidates' in locals() and po_repair_candidates:
            try:
                repair_summary = self.po_repair.emit_patches(
                    session_id=sid, candidates=po_repair_candidates,
                )
                if repair_summary.get("patch_files"):
                    self.log.info(
                        "Self-evolving codebase: %d PO repair patch(es) written. "
                        "Review + apply with `python -m apex.main repair --apply %s`",
                        len(repair_summary["patch_files"]), sid,
                    )
            except Exception as exc:
                self.log.warning("PO repair patch emission failed: %s", exc)

        # ── Persist + summary ───────────────────────────────────────────
        json_path = self.cfg.reports_dir / f"{sid}.json"
        write_json(json_path, result.to_dict())
        result.report_json_path = str(json_path)

        self._render_summary(result)
        return result

    # ─────────────────────────────────────────────────────────────────────
    # Reflective ReAct loop — the agentic marvel
    # ─────────────────────────────────────────────────────────────────────
    REFLECTIVE_MAX_ATTEMPTS = 3
    REFLECTIVE_GIVE_UP_CONFIDENCE = 30

    def _reflective_retry(self, *, navigator, driver, capture, step, heal) -> bool:
        """ReAct loop: Sonnet reflects on a failed step, proposes a new
        strategy, navigator executes it, vision verdicts the result.

        Up to REFLECTIVE_MAX_ATTEMPTS attempts. Each attempt:
          1. Capture current state (screenshot + URL).
          2. Sonnet sees the step intent + history of attempts + screenshot.
          3. Sonnet returns a diagnosis + a sequence of actions to try.
          4. Navigator executes those actions.
          5. Vision verdicts the new post-state against expected_result.
          6. If verdict PASS → return True. Else → record attempt, loop.

        Returns True if any attempt achieves the expected state; False if
        all attempts exhausted or Sonnet signals give_up.
        """
        from apex.brain.prompt_library import PromptLibrary
        from apex.brain._base_claude import build_image_message

        attempts: list = [{
            "strategy": "heal+recover",
            "selector": heal.healed_selector,
            "action": "click",
            "outcome": "clicked successfully but page state did not transition",
            "observation": step.actual_result[:300],
        }]

        for attempt_num in range(1, self.REFLECTIVE_MAX_ATTEMPTS + 1):
            self.log.info(
                "Reflective retry %d/%d for step %d: %s",
                attempt_num, self.REFLECTIVE_MAX_ATTEMPTS, step.step_number, step.description[:60],
            )

            # ── 1. Capture current state ────────────────────────────────
            try:
                _path, screenshot_b64 = capture.capture(f"step-{step.step_number}-reflect-{attempt_num}")
                current_url = navigator._safe_current_url()
            except Exception as exc:
                self.log.debug("Reflective retry capture failed: %s", exc)
                return False

            # ── 2. Sonnet reflects + proposes ───────────────────────────
            try:
                user_msg = PromptLibrary.user_reflective_retry(
                    step_intent=step.description,
                    expected_result=step.expected_result,
                    previous_attempts=attempts,
                    current_url=current_url,
                )
                reflection = self.sonnet.complete_json(
                    system=PromptLibrary.REFLECTIVE_RETRY_SYSTEM,
                    user="",  # vision-based; user content lives inside image-message
                    max_tokens=1500,
                    temperature=0.4,
                )
                # The Sonnet client doesn't natively take an image alongside
                # the user prompt for the JSON helper, so we fall back to the
                # base client's image path here.
            except Exception:
                # Fall through to direct image-message reflection.
                reflection = self._reflect_with_vision(
                    screenshot_b64=screenshot_b64,
                    user_msg=user_msg,
                )

            if not reflection:
                self.log.info("Reflection returned empty — exiting reflective loop")
                return False

            diagnosis = str(reflection.get("diagnosis") or "")
            strategy = str(reflection.get("strategy_name") or "unknown")
            confidence = int(reflection.get("confidence") or 0)
            proposed_actions = list(reflection.get("actions") or [])

            self.log.info(
                "  Reflection: strategy=%s confidence=%d%%  diagnosis: %s",
                strategy, confidence, diagnosis[:120],
            )

            if strategy == "give_up" or confidence < self.REFLECTIVE_GIVE_UP_CONFIDENCE:
                self.log.info("  Reflection suggested give_up or low confidence — stopping")
                return False
            if not proposed_actions:
                self.log.info("  No actions proposed — stopping")
                return False

            # ── 3. Execute proposed actions ─────────────────────────────
            execution_outcome = self._execute_reflective_actions(
                navigator=navigator,
                driver=driver,
                actions=proposed_actions,
            )

            # ── 4. Verify the new state ─────────────────────────────────
            navigator._wait_for_page_settle(timeout=6.0)
            try:
                _vp, verify_b64 = capture.capture(f"step-{step.step_number}-reflect-{attempt_num}-post")
                verdict = navigator._vision_verdict(
                    screenshot_b64=verify_b64,
                    step_intent=step.description,
                    expected_result=step.expected_result,
                )
            except Exception as exc:
                self.log.debug("Reflective verify capture failed: %s", exc)
                verdict = {"passed": False, "observation": f"verify errored: {exc}"}

            attempts.append({
                "strategy": strategy,
                "selector": (proposed_actions[-1].get("target_css")
                             or proposed_actions[-1].get("target_xpath") or ""),
                "action": proposed_actions[-1].get("kind", "?"),
                "outcome": execution_outcome,
                "observation": str(verdict.get("observation", ""))[:300],
            })

            if verdict.get("passed"):
                self.log.info(
                    "REFLECTIVE SUCCESS: step %d recovered via strategy %r on attempt %d",
                    step.step_number, strategy, attempt_num,
                )
                step.selector_used = (
                    proposed_actions[-1].get("target_css")
                    or proposed_actions[-1].get("target_xpath")
                    or step.selector_used
                )
                step.actual_result = (
                    f"Reflective retry #{attempt_num} via strategy '{strategy}' succeeded. "
                    f"Diagnosis: {diagnosis[:200]}. {verdict.get('observation', '')[:200]}"
                )
                return True

            self.log.info(
                "  Reflective attempt %d did not satisfy verdict; observation: %s",
                attempt_num, str(verdict.get("observation", ""))[:120],
            )

        return False

    def _reflect_with_vision(self, *, screenshot_b64: str, user_msg: str) -> dict:
        """Direct vision-based reflection — Sonnet sees the screenshot + the
        history and returns a structured plan."""
        from apex.brain._base_claude import build_image_message, extract_json
        from apex.brain.prompt_library import PromptLibrary
        try:
            raw = self.sonnet._complete(
                system=PromptLibrary.REFLECTIVE_RETRY_SYSTEM,
                messages=build_image_message(user_msg, screenshot_b64),
                max_tokens=1500,
                temperature=0.4,
            )
            return extract_json(raw) or {}
        except Exception as exc:
            self.log.debug("Reflection vision call failed: %s", exc)
            return {}

    def _execute_reflective_actions(self, *, navigator, driver, actions: list) -> str:
        """Run a sequence of reflectively-planned actions against the driver.

        Mirrors the navigator's action dispatch but operates on a Sonnet-
        provided plan (which may include hover, switch_iframe, wait, etc.)
        rather than a single Haiku decision.
        """
        from selenium.webdriver.common.action_chains import ActionChains
        from selenium.webdriver.support.ui import WebDriverWait
        from selenium.common.exceptions import WebDriverException

        outcomes = []
        for spec in actions:
            kind = (spec.get("kind") or "").lower()
            css = spec.get("target_css") or ""
            xpath = spec.get("target_xpath") or ""
            value = spec.get("value") or ""
            try:
                if kind in {"click", "parent_click"}:
                    elem = navigator.locator.find(
                        description=spec.get("reason") or "reflective target",
                        css=css or None,
                        xpath=xpath or None,
                    )
                    navigator._safe_click(elem)
                    outcomes.append(f"clicked via reflection ({css or xpath})")
                elif kind == "type":
                    elem = navigator.locator.find(
                        description=spec.get("reason") or "reflective target",
                        css=css or None,
                        xpath=xpath or None,
                    )
                    elem.clear()
                    elem.send_keys(value)
                    outcomes.append(f"typed {len(value)} chars")
                elif kind == "scroll":
                    if css or xpath:
                        elem = navigator.locator.find(description="scroll target", css=css or None, xpath=xpath or None)
                        driver.execute_script("arguments[0].scrollIntoView({block:'center'});", elem)
                    else:
                        driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
                    outcomes.append("scrolled")
                elif kind == "hover":
                    elem = navigator.locator.find(description="hover target", css=css or None, xpath=xpath or None)
                    ActionChains(driver).move_to_element(elem).pause(0.3).perform()
                    outcomes.append("hovered")
                elif kind == "wait":
                    seconds = max(1.0, min(15.0, float(value or "3")))
                    try:
                        WebDriverWait(driver, seconds).until(
                            lambda d: d.execute_script("return document.readyState") == "complete"
                        )
                    except Exception:
                        pass
                    outcomes.append(f"waited up to {seconds}s")
                elif kind == "navigate":
                    if value:
                        driver.get(value)
                        outcomes.append(f"navigated to {value}")
                elif kind == "switch_iframe":
                    if css or xpath:
                        elem = navigator.locator.find(description="iframe", css=css or None, xpath=xpath or None)
                        driver.switch_to.frame(elem)
                        outcomes.append("switched into iframe")
                else:
                    outcomes.append(f"skipped unknown kind={kind!r}")
            except WebDriverException as exc:
                outcomes.append(f"ERROR on {kind}: {exc.msg or exc}")
            except Exception as exc:
                outcomes.append(f"ERROR on {kind}: {exc}")
        return " | ".join(outcomes)

    # ─────────────────────────────────────────────────────────────────────
    # Post-recovery state verification — production correctness
    # ─────────────────────────────────────────────────────────────────────
    def _verify_after_recovery(self, *, navigator, capture, step) -> bool:
        """After a healer recover() succeeds, take a fresh screenshot + ask
        Vision whether the page state ACTUALLY matches the step's expected
        outcome.

        This guards against the false-positive case where heal+recover clicks
        SOME element on the page (e.g. a Settings link) when the step intended
        to click a different element (e.g. the RM tile). The click succeeded
        at the DOM level but the test did not move forward — we should NOT
        report this as PASS.
        """
        try:
            # Settle, then take a fresh post-recovery screenshot.
            navigator._wait_for_page_settle(timeout=6.0)
            _path, b64 = capture.capture(f"step-{step.step_number}-post-recovery")
            verdict = navigator._vision_verdict(
                screenshot_b64=b64,
                step_intent=step.description,
                expected_result=step.expected_result,
            )
            return bool(verdict.get("passed"))
        except Exception as exc:
            self.log.debug("Post-recovery verify errored on step %d: %s",
                           step.step_number, exc)
            # If verification errors, be conservative: assume NOT verified.
            return False

    # ─────────────────────────────────────────────────────────────────────
    # Adversary thread plumbing
    # ─────────────────────────────────────────────────────────────────────
    def _start_adversary(self, driver) -> tuple[threading.Thread, List[SecurityFinding]]:
        results: List[SecurityFinding] = []

        def runner() -> None:
            try:
                agent = AdversaryAgent(cli_acknowledged=self.adversary_acknowledged, sonnet=self.sonnet)
                # Adversary runs against the *current* page, which the navigator
                # reaches partway through execution. We sleep briefly so the
                # navigator at least gets to the post-login state — and rely
                # on adversary's read-only defaults (submit_forms=False).
                time.sleep(8.0)
                results.extend(agent.attack(driver=driver, submit_forms=False))
            except AdversaryRefused as exc:
                self.log.warning("Adversary skipped: %s", exc)
            except Exception as exc:
                self.log.error("Adversary errored: %s", exc)

        t = threading.Thread(target=runner, daemon=True)
        t.start()
        return t, results

    # ─────────────────────────────────────────────────────────────────────
    # DB executor plumbing
    # ─────────────────────────────────────────────────────────────────────
    def _build_db_agent(self, *, session_id: str):
        """Try to build a DBAgent bound to the team's actual config.

        Returns None when DBConfig discovery fails (no local repo, broken
        spring-beans.xml, etc.) — the navigator handles that case by
        recording db_query steps as gracefully skipped. This keeps DB
        absence from breaking pure-UI runs.
        """
        try:
            from apex.agents.db_agent import DBAgent
            agent = DBAgent(session_id=session_id)
        except Exception as exc:
            self.log.warning("DBAgent disabled — %s", exc)
            return None
        if not agent.available:
            self.log.info("DBAgent built but no connections discovered — DB steps will be skipped")
            return None
        self.log.info(
            "DBAgent ready: %d JdbcTemplate(s), %d named query(ies)",
            len(agent.list_templates()), len(agent.list_queries()),
        )
        return agent

    # ─────────────────────────────────────────────────────────────────────
    # Helpers
    # ─────────────────────────────────────────────────────────────────────
    @staticmethod
    def _is_locator_failure(step) -> bool:
        """Mirror of HealerAgent._is_locator_failure — kept in sync so the
        orchestrator's gate predicate matches what the healer can act on."""
        msg = (step.error or "").lower()
        if any(token in msg for token in ("element not found", "no such element", "not found:")):
            return True
        if not step.passed and step.action in {"click", "type"} and step.selector_used:
            return True
        return False

    def _synthesise_test_case(self, goal: str) -> TestCase:
        """Ask Sonnet to convert a free-form goal into a structured TestCase.

        APEX handles login automatically before the first step runs, so the
        synthesised steps MUST start from the post-login state. Including a
        "Enter username" / "Click Sign In" step here would conflict with the
        navigator's _login() flow and produce false failures.
        """
        system = (
            "You are APEX. Convert the user's plain English testing goal into "
            "a structured test case. Return ONLY valid JSON with this schema: "
            "{ \"id\": \"APEX-AUTO\", \"title\": \"...\", \"priority\": 1-4, "
            "\"steps\": [ { \"step_number\": 1, \"action\": \"...\", \"expected_result\": \"...\" } ], "
            "\"module\": \"\", \"description\": \"\" }. "
            "3-5 steps is typical. Be concrete and selector-agnostic.\n\n"
            "CRITICAL RULES:\n"
            " - APEX handles login automatically BEFORE step 1 runs. NEVER emit a "
            "   step that says 'Open the URL', 'Enter username', 'Enter password', "
            "   'Click Sign In', or any other login form interaction. Start from "
            "   the post-login state (landing page).\n"
            " - If the user's goal IS the login itself ('verify I can log in'), "
            "   emit a single 'Verify the post-login landing page is visible' step.\n"
            " - Don't include teardown / logout steps unless the goal asks for them.\n"
            " - Each step.action should be a single concrete UI action OR a single "
            "   verification — never two actions glued together.\n\n"
            "STRONGLY PREFER ASSERTION-STYLE STEPS (verify X is visible / verify "
            "page header reads Y / verify tile Z is present) over interaction "
            "steps (click / type / select / navigate). Assertions are deterministic "
            "and reliable; interactions on rich SPAs can drift. If the goal explicitly "
            "requires interaction (e.g. 'click X then verify Y'), keep them; otherwise "
            "lean toward verification-only steps.\n\n"
            "When you emit a verification step, set ``expected_result`` to a SHORT, "
            "UNIQUE substring you'd expect to find in the post-step DOM (e.g. just "
            "'Example Portal' or 'RM' rather than a full sentence). APEX's "
            "deterministic verdict aggregator checks the post-step DOM for this "
            "text — short unique substrings produce strong PASS signals."
        )
        try:
            data = self.sonnet.reason_json(system=system, user=f"Goal: {goal}")
            tc = TestCase.from_dict(data)
            if not tc.id:
                tc.id = "APEX-AUTO"
            if not tc.title:
                tc.title = truncate(goal, 80)
            return tc
        except Exception as exc:
            self.log.error("Goal synthesis failed (%s) — using single-step fallback", exc)
            return TestCase(
                id="APEX-AUTO",
                title=truncate(goal, 80),
                steps=[TestStep(step_number=1, action=goal, expected_result="Goal achieved")],
                description=goal,
            )

    def _announce_test_case(self, tc: TestCase) -> None:
        self.console.print(
            Panel.fit(
                f"[bold cyan]{tc.id}[/bold cyan]  {tc.title}\n"
                f"Module: {tc.module or '(unspecified)'}  ·  Priority: P{tc.priority}  ·  "
                f"Steps: {len(tc.steps)}",
                title="APEX RUN",
                border_style="cyan",
            )
        )

    def _render_summary(self, result: ApexRunResult) -> None:
        log = result.execution_log
        table = Table(show_header=False, expand=False, padding=(0, 1))
        table.add_column(style="bold")
        table.add_column()
        table.add_row("Session", result.session_id)
        table.add_row("Steps", f"{log.passed_count} passed, {log.failed_count} failed of {len(log.all_steps)}")
        table.add_row("Bugs", f"{len(result.bugs_found)} (Critical: {len(result.critical_bugs)})")
        if result.security_findings:
            verdicts = sum(1 for s in result.security_findings if s.verdict == "vulnerable")
            table.add_row("Security", f"{len(result.security_findings)} probes, {verdicts} flagged")
        if result.video_findings:
            table.add_row("Video findings", str(len(result.video_findings)))
        if result.prediction_result:
            p = result.prediction_result
            table.add_row(
                "Prediction",
                f"{p.failure_probability * 100:.0f}% ({p.risk_band})",
            )
        table.add_row("Duration", f"{result.duration_seconds}s")
        table.add_row("Run JSON", result.report_json_path)
        if log.video_path:
            table.add_row("Video", log.video_path)
        if result.generated_script:
            script = result.generated_script
            table.add_row(
                "Java script",
                f"{script.file_name} (confidence {script.confidence}%, {len(script.review_comments)} review comments)",
            )
        if result.report_html_path:
            table.add_row("Dashboard", result.report_html_path)
        if result.pr_url:
            table.add_row("Azure PR", result.pr_url)
        if result.bug_ticket_urls:
            table.add_row("Bug tickets", ", ".join(result.bug_ticket_urls[:3]))
        title = "APEX RUN COMPLETE" if result.goal_achieved else "APEX RUN COMPLETE - issues found"
        border = "green" if result.goal_achieved else "yellow"
        self.console.print(Panel(table, title=title, border_style=border))
