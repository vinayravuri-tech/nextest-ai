"""Azure Pull Requests client.

Creates a PR from an APEX-generated branch and (optionally) posts the
AI code review as the PR's first comment thread.
"""
from __future__ import annotations

from typing import List, Optional

from apex.ado._http import AdoSession
from apex.ado.repos_client import ReposClient
from apex.models.generated_script import GeneratedScript, ReviewComment
from apex.utils.logger import get_logger
from apex.utils.retry import retry_api


class PullRequestClient:
    """Create PRs and post review threads."""

    def __init__(self, *, repos: Optional[ReposClient] = None) -> None:
        self.session = AdoSession()
        self.log = get_logger("ADO-PR")
        self.repos = repos or ReposClient()

    @retry_api()
    def create_pr(
        self,
        *,
        source_branch: str,
        title: str,
        description: str,
        target_branch: Optional[str] = None,
    ) -> tuple[str, Optional[int]]:
        """Open a PR. Returns (web_url, pr_id). web_url is '' on failure."""
        self.session.ensure()
        repo_id = self.repos.get_repo_id()
        target = target_branch or self.session.cfg.azure_target_branch
        url = f"{self.session.base_url}/_apis/git/repositories/{repo_id}/pullrequests"
        params = {"api-version": self.session.api_version}
        payload = {
            "sourceRefName": f"refs/heads/{source_branch}",
            "targetRefName": f"refs/heads/{target}",
            "title": title,
            "description": description,
            "labels": [{"name": "apex-generated"}],
        }
        resp = self.session.http().post(url, params=params, json=payload, timeout=30)
        if not resp.ok:
            self.log.warning("PR creation failed (%s): %s", resp.status_code, resp.text[:300])
            return "", None
        data = resp.json()
        pr_id = data.get("pullRequestId")
        web_url = (
            f"{self.session.base_url}/_git/{self.session.cfg.azure_repo_name}"
            f"/pullrequest/{pr_id}"
        )
        self.log.info("Opened PR #%s -> %s", pr_id, web_url)
        return web_url, pr_id

    # ─────────────────────────────────────────────────────────────────────
    @retry_api()
    def post_review_summary(self, *, pr_id: int, script: GeneratedScript) -> bool:
        """Post the AI review as a single PR comment thread."""
        repo_id = self.repos.get_repo_id()
        url = (
            f"{self.session.base_url}/_apis/git/repositories/{repo_id}"
            f"/pullrequests/{pr_id}/threads"
        )
        params = {"api-version": self.session.api_version}
        body = self._render_review_body(script.review_comments, confidence=script.confidence)
        payload = {
            "comments": [{"parentCommentId": 0, "content": body, "commentType": "text"}],
            "status": "active",
        }
        resp = self.session.http().post(url, params=params, json=payload, timeout=30)
        if not resp.ok:
            self.log.warning("Review thread post failed (%s): %s", resp.status_code, resp.text[:300])
            return False
        return True

    @staticmethod
    def _render_review_body(comments: List[ReviewComment], *, confidence: int) -> str:
        if not comments:
            return f"**APEX automated review** — confidence {confidence}%. No issues raised."
        lines = [f"**APEX automated review** — confidence {confidence}%.\n"]
        for c in comments:
            lines.append(f"- **{c.severity.upper()}** `{c.line_reference}` — {c.comment}")
            if c.suggestion:
                lines.append(f"  - _Suggestion:_ {c.suggestion}")
        return "\n".join(lines)
