"""Azure DevOps / Test Plans read client.

Works against both Azure DevOps Services (cloud, ``dev.azure.com``) and
Azure DevOps Server / TFS (on-prem, ``<host>/tfs/<collection>``). The
distinction lives in ``AdoSession`` — this client just consumes the base
URL it provides.

We use the REST API directly rather than the ``azure-devops`` Python SDK
for two reasons:
  1. The SDK is large and has heavy transitive deps; for read-only test
     case fetch the REST surface is small and stable.
  2. Direct REST calls are easier to mock in unit tests.

Test cases in Azure DevOps are work items of type "Test Case". The steps
field is XML serialised inside the ``Microsoft.VSTS.TCM.Steps`` field.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional
from xml.etree import ElementTree as ET

from apex.ado._http import AdoSession
from apex.models.test_case import TestCase, TestStep
from apex.utils.logger import get_logger
from apex.utils.retry import retry_api


_TAG_STRIP_RE = re.compile(r"<[^>]+>")


def _strip_html(html: str) -> str:
    if not html:
        return ""
    text = _TAG_STRIP_RE.sub(" ", html)
    return " ".join(text.split())


# Re-export so existing imports (``from apex.ado.test_plans_client import
# AzureNotConfiguredError``) keep working after the refactor.
from apex.ado._http import AzureNotConfiguredError  # noqa: E402,F401


class TestPlansClient:
    """Minimal REST client for Azure Test Plans / Work Items."""

    def __init__(self) -> None:
        self.session = AdoSession()
        self.log = get_logger("ADO-TFS")

    @property
    def base_url(self) -> str:
        return self.session.base_url

    @property
    def api_version(self) -> str:
        return self.session.api_version

    def _ensure_configured(self) -> None:
        self.session.ensure()

    # ─────────────────────────────────────────────────────────────────────
    # Public API
    # ─────────────────────────────────────────────────────────────────────
    @retry_api()
    def fetch_test_case(self, tc_id: str) -> TestCase:
        """Fetch a single test case work item and parse it into a TestCase."""
        self._ensure_configured()
        numeric_id = self._numeric_id(tc_id)
        url = f"{self.base_url}/_apis/wit/workitems/{numeric_id}"
        params = {"$expand": "fields", "api-version": self.api_version}
        response = self.session.http().get(url, params=params, timeout=30)
        response.raise_for_status()
        return self._parse_work_item(response.json(), original_id=tc_id)

    @retry_api()
    def fetch_suite(self, plan_id: int, suite_id: int) -> List[TestCase]:
        """Fetch every test case in a suite. Returns a list."""
        self._ensure_configured()
        url = f"{self.base_url}/_apis/testplan/Plans/{plan_id}/Suites/{suite_id}/TestCase"
        params = {"api-version": self.api_version}
        response = self.session.http().get(url, params=params, timeout=30)
        response.raise_for_status()
        items = response.json().get("value", [])
        cases: List[TestCase] = []
        for entry in items:
            wi = entry.get("workItem") or {}
            wi_id = wi.get("id")
            if wi_id:
                try:
                    cases.append(self.fetch_test_case(str(wi_id)))
                except Exception as exc:
                    self.log.warning("Failed to fetch TC #%s: %s", wi_id, exc)
        return cases

    # ─────────────────────────────────────────────────────────────────────
    # Parsing helpers
    # ─────────────────────────────────────────────────────────────────────
    @staticmethod
    def _numeric_id(tc_id: str) -> int:
        digits = "".join(ch for ch in tc_id if ch.isdigit())
        if not digits:
            raise ValueError(f"Could not extract numeric id from {tc_id!r}")
        return int(digits)

    def _parse_work_item(self, payload: Dict[str, Any], *, original_id: str) -> TestCase:
        fields = payload.get("fields", {}) or {}
        wi_id = str(payload.get("id", original_id))

        title = str(fields.get("System.Title") or "")
        priority = int(fields.get("Microsoft.VSTS.Common.Priority") or 3)
        area_path = str(fields.get("System.AreaPath") or "")
        module = area_path.split("\\")[-1] if area_path else ""
        description_html = str(fields.get("System.Description") or "")

        steps_xml = fields.get("Microsoft.VSTS.TCM.Steps") or ""
        steps = self._parse_steps(steps_xml)

        return TestCase(
            id=wi_id,
            title=title,
            priority=priority,
            steps=steps,
            module=module,
            description=_strip_html(description_html),
        )

    def _parse_steps(self, steps_xml: str) -> List[TestStep]:
        if not steps_xml:
            return []
        try:
            root = ET.fromstring(steps_xml)
        except ET.ParseError as exc:
            self.log.warning("Could not parse steps XML: %s", exc)
            return []

        steps: List[TestStep] = []
        # Each step is a <step> with two <parameterizedString> children:
        # the first is the action, the second is the expected result.
        for idx, step_el in enumerate(root.findall(".//step"), start=1):
            param_strings = step_el.findall("parameterizedString")
            action = _strip_html(_inner_text(param_strings[0])) if param_strings else ""
            expected = _strip_html(_inner_text(param_strings[1])) if len(param_strings) > 1 else ""
            steps.append(TestStep(step_number=idx, action=action, expected_result=expected))
        return steps


def _inner_text(element: Optional[ET.Element]) -> str:
    if element is None:
        return ""
    return "".join(element.itertext())
