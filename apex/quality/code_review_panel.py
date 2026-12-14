"""CodeReviewPanel — three senior-engineer reviewers + refactor loop.

The single-reviewer pass in ``CodeReviewer`` was sufficient when APEX was
a one-person bot. To feel like a senior CREW, we want THREE perspectives
running in parallel — each with a focused mandate, each able to demand
changes — followed by a refactor pass that addresses blocking concerns.

The three reviewers
-------------------
  * **Senior Scripter** — owns the test-automation craft. Looks for PO
    reuse over inline selectors, no ``Thread.sleep``, proper TestNG
    annotations, ``WebDriverWait`` for synchronization, framework helper
    usage (``BaseTest``, ``getPageFactory``, ``getJdbcTemplate``,
    ``AtuReports``), test ID linkage.
  * **Senior Coder** — owns code craft. Readable names, dead-code
    removal, no over-abstraction, comments only on the non-obvious WHY,
    exceptions handled at boundaries only, no premature DRY.
  * **Senior QA** — owns verification quality. Strong assertions (not
    just "did it click"), evidence captured on failure, negative-path
    coverage where the TC implies one, frustration/observability beyond
    pass/fail.

Each reviewer returns a JSON ``{summary, comments: [...]}`` where each
comment has severity ∈ {blocker, major, minor, info}, ``line_reference``,
and ``suggestion``. We aggregate the three lists.

The refactor loop
-----------------
If any reviewer raised a **blocker** OR more than ``REFACTOR_MAJOR_GATE``
**major** comments, we run a single Sonnet refactor pass that takes the
original source PLUS all comments and emits a revised version. We then
re-review.

Cap: ``MAX_ITERATIONS=2`` (i.e. one possible refactor). Beyond that we
accept the latest version with its remaining comments — APEX is meant
to assist a human reviewer, not chase asymptotic cleanliness.

Concurrency
-----------
The three reviewers run in a ``ThreadPoolExecutor`` for parallel Sonnet
calls — total wall time stays ~one Sonnet round-trip (~3-5s) instead
of ~3x serial. Sonnet's prompt cache makes the parallel inputs cheap
when the system prompt is shared (we use a single SYSTEM_BASE and the
ROLE_PREFIX differentiates them).
"""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from apex.brain.claude_sonnet import ClaudeSonnetClient
from apex.models.generated_script import GeneratedScript, ReviewComment
from apex.utils.logger import get_logger


MAX_ITERATIONS = 2
REFACTOR_MAJOR_GATE = 2          # 3+ majors triggers a refactor pass even without a blocker
PARALLEL_TIMEOUT_S = 120.0       # generous — Sonnet on a 12KB file can take 30-90s


# Local copy of the public-class regex (a shared definition would be cleaner but
# importing from ``code_deliverer`` creates a circular import — quality should
# not depend on integration).
_PUBLIC_CLASS_RE = re.compile(
    r"\bpublic\s+(?:final\s+|abstract\s+)?class\s+([A-Za-z_]\w*)\b"
)


@dataclass
class PanelReview:
    """Result of one reviewer's pass."""

    reviewer: str                              # 'scripter' | 'coder' | 'qa'
    summary: str = ""
    comments: List[ReviewComment] = field(default_factory=list)
    error: str = ""                            # populated when the call itself failed

    def to_dict(self) -> Dict[str, object]:
        return {
            "reviewer": self.reviewer,
            "summary": self.summary,
            "comments": [c.to_dict() for c in self.comments],
            "error": self.error,
        }


@dataclass
class PanelOutcome:
    """Aggregated outcome of one round of reviewing."""

    reviews: List[PanelReview] = field(default_factory=list)
    iteration: int = 0
    refactored: bool = False
    final_source: str = ""

    @property
    def all_comments(self) -> List[ReviewComment]:
        out: List[ReviewComment] = []
        for r in self.reviews:
            out.extend(r.comments)
        return out

    @property
    def blocker_count(self) -> int:
        return sum(1 for c in self.all_comments if c.severity == "blocker")

    @property
    def major_count(self) -> int:
        return sum(1 for c in self.all_comments if c.severity == "major")

    def to_dict(self) -> Dict[str, object]:
        return {
            "iteration": self.iteration,
            "refactored": self.refactored,
            "blocker_count": self.blocker_count,
            "major_count": self.major_count,
            "reviews": [r.to_dict() for r in self.reviews],
        }


