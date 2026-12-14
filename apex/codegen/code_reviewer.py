"""CodeReviewer — AI review pass over generated Java.

Calls Sonnet with the CODE_REVIEWER prompt and parses a structured JSON
review into ``ReviewComment`` records that attach to the GeneratedScript.

Also runs a small set of deterministic local checks (Thread.sleep present?
package line matches?) that don't need a model — those run first so we
short-circuit obvious problems even if the AI review fails.
"""
from __future__ import annotations

import re
from typing import List, Optional

from apex.brain.claude_sonnet import ClaudeSonnetClient
from apex.brain.prompt_library import PromptLibrary
from apex.models.generated_script import GeneratedScript, ReviewComment
from apex.utils.logger import get_logger


_THREAD_SLEEP_RE = re.compile(r"\bThread\.sleep\b")
_EXPECTED_PACKAGE = "package com.example.automation.tests.apex;"
_BASE_TEST_RE = re.compile(r"\bextends\s+BaseTest\b")
_TESTNG_TEST_RE = re.compile(r"@Test\b")


class CodeReviewer:
    """AI + deterministic review of a generated Java script."""

    def __init__(self, *, sonnet: Optional[ClaudeSonnetClient] = None):
        self.sonnet = sonnet or ClaudeSonnetClient()
        self.log = get_logger("CODER-REVIEW")

    def review(self, script: GeneratedScript) -> GeneratedScript:
        comments: List[ReviewComment] = list(self._local_checks(script))
        comments.extend(self._ai_review(script))

        # Re-score confidence using the review verdict.
        script.review_comments = comments
        blockers = sum(1 for c in comments if c.severity == "blocker")
        majors = sum(1 for c in comments if c.severity == "major")
        adjusted = script.confidence - 25 * blockers - 8 * majors
        script.confidence = max(0, min(100, adjusted))

        self.log.info(
            "Code review complete: %d comments (%d blocker, %d major), confidence %d%%",
            len(comments), blockers, majors, script.confidence,
        )
        return script

    # ─────────────────────────────────────────────────────────────────────
    # Deterministic local checks
    # ─────────────────────────────────────────────────────────────────────
    def _local_checks(self, script: GeneratedScript) -> List[ReviewComment]:
        comments: List[ReviewComment] = []
        source = script.java_source

        if _THREAD_SLEEP_RE.search(source):
            comments.append(ReviewComment(
                line_reference="any Thread.sleep call",
                severity="blocker",
                comment="Generated code contains Thread.sleep; the team's convention is WebDriverWait only.",
                suggestion="Replace with `wait.until(ExpectedConditions...)` or a page-object-level condition.",
            ))

        if _EXPECTED_PACKAGE not in source:
            comments.append(ReviewComment(
                line_reference="package declaration",
                severity="major",
                comment=f"Package does not match the APEX target ({_EXPECTED_PACKAGE}).",
                suggestion=f"Replace the package line with: {_EXPECTED_PACKAGE}",
            ))

        if not _BASE_TEST_RE.search(source):
            comments.append(ReviewComment(
                line_reference="class declaration",
                severity="major",
                comment="Generated class does not extend BaseTest. The project convention is to share driver/wait via BaseTest.",
                suggestion="Add `extends BaseTest` and remove any local driver/wait initialization.",
            ))

        if not _TESTNG_TEST_RE.search(source):
            comments.append(ReviewComment(
                line_reference="test method",
                severity="blocker",
                comment="No @Test annotation found — this class would not be picked up by TestNG.",
                suggestion="Annotate the test method with @Test and provide a description.",
            ))

        return comments

    # ─────────────────────────────────────────────────────────────────────
    # AI review
    # ─────────────────────────────────────────────────────────────────────
    def _ai_review(self, script: GeneratedScript) -> List[ReviewComment]:
        try:
            payload = self.sonnet.reason_json(
                system=PromptLibrary.CODE_REVIEWER_SYSTEM,
                user=PromptLibrary.user_code_reviewer(
                    java_source=script.java_source,
                    conventions=script.conventions_used,
                ),
                max_tokens=2048,
            )
        except Exception as exc:
            self.log.warning("AI code review failed (keeping local checks only): %s", exc)
            return []

        raw_comments = payload.get("comments") or []
        result: List[ReviewComment] = []
        for entry in raw_comments:
            if not isinstance(entry, dict):
                continue
            severity = str(entry.get("severity") or "info").lower()
            if severity not in {"blocker", "major", "minor", "info"}:
                severity = "info"
            result.append(ReviewComment(
                line_reference=str(entry.get("line_reference") or ""),
                severity=severity,
                comment=str(entry.get("comment") or ""),
                suggestion=str(entry.get("suggestion") or ""),
            ))
        return result
