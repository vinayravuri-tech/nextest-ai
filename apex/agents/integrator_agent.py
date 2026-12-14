"""IntegratorAgent — single entry point for all Azure DevOps interactions.

READ:
  - fetch_test_case(tc_id)        — Azure Test Plans, fixture fallback.
  - fetch_suite(plan, suite)      — Azure Test Plans suite expansion.

WRITE (Phase 5):
  - update_tfs_results(...)       — pushes step-by-step outcomes (best-effort
                                    — Azure's per-step result schema is large
                                    and team-specific; we file a single
                                    summary work-item update for now).
  - file_bug(bug, test_case)      — creates a Bug work item with attachments
                                    and links it to the originating test case.
  - raise_pr(script, test_case)   — creates a branch, commits the generated
                                    Java file, opens a PR, posts AI review.

Every write op is short-circuited when ``has_azure`` is False — runs against
fixtures don't need credentials and shouldn't get noisy "skipped" warnings.
"""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from apex.ado._http import AzureNotConfiguredError
from apex.ado.boards_client import BoardsClient
from apex.ado.pr_client import PullRequestClient
from apex.ado.repos_client import ReposClient
from apex.ado.test_plans_client import TestPlansClient
from apex.config import get_config
from apex.models.bug_finding import BugFinding
from apex.models.execution_step import ExecutionLog
from apex.models.generated_script import GeneratedScript
from apex.models.test_case import TestCase
from apex.utils.file_utils import read_json, safe_filename, truncate
from apex.utils.logger import get_logger