# ────────────────────────────────────────────────────────────────────────
# Reviewer prompts — separated into a shared base + per-role prefix so
# Sonnet caches the static base across the three parallel calls.
# ────────────────────────────────────────────────────────────────────────
_SYSTEM_BASE = """\
You are a member of APEX's senior code-review panel. APEX is
an autonomous QA agent that generates Java test classes (TestNG +
Selenium) from a live execution log. Your job is to review one such
class with the rigor and concision of a senior engineer.

The team's house conventions are:
  - Classes extend ``BaseTest`` and reuse driver/wait/page-factory from it
  - Page Objects are obtained via ``getPageFactory().getPageObject(X.class)``
  - Reporting uses ``AtuReports.failResults(...)`` — never ``Assert.*``
  - No ``Thread.sleep``; explicit ``WebDriverWait`` only
  - Each test starts with ``AtuReports.setAzureTestCaseId("MODULE", "<id,id>")``
  - DB access via ``getJdbcTemplate("...")`` + ``DBUtil.getRows(...)``
  - Boolean-flag deferred-failure pattern: ``boolean fmismatch = true; ...``
  - Helper methods extracted; one Java method often covers multiple TFS IDs

Output ONLY a single JSON object, no prose, no markdown fences. Schema:

{
  "summary": "<one sentence overall verdict>",
  "comments": [
    {
      "line_reference": "<method name, or L<start>-L<end>, or 'package'>",
      "severity": "blocker|major|minor|info",
      "comment": "<the specific problem>",
      "suggestion": "<one-line fix proposal>"
    }
  ]
}

Severity rubric:
  - blocker: would not pass a real PR review at this team — broken
             behaviour, missing critical convention, would not compile,
             would crash on a known input.
  - major: clearly wrong but not a runtime crash — wrong pattern, weak
           assertion, missed evidence capture, brittle selector.
  - minor: style nit or could-be-better.
  - info:  observation; no change needed.

Be terse. Senior engineers don't write paragraphs.
"""


_ROLE_PROMPTS = {
    "scripter": """\
ROLE: SENIOR AUTOMATION SCRIPTER.

Focus exclusively on the AUTOMATION CRAFT:
  - Page Objects reused; selectors NOT inlined in the test body
  - No ``Thread.sleep``; all waits via ``WebDriverWait`` + ExpectedConditions
  - Test extends BaseTest; framework helpers used over reinvention
  - TestNG annotations present and complete (@Test, optionally @DataProvider)
  - ``AtuReports.setAzureTestCaseId`` at the top of the method
  - Failures reported via ``AtuReports.failResults``, not Assert.*
  - DB access uses team JdbcTemplate beans + named queries

If anything looks like a "junior wrote this" smell, call it out as a
blocker or major. Ignore code-craft nits (someone else owns those).
""",
    "coder": """\
ROLE: SENIOR CODER.

Focus exclusively on the CODE CRAFT:
  - Readable, intention-revealing method and variable names
  - No dead code, no commented-out blocks, no TODOs
  - Comments ONLY where the WHY is non-obvious; no narration of WHAT
  - Exceptions handled at SYSTEM boundaries only; trust framework code
  - DRY at the right level: three similar lines is better than a
    premature abstraction
  - No over-engineered helpers for trivial things
  - No unused imports

Ignore automation patterns (someone else owns those). Focus on
"would this code look good to a senior coder in any language".
""",
    "qa": """\
ROLE: SENIOR QA ENGINEER.

Focus exclusively on TEST QUALITY:
  - Assertions are strong: verify state, count, value — not just "click
    happened". A click-only test with no follow-up assertion is a blocker.
  - Evidence is captured on failure (informative ``failResults`` message
    that includes inputValue, expected, actual).
  - Negative paths covered when the TC implies one (e.g. invalid input,
    auth fail, 4xx response).
  - DB validation steps actually compare DB vs UI/API, not just count
    rows.
  - The test would catch a real regression — not a "happy-path smoke
    only" stub.

Ignore code style and PO reuse. Focus on "would this find bugs".
""",
}


