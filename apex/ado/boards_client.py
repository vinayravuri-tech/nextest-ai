"""Azure Boards client — creates Bug work items and links them to test cases.

Uses the JSON-Patch flavour of the work-items REST API. Screenshots are
attached via the attachments endpoint and linked to the new work item.
"""
from __future__ import annotations

import html
from pathlib import Path
from typing import Optional

from apex.ado._http import AdoSession
from apex.models.bug_finding import BugFinding
from apex.models.test_case import TestCase
from apex.utils.file_utils import truncate
from apex.utils.logger import get_logger
from apex.utils.retry import retry_api


_SEVERITY_MAP = {
    "CRITICAL": "1 - Critical",
    "HIGH": "2 - High",
    "MEDIUM": "3 - Medium",
    "LOW": "4 - Low",
}


class BoardsClient:
    """Creates Bug work items in Azure Boards."""

    def __init__(self) -> None:
        self.session = AdoSession()
        self.log = get_logger("ADO-BOARDS")

    @retry_api()
    def file_bug(self, bug: BugFinding, *, test_case: TestCase) -> str:
        """Create a Bug work item; return its web URL (or '' on failure)."""
        self.session.ensure()

        body_html = self._render_body(bug)
        ops = [
            {"op": "add", "path": "/fields/System.Title", "value": truncate(f"[APEX] {bug.title}", 240)},
            {"op": "add", "path": "/fields/System.Description", "value": body_html},
            {"op": "add", "path": "/fields/Microsoft.VSTS.TCM.ReproSteps", "value": self._render_repro(bug)},
            {"op": "add", "path": "/fields/Microsoft.VSTS.Common.Severity",
             "value": _SEVERITY_MAP.get(bug.severity, "3 - Medium")},
            {"op": "add", "path": "/fields/System.Tags", "value": "apex-generated; APEX"},
        ]
        if bug.affected_module:
            ops.append({"op": "add", "path": "/fields/System.AreaPath",
                        "value": f"{self.session.cfg.azure_project}\\{bug.affected_module}"})

        url = f"{self.session.base_url}/_apis/wit/workitems/$Bug"
        params = {"api-version": self.session.api_version}
        headers = {"Content-Type": "application/json-patch+json"}
        response = self.session.http().post(url, params=params, json=ops, headers=headers, timeout=30)
        if not response.ok:
            self.log.warning("Bug filing failed (%s): %s", response.status_code, response.text[:300])
            return ""

        payload = response.json()
        bug_id = payload.get("id")
        web_url = (payload.get("_links") or {}).get("html", {}).get("href") \
            or f"{self.session.base_url}/_workitems/edit/{bug_id}"

        # Attach the bug's screenshot, if present.
        attached = self._upload_and_link_screenshot(bug=bug, work_item_id=bug_id) if bug_id else False
        # Link to originating test case work item.
        if bug_id and test_case.id and any(c.isdigit() for c in test_case.id):
            self._link_to_test_case(work_item_id=bug_id, test_case_id=test_case.id)

        bug.azure_ticket_url = web_url
        self.log.info("Filed Bug #%s%s -> %s", bug_id, " with attachment" if attached else "", web_url)
        return web_url

    # ─────────────────────────────────────────────────────────────────────
    def _render_body(self, bug: BugFinding) -> str:
        rows = [
            ("Severity", bug.severity),
            ("Category", bug.category),
            ("Confidence", f"{bug.confidence}%"),
            ("Affected users", f"{bug.affected_user_pct}%"),
            ("Module", bug.affected_module or ""),
            ("Discovered at step", str(bug.discovered_at_step or "")),
        ]
        table = "<table>" + "".join(
            f"<tr><th>{html.escape(k)}</th><td>{html.escape(v)}</td></tr>" for k, v in rows
        ) + "</table>"
        return (
            "<div><strong>APEX-generated bug report.</strong></div>"
            f"<p>{html.escape(bug.description)}</p>"
            f"<p><strong>Expected:</strong> {html.escape(bug.expected)}</p>"
            f"<p><strong>Actual:</strong> {html.escape(bug.actual)}</p>"
            f"<p><strong>Root cause hypothesis:</strong> {html.escape(bug.root_cause_hypothesis or '(none)')}</p>"
            f"<p><strong>Business impact:</strong> {html.escape(bug.business_impact or '')}</p>"
            f"{table}"
        )

    def _render_repro(self, bug: BugFinding) -> str:
        if not bug.steps_to_reproduce:
            return "<ol><li>(no repro steps recorded)</li></ol>"
        items = "".join(f"<li>{html.escape(s)}</li>" for s in bug.steps_to_reproduce)
        return f"<ol>{items}</ol>"

    def _upload_and_link_screenshot(self, *, bug: BugFinding, work_item_id: int) -> bool:
        path = Path(bug.screenshot_path) if bug.screenshot_path else None
        if not path or not path.exists():
            return False
        try:
            params = {"fileName": path.name, "api-version": self.session.api_version}
            with path.open("rb") as fh:
                resp = self.session.http().post(
                    f"{self.session.base_url}/_apis/wit/attachments",
                    params=params,
                    data=fh.read(),
                    headers={"Content-Type": "application/octet-stream"},
                    timeout=30,
                )
            if not resp.ok:
                self.log.warning("Attachment upload failed: %s", resp.status_code)
                return False
            attachment_url = resp.json().get("url")
            patch_resp = self.session.http().patch(
                f"{self.session.base_url}/_apis/wit/workitems/{work_item_id}",
                params={"api-version": self.session.api_version},
                json=[{
                    "op": "add",
                    "path": "/relations/-",
                    "value": {
                        "rel": "AttachedFile",
                        "url": attachment_url,
                        "attributes": {"comment": "APEX evidence"},
                    },
                }],
                headers={"Content-Type": "application/json-patch+json"},
                timeout=30,
            )
            return patch_resp.ok
        except Exception as exc:
            self.log.warning("Screenshot attach failed: %s", exc)
            return False

    def _link_to_test_case(self, *, work_item_id: int, test_case_id: str) -> None:
        digits = "".join(c for c in test_case_id if c.isdigit())
        if not digits:
            return
        try:
            self.session.http().patch(
                f"{self.session.base_url}/_apis/wit/workitems/{work_item_id}",
                params={"api-version": self.session.api_version},
                json=[{
                    "op": "add",
                    "path": "/relations/-",
                    "value": {
                        "rel": "System.LinkTypes.Related",
                        "url": f"{self.session.base_url}/_apis/wit/workitems/{int(digits)}",
                        "attributes": {"comment": "APEX-discovered bug for this test case"},
                    },
                }],
                headers={"Content-Type": "application/json-patch+json"},
                timeout=30,
            )
        except Exception as exc:
            self.log.debug("Test-case link attach failed: %s", exc)
