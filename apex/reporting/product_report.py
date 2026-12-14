"""Product report — UX/persona impact for PMs and BAs."""
from __future__ import annotations

from typing import Any, Dict

from apex.brain.prompt_library import PromptLibrary
from apex.reporting._base_report import BaseReportWriter


class ProductReportWriter(BaseReportWriter):
    component = "REPORTER-PROD"
    max_tokens = 1800
    temperature = 0.4

    @property
    def system_prompt(self) -> str:
        return PromptLibrary.PRODUCT_REPORT_SYSTEM

    def build_user(self, run_dict: Dict[str, Any]) -> str:
        return PromptLibrary.user_product_report(run_dict)

    def fallback(self, run_dict: Dict[str, Any]) -> str:
        bugs = run_dict.get("bugs_found", []) or []
        tc = run_dict.get("test_case", {}) or {}
        if not bugs:
            return (
                "## Product report\n\n"
                f"No user-facing issues observed during the **{tc.get('title')}** flow."
            )
        # Average frustration across the executed steps gives a directional UX read.
        steps = (run_dict.get("execution_log") or {}).get("steps", []) or []
        if steps:
            avg = sum(float(s.get("frustration_score") or 0) for s in steps) / len(steps)
        else:
            avg = 0.0
        lines = [
            "## Product report (offline fallback)\n",
            f"Flow tested: **{tc.get('title')}**.\n",
            f"Average UX frustration score across executed steps: **{avg:.1f}/10**.\n",
            f"Issues observed: {len(bugs)}. Review the engineering report for details.",
        ]
        return "\n".join(lines)
