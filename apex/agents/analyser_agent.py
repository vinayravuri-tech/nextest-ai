"""AnalyserAgent — turns failed steps and visible anomalies into BugFindings.

Per failed step or step with strong anomalies, the analyser:
  1. Loads the post-step screenshot.
  2. Asks Claude Sonnet (with vision) for a deep analysis with reasoning.
  3. Builds a BugFinding with full evidence.

Phase 1+2 only handles screenshot-based analysis. Video-level findings via
Gemini come in Phase 5; this class exposes a stub method so callers can
already wire it up.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from apex.brain.claude_sonnet import ClaudeSonnetClient
from apex.brain.claude_vision import ClaudeVisionClient
from apex.brain.prompt_library import PromptLibrary
from apex.models.bug_finding import BugFinding, VideoFinding
from apex.models.execution_step import ExecutionLog, ExecutionStep
from apex.models.test_case import TestCase
from apex.utils.file_utils import read_b64_image, truncate
from apex.utils.logger import get_logger


# How frustrating a step needs to be (UX score) to qualify as a finding even
# when the navigator marked it passed. Tuned conservatively — agents shouldn't
# manufacture bugs on minor UI quirks.
FRUSTRATION_BUG_THRESHOLD = 7.0


class AnalyserAgent:
    """Produces BugFindings from an ExecutionLog."""

    def __init__(
        self,
        *,
        sonnet: Optional[ClaudeSonnetClient] = None,
        vision: Optional[ClaudeVisionClient] = None,
    ):
        self.sonnet = sonnet or ClaudeSonnetClient()
        self.vision = vision or ClaudeVisionClient()
        self.log = get_logger("ANALYSER")

    # ─────────────────────────────────────────────────────────────────────
    # Public API
    # ─────────────────────────────────────────────────────────────────────
    def analyse(self, log: ExecutionLog, *, test_case: TestCase) -> List[BugFinding]:
        """Walk every failed/suspicious step and produce a BugFinding."""
        candidates = self._select_candidates(log)
        if not candidates:
            self.log.info("Analyser found 0 candidates — clean run")
            return []

        self.log.info("Analyser deep-diving %d candidate step(s)", len(candidates))
        bugs: List[BugFinding] = []
        for step in candidates:
            try:
                bug = self._analyse_step(step=step, test_case=test_case, log=log)
                if bug is not None:
                    bugs.append(bug)
            except Exception as exc:  # one bad step shouldn't crash analysis
                self.log.error("Analysis errored on step %d: %s", step.step_number, exc)
        return bugs

    def analyse_video(self, video_path: str) -> List[VideoFinding]:
        """Phase 5 hook — currently a no-op so callers can wire it up early."""
        if not video_path or not Path(video_path).exists():
            return []
        self.log.debug("Video analysis is a Phase 5 capability — skipping for now")
        return []

    # ─────────────────────────────────────────────────────────────────────
    # Internals
    # ─────────────────────────────────────────────────────────────────────
    def _select_candidates(self, log: ExecutionLog) -> List[ExecutionStep]:
        """Anything that failed, errored, or scored high frustration."""
        candidates: List[ExecutionStep] = []
        for step in log.all_steps:
            if not step.passed:
                candidates.append(step)
            elif step.error:
                candidates.append(step)
            elif step.frustration_score >= FRUSTRATION_BUG_THRESHOLD:
                candidates.append(step)
        return candidates

    def _analyse_step(
        self,
        *,
        step: ExecutionStep,
        test_case: TestCase,
        log: ExecutionLog,
    ) -> Optional[BugFinding]:
        screenshot_b64 = self._load_screenshot(step)
        context: Dict[str, Any] = {
            "session_id": log.session_id,
            "test_case_id": test_case.id,
            "test_case_title": test_case.title,
            "module": test_case.module,
            "url": step.url,
            "console_errors": log.console_errors[:5],
            "previous_anomalies": step.anomalies,
            "selector_used": step.selector_used,
        }

        try:
            if screenshot_b64:
                analysis = self.vision.analyse_screenshot(
                    system=PromptLibrary.DEEP_BUG_ANALYSER_SYSTEM,
                    user=PromptLibrary.user_deep_bug(step=step.to_dict(), context=context),
                    screenshot_b64=screenshot_b64,
                )
            else:
                analysis = self.sonnet.reason_json(
                    system=PromptLibrary.DEEP_BUG_ANALYSER_SYSTEM,
                    user=PromptLibrary.user_deep_bug(step=step.to_dict(), context=context),
                )
        except Exception as exc:
            self.log.error("Deep analysis call failed: %s", exc)
            # Fall back to a minimal bug record so we don't lose the signal.
            return self._fallback_bug(step=step, test_case=test_case, reason=str(exc))

        title = str(analysis.get("title") or step.description or "Unidentified failure").strip()
        bug = BugFinding(
            title=truncate(title, 100),
            description=str(analysis.get("description") or step.actual_result or step.error or ""),
            severity=str(analysis.get("severity") or "MEDIUM").upper(),
            category=str(analysis.get("category") or "UI"),
            steps_to_reproduce=[str(s) for s in (analysis.get("steps_to_reproduce") or [])],
            expected=str(analysis.get("expected") or step.expected_result),
            actual=str(analysis.get("actual") or step.actual_result),
            screenshot_path=step.screenshot_post_path or step.screenshot_path,
            affected_module=test_case.module,
            root_cause_hypothesis=str(analysis.get("root_cause_hypothesis") or ""),
            confidence=int(analysis.get("confidence") or 50),
            business_impact=str(analysis.get("business_impact") or ""),
            affected_user_pct=int(analysis.get("affected_user_pct") or 0),
            discovered_at_step=step.step_number,
        )
        self.log.info("BUG %s [%s] %s", bug.id, bug.severity, truncate(bug.title, 70))
        return bug

    def _fallback_bug(self, *, step: ExecutionStep, test_case: TestCase, reason: str) -> BugFinding:
        return BugFinding(
            title=truncate(f"Step {step.step_number} failed: {step.description}", 100),
            description=f"Deep analysis was unavailable ({reason}). Captured raw step error: {step.error or step.actual_result}",
            severity="MEDIUM",
            category="Unclassified",
            steps_to_reproduce=[s.action for s in test_case.steps[: step.step_number]],
            expected=step.expected_result,
            actual=step.actual_result or step.error,
            screenshot_path=step.screenshot_post_path or step.screenshot_path,
            affected_module=test_case.module,
            confidence=30,
            discovered_at_step=step.step_number,
        )

    def _load_screenshot(self, step: ExecutionStep) -> str:
        path = step.screenshot_post_path or step.screenshot_path
        if not path:
            return ""
        p = Path(path)
        if not p.exists():
            return ""
        try:
            return read_b64_image(p)
        except Exception as exc:
            self.log.debug("Could not load screenshot %s: %s", path, exc)
            return ""