class IntegratorAgent:
    """All Azure DevOps operations live here."""

    def __init__(
        self,
        *,
        test_plans: Optional[TestPlansClient] = None,
        boards: Optional[BoardsClient] = None,
        repos: Optional[ReposClient] = None,
        pr_client: Optional[PullRequestClient] = None,
    ) -> None:
        self.cfg = get_config()
        self.log = get_logger("INTEGRATOR")
        self.test_plans = test_plans or TestPlansClient()
        self._boards = boards
        self._repos = repos
        self._pr = pr_client

    # ─────────────────────────────────────────────────────────────────────
    # Lazy clients (so reading fixtures doesn't construct write clients)
    # ─────────────────────────────────────────────────────────────────────
    @property
    def boards(self) -> BoardsClient:
        if self._boards is None:
            self._boards = BoardsClient()
        return self._boards

    @property
    def repos(self) -> ReposClient:
        if self._repos is None:
            self._repos = ReposClient()
        return self._repos

    @property
    def pr(self) -> PullRequestClient:
        if self._pr is None:
            self._pr = PullRequestClient(repos=self.repos)
        return self._pr

    # ─────────────────────────────────────────────────────────────────────
    # READ
    # ─────────────────────────────────────────────────────────────────────
    def fetch_test_case(self, tc_id: str) -> TestCase:
        """Fetch a TestCase, falling back to local fixtures when Azure is offline."""
        fixture_path = Path(self.cfg.fixtures_dir) / f"{tc_id}.json"
        if fixture_path.exists():
            self.log.info("Loading test case %s from fixture %s", tc_id, fixture_path)
            return TestCase.from_dict(read_json(fixture_path))

        if not self.cfg.has_azure:
            raise AzureNotConfiguredError(
                f"Test case {tc_id} not found in fixtures and Azure DevOps is not configured. "
                f"Either set AZURE_ORG/AZURE_PROJECT/AZURE_PAT in .env, or drop "
                f"a fixture at {fixture_path}."
            )

        self.log.info("Fetching test case %s from Azure DevOps", tc_id)
        return self.test_plans.fetch_test_case(tc_id)

    def fetch_suite(self, plan_id: int, suite_id: int) -> List[TestCase]:
        return self.test_plans.fetch_suite(plan_id=plan_id, suite_id=suite_id)

    # ─────────────────────────────────────────────────────────────────────
    # WRITE
    # ─────────────────────────────────────────────────────────────────────
    def update_tfs_results(self, *, test_case: TestCase, log: ExecutionLog) -> bool:
        """Best-effort summary push to TFS.

        The full per-step Test Plans schema is enterprise-specific. We stay
        defensive: post a single work-item comment on the test case with the
        run outcome + counts. Teams can extend this once their plan IDs are
        known. Returns True if the call succeeded.
        """
        if not self.cfg.has_azure:
            return False
        digits = "".join(c for c in test_case.id if c.isdigit())
        if not digits:
            return False
        try:
            from apex.ado._http import AdoSession
            session = AdoSession().ensure()
            comment = self._render_run_comment(log)
            url = f"{session.base_url}/_apis/wit/workItems/{int(digits)}/comments"
            resp = session.http().post(
                url,
                params={"api-version": "7.1-preview.4"},
                json={"text": comment},
                headers={"Content-Type": "application/json"},
                timeout=30,
            )
            if resp.ok:
                self.log.info("Posted run summary to test case #%s", digits)
                return True
            self.log.warning("Test-case comment post failed: %s",
                             self._categorise_http_status(resp.status_code, resp.text))
        except Exception as exc:
            self.log.warning("update_tfs_results failed: %s", self._categorise_ado_error(exc))
        return False

    def file_bug(self, bug: BugFinding, *, test_case: TestCase) -> str:
        if not self.cfg.has_azure:
            return ""
        try:
            return self.boards.file_bug(bug, test_case=test_case)
        except Exception as exc:
            self.log.error("file_bug failed: %s", self._categorise_ado_error(exc))
            return ""

    def raise_pr(self, *, script: GeneratedScript, test_case: TestCase, session_id: str) -> str:
        """Create a branch, commit the generated Java file, open a PR, attach review."""
        if not self.cfg.has_azure or not self.cfg.azure_repo_name:
            return ""
        branch_name = self._branch_name(test_case=test_case, session_id=session_id)
        try:
            if not self.repos.create_branch(new_branch=branch_name):
                return ""
            file_path = self._java_file_path(script.file_name)
            committed = self.repos.commit_file(
                branch=branch_name,
                file_path=file_path,
                content=script.java_source,
                message=f"APEX: add {script.class_name} ({test_case.id})",
            )
            if not committed:
                return ""

            pr_title = truncate(f"[APEX] {test_case.id} {test_case.title}", 240)
            pr_description = self._pr_description(script=script, test_case=test_case, session_id=session_id)
            web_url, pr_id = self.pr.create_pr(
                source_branch=branch_name,
                title=pr_title,
                description=pr_description,
            )
            if pr_id is not None:
                self.pr.post_review_summary(pr_id=pr_id, script=script)
            return web_url
        except Exception as exc:
            self.log.error("raise_pr failed: %s", exc)
            return ""

    # ─────────────────────────────────────────────────────────────────────
    # Helpers
    # ─────────────────────────────────────────────────────────────────────
    def _render_run_comment(self, log: ExecutionLog) -> str:
        return (
            f"<div><strong>APEX run summary</strong></div>"
            f"<p>Session {log.session_id}: {log.passed_count} of {len(log.all_steps)} step(s) passed, "
            f"{log.failed_count} failed.</p>"
            f"<p>Detailed report and screenshots are in the APEX output directory.</p>"
        )

    @staticmethod
    def _categorise_http_status(status: int, body: str) -> str:
        """Translate a non-2xx ADO response into operator guidance."""
        snippet = (body or "")[:160].replace("\n", " ")
        if status == 401:
            return (f"HTTP 401 (Unauthorized) — PAT auth was REJECTED. The token may be expired or "
                    f"have insufficient scopes. For write ops, the PAT needs 'Work Items: Read & write' "
                    f"and 'Code: Read & write'. Body: {snippet}")
        if status == 403:
            return (f"HTTP 403 (Forbidden) — PAT authenticated but lacks the area/project permission. "
                    f"Check the area-path security in Azure DevOps. Body: {snippet}")
        if status == 404:
            return f"HTTP 404 — endpoint not found. Likely an api-version mismatch for on-prem TFS. Body: {snippet}"
        return f"HTTP {status} — {snippet}"

    def _categorise_ado_error(self, exc: BaseException) -> str:
        """Make connection-level errors actionable (timeout vs DNS vs cert)."""
        text = str(exc)
        if "ConnectTimeout" in text or "connect timeout" in text:
            return ("Connect timeout to TFS. Likely corporate firewall / VPN drop. "
                    "Verify you can curl the base URL from this host. " + text[:200])
        if "ReadTimeout" in text or "read timeout" in text:
            return "Read timeout — TFS accepted the connection but didn't reply in budget. " + text[:200]
        if "CERTIFICATE_VERIFY" in text:
            return "TLS certificate verification failed — corporate root CA not trusted by Python. " + text[:200]
        if "NameResolutionError" in text or "Failed to resolve" in text:
            return "DNS failed — host unreachable from this machine. " + text[:200]
        return text[:400]

    @staticmethod
    def _branch_name(*, test_case: TestCase, session_id: str) -> str:
        slug = safe_filename(test_case.id, max_len=20)
        scenario = safe_filename(test_case.title, max_len=24)
        return f"apex/{slug}-{scenario}-{session_id[-6:]}"

    @staticmethod
    def _java_file_path(file_name: str) -> str:
        return f"src/test/java/com/example/automation/tests/apex/{file_name}"

    @staticmethod
    def _pr_description(*, script: GeneratedScript, test_case: TestCase, session_id: str) -> str:
        return (
            f"## APEX-generated test\n\n"
            f"- **Class:** `{script.class_name}`\n"
            f"- **Test case:** {test_case.id} — {test_case.title}\n"
            f"- **Module:** {test_case.module or '(unspecified)'}\n"
            f"- **APEX session:** {session_id}\n"
            f"- **Confidence:** {script.confidence}%\n"
            f"- **Review comments:** {len(script.review_comments)}\n\n"
            "Review carefully before merging. APEX wrote this from a single live execution; "
            "multi-environment validation is the reviewer's responsibility.\n"
        )
