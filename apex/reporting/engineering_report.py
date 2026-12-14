"""Engineering report — full technical detail per bug."""
from __future__ import annotations

from typing import Any, Dict

from apex.brain.prompt_library import PromptLibrary
from apex.reporting._base_report import BaseReportWriter


class EngineeringReportWriter(BaseReportWriter):
    component = "REPORTER-ENG"
    max_tokens = 3000
    temperature = 0.2

    @property
    def system_prompt(self) -> str:
        return PromptLibrary.ENGINEERING_REPORT_SYSTEM

    def build_user(self, run_dict: Dict[str, Any]) -> str:
        return PromptLibrary.user_engineering_report(run_dict)

    def fallback(self, run_dict: Dict[str, Any]) -> str:
        bugs = run_dict.get("bugs_found", []) or []
        if not bugs:
            return "## Engineering report\n\nNo bugs detected during this run."
        lines = ["## Engineering report (offline fallback)\n"]
        for bug in bugs:
            lines.append(f"### [{bug.get('severity')}] {bug.get('title')}\n")
            lines.append(f"**Category:** {bug.get('category')}  |  **Confidence:** {bug.get('confidence')}%  |  **Module:** {bug.get('affected_module')}\n")
            lines.append(f"**Expected:** {bug.get('expected') or '(not captured)'}\n")
            lines.append(f"**Actual:** {bug.get('actual') or '(not captured)'}\n")
            lines.append(f"**Root cause hypothesis:** {bug.get('root_cause_hypothesis') or '(none)'}\n")
            steps = bug.get('steps_to_reproduce') or []
            if steps:
                lines.append("**Repro:**\n")
                for i, step in enumerate(steps, 1):
                    lines.append(f"  {i}. {step}")
            lines.append("")
        return "\n".join(lines)