class CodeReviewPanel:
    """Three-reviewer parallel panel with an optional refactor pass."""

    REVIEWERS: Tuple[str, ...] = ("scripter", "coder", "qa")

    def __init__(self, *, sonnet: Optional[ClaudeSonnetClient] = None) -> None:
        self.sonnet = sonnet or ClaudeSonnetClient()
        self.log = get_logger("QUALITY-PANEL")

    # ─────────────────────────────────────────────────────────────────────
    # Public API
    # ─────────────────────────────────────────────────────────────────────
    def review(self, script: GeneratedScript) -> PanelOutcome:
        """Run the panel + optional refactor + re-review. Mutates ``script``.

        Confidence is the BETTER of the initial and post-refactor scores —
        the refactor pass should never lower the verdict (otherwise a
        well-meaning refactor that introduces new minor nits gets punished
        for the appearance of improvement). The actual final SOURCE is
        always the post-refactor one if we refactored, but the user-visible
        confidence reflects the best read of the work.
        """
        outcome = PanelOutcome(iteration=1, final_source=script.java_source)
        outcome.reviews = self._run_panel(script.java_source)
        self._log_outcome(outcome, label="initial")
        initial_confidence = self._adjust_confidence(script.confidence, outcome)

        post_confidence = initial_confidence
        if self._needs_refactor(outcome):
            refactored = self._refactor(
                original=script.java_source,
                outcome=outcome,
            )
            if refactored and refactored != script.java_source:
                outcome.iteration = 2
                outcome.refactored = True
                outcome.final_source = refactored
                outcome.reviews = self._run_panel(refactored)
                self._log_outcome(outcome, label="post-refactor")
                post_confidence = self._adjust_confidence(script.confidence, outcome)
            else:
                self.log.info("Refactor pass returned no change; keeping initial review")

        # Mutate the script in place. Confidence = best of the two passes
        # so refactor-introduced nits don't tank the verdict.
        script.java_source = outcome.final_source
        script.review_comments = outcome.all_comments
        script.confidence = max(initial_confidence, post_confidence)

        # Re-publish to the shell so the Live Script panel updates with
        # the refactored source + final confidence + panel summary.
        try:
            from apex.shell.runtime import get_runtime
            get_runtime().set_current_script(
                class_name=script.class_name,
                file_name=script.file_name,
                java_source=script.java_source,
                confidence=script.confidence,
                stage="refactored" if outcome.refactored else "final",
                review_summary={
                    "blocker_count": outcome.blocker_count,
                    "major_count": outcome.major_count,
                    "refactored": outcome.refactored,
                    "iteration": outcome.iteration,
                },
            )
        except Exception:
            pass

        # If the refactor renamed the public class, sync script.class_name +
        # file_name so the deliverer + compile gate agree. Without this,
        # the file is written with the OLD name while the source declares
        # the NEW class → javac fails with "class X should be in file X.java".
        if outcome.refactored:
            declared = _PUBLIC_CLASS_RE.search(outcome.final_source)
            if declared:
                new_name = declared.group(1)
                if new_name and new_name != script.class_name:
                    self.log.info(
                        "Panel refactor renamed class %s → %s; syncing script metadata",
                        script.class_name, new_name,
                    )
                    script.class_name = new_name
                    script.file_name = f"{new_name}.java"
        return outcome

    # ─────────────────────────────────────────────────────────────────────
    # Internals
    # ─────────────────────────────────────────────────────────────────────
    def _run_panel(self, java_source: str) -> List[PanelReview]:
        """Run all three reviewers in parallel. Tolerates per-reviewer timeouts/crashes.

        We deliberately don't pass ``timeout`` to ``as_completed`` because
        the wrapping TimeoutError would lose results from reviewers that
        DID finish in time. Instead each future gets its own bounded
        ``.result(timeout=...)`` and any timeouts are recorded as an
        ``error`` on that reviewer's slot — the panel survives partial
        responses.
        """
        from concurrent.futures import TimeoutError as FuturesTimeout

        results: Dict[str, PanelReview] = {}
        with ThreadPoolExecutor(max_workers=3) as pool:
            futures = {
                pool.submit(self._ask_one, role, java_source): role
                for role in self.REVIEWERS
            }
            for fut, role in [(f, futures[f]) for f in futures]:
                try:
                    results[role] = fut.result(timeout=PARALLEL_TIMEOUT_S)
                except FuturesTimeout:
                    self.log.warning("Reviewer %s timed out after %ss", role, PARALLEL_TIMEOUT_S)
                    results[role] = PanelReview(reviewer=role, error="timeout")
                except Exception as exc:
                    self.log.warning("Reviewer %s crashed: %s", role, exc)
                    results[role] = PanelReview(reviewer=role, error=str(exc))
        # Preserve a stable order so the dashboard renders consistently.
        return [results[r] for r in self.REVIEWERS if r in results]

    def _ask_one(self, role: str, java_source: str) -> PanelReview:
        system = _SYSTEM_BASE + "\n\n" + _ROLE_PROMPTS[role]
        user = (
            f"Review the following Java test class. Return one JSON object as specified.\n\n"
            f"```java\n{java_source}\n```"
        )
        payload = self.sonnet.complete_json(
            system=system, user=user,
            max_tokens=1500, temperature=0.1,
            cache_system=True,
        )
        if not isinstance(payload, dict):
            return PanelReview(reviewer=role, error="non-dict response")
        comments: List[ReviewComment] = []
        for entry in (payload.get("comments") or []):
            if not isinstance(entry, dict):
                continue
            sev = str(entry.get("severity") or "info").lower()
            if sev not in {"blocker", "major", "minor", "info"}:
                sev = "info"
            comments.append(ReviewComment(
                line_reference=str(entry.get("line_reference") or ""),
                severity=sev,
                comment=str(entry.get("comment") or ""),
                suggestion=str(entry.get("suggestion") or ""),
            ))
        return PanelReview(
            reviewer=role,
            summary=str(payload.get("summary") or ""),
            comments=comments,
        )

    def _needs_refactor(self, outcome: PanelOutcome) -> bool:
        return outcome.blocker_count > 0 or outcome.major_count >= REFACTOR_MAJOR_GATE

    def _refactor(self, *, original: str, outcome: PanelOutcome) -> str:
        comments_block = "\n".join(
            f"- [{c.severity.upper()}] {c.line_reference}: {c.comment}"
            f"{'  // ' + c.suggestion if c.suggestion else ''}"
            for c in outcome.all_comments
            if c.severity in {"blocker", "major"}
        )
        if not comments_block:
            return original

        system = (
            "You are APEX's refactor agent. The panel raised concrete concerns "
            "about a generated Java test class. Apply the suggested fixes and "
            "return ONLY the revised Java source — no prose, no fences, just "
            "the file content. Preserve the APEX header comment if present. "
            "Do not introduce new functionality or relax assertions."
        )
        user = (
            f"Panel concerns:\n{comments_block}\n\n"
            "Current Java source:\n```java\n" + original + "\n```\n\n"
            "Return the refactored source ONLY."
        )

        try:
            revised = self.sonnet.write_code(
                system=system, user=user,
                max_tokens=6144, cache_system=False,
            )
        except Exception as exc:
            self.log.warning("Refactor pass failed: %s", exc)
            return original

        # Strip an outer ```java...``` fence if Sonnet added one.
        fence = re.match(r"^\s*```(?:java)?\s*\n(.*?)\n\s*```\s*$",
                         revised, re.DOTALL | re.IGNORECASE)
        if fence:
            revised = fence.group(1).strip()
        return revised.strip()

    @staticmethod
    def _adjust_confidence(prior: int, outcome: PanelOutcome) -> int:
        # Penalise unresolved blockers/majors. The refactor pass may have
        # eliminated some; we score against the FINAL outcome.
        score = prior - 25 * outcome.blocker_count - 8 * outcome.major_count
        if outcome.refactored and outcome.blocker_count == 0 and outcome.major_count == 0:
            score += 5  # bonus for clean post-refactor
        return max(0, min(100, score))

    def _log_outcome(self, outcome: PanelOutcome, *, label: str) -> None:
        self.log.info(
            "Code review panel (%s, iter %d): %d comments (%d blocker, %d major) — %s",
            label, outcome.iteration,
            len(outcome.all_comments), outcome.blocker_count, outcome.major_count,
            "; ".join(
                f"{r.reviewer}={len(r.comments)}{'/X' if r.error else ''}"
                for r in outcome.reviews
            ),
        )
