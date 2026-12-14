"""ScriptGenerator — produces a Java TestNG test class via Sonnet.

The generator does three things:
  1. Builds an APEX header comment block (session + test case context) so the
     PR reviewer sees provenance at a glance.
  2. Calls Sonnet with the JAVA_GENERATION prompt + conventions + execution log.
  3. Post-processes the response: trims accidental markdown fences, ensures
     the package declaration is present, and inserts the APEX header if Sonnet
     omitted it.

Class naming follows the spec: ``Apex{Feature}{Scenario}Test`` where Feature
and Scenario are derived from the test case module + title.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from apex.brain.claude_sonnet import ClaudeSonnetClient
from apex.brain.prompt_library import PromptLibrary
from apex.models.bug_finding import BugFinding
from apex.models.execution_step import ExecutionLog
from apex.models.generated_script import GeneratedScript
from apex.models.test_case import TestCase
from apex.utils.logger import get_logger


_FENCE_RE = re.compile(r"^\s*```(?:java)?\s*\n(.*?)\n\s*```\s*$", re.DOTALL | re.IGNORECASE)
_NON_ALNUM_RE = re.compile(r"[^A-Za-z0-9]+")
_PACKAGE_LINE = "package com.example.automation.tests.apex;"
_PUBLIC_CLASS_RE = re.compile(
    r"\bpublic\s+(?:final\s+|abstract\s+)?class\s+([A-Za-z_]\w*)\b"
)


class ScriptGenerator:
    """Produces a single ``GeneratedScript`` from a run's evidence."""

    def __init__(self, *, sonnet: Optional[ClaudeSonnetClient] = None):
        self.sonnet = sonnet or ClaudeSonnetClient()
        self.log = get_logger("CODER-GEN")

    # ─────────────────────────────────────────────────────────────────────
    # Public API
    # ─────────────────────────────────────────────────────────────────────
    def generate(
        self,
        *,
        test_case: TestCase,
        execution_log: ExecutionLog,
        bugs: List[BugFinding],
        conventions: str,
        session_id: str,
        nearest_samples: Optional[List[Dict[str, str]]] = None,
        page_objects: Optional[List[Dict[str, Any]]] = None,
        training_pairs: Optional[List[Dict[str, Any]]] = None,
        team_style_guide: str = "",
    ) -> GeneratedScript:
        class_name = self._class_name(test_case)
        header = self._apex_header(test_case=test_case, session_id=session_id, class_name=class_name)

        try:
            raw = self.sonnet.write_code(
                system=PromptLibrary.JAVA_GENERATION_SYSTEM,
                user=PromptLibrary.user_java_generation(
                    test_case_dict=test_case.to_dict(),
                    execution_log_dict=execution_log.to_dict(),
                    bugs=[b.to_dict() for b in bugs],
                    conventions=conventions,
                    nearest_samples=nearest_samples,
                    page_objects=page_objects,
                    training_pairs=training_pairs,
                    team_style_guide=team_style_guide,
                ),
                max_tokens=6144,
            )
        except Exception as exc:
            self.log.error("Java generation failed: %s", exc)
            return GeneratedScript(
                class_name=class_name,
                file_name=f"{class_name}.java",
                java_source=self._fallback_source(class_name=class_name, header=header, reason=str(exc)),
                conventions_used=conventions,
                confidence=10,
            )

        java_source = self._postprocess(raw, class_name=class_name, header=header)
        confidence = self._confidence_heuristic(java_source)
        self.log.info(
            "Generated Java class %s (%d chars, confidence %d%%)",
            class_name, len(java_source), confidence,
        )

        return GeneratedScript(
            class_name=class_name,
            file_name=f"{class_name}.java",
            java_source=java_source,
            conventions_used=conventions,
            confidence=confidence,
        )

    # ─────────────────────────────────────────────────────────────────────
    # Class naming
    # ─────────────────────────────────────────────────────────────────────
    def _class_name(self, tc: TestCase) -> str:
        feature = self._camel(tc.module or "Apex")
        scenario_source = tc.title or tc.id or "Scenario"
        scenario = self._camel(scenario_source)
        # Trim absurdly long scenario fragments — Java filenames in some build
        # systems get unhappy past 80 chars.
        if len(scenario) > 60:
            scenario = scenario[:60]
        if not scenario.lower().endswith("test"):
            scenario = scenario + "Test"
        if scenario.lower().startswith("apex"):
            return scenario[:1].upper() + scenario[1:]
        return f"Apex{feature}{scenario}"

    @staticmethod
    def _camel(text: str) -> str:
        if not text:
            return ""
        parts = [p for p in _NON_ALNUM_RE.split(text) if p]
        return "".join(p[:1].upper() + p[1:] for p in parts)

    # ─────────────────────────────────────────────────────────────────────
    # Header + post-processing
    # ─────────────────────────────────────────────────────────────────────
    def _apex_header(self, *, test_case: TestCase, session_id: str, class_name: str) -> str:
        return (
            "/*\n"
            " * ============================================================================\n"
            " * APEX-GENERATED TEST\n"
            " * ----------------------------------------------------------------------------\n"
            f" * Class:        {class_name}\n"
            f" * Generated by: APEX (Autonomous Product Experience Agent)\n"
            f" * Generated at: {datetime.now(timezone.utc).isoformat()}\n"
            f" * Session id:   {session_id}\n"
            f" * Test case:    {test_case.id}  -  {test_case.title}\n"
            f" * Module:       {test_case.module or '(unspecified)'}\n"
            " *\n"
            " * Review carefully before merging. APEX wrote this from a single live\n"
            " * execution; multi-environment validation is the reviewer's responsibility.\n"
            " * ============================================================================\n"
            " */\n"
        )

    def _postprocess(self, raw: str, *, class_name: str, header: str) -> str:
        text = raw.strip()
        # Strip an outer ```java ... ``` fence if Sonnet emitted one.
        fence = _FENCE_RE.match(text)
        if fence:
            text = fence.group(1).strip()

        # Ensure the file starts with the package declaration. If the model
        # produced a different package, replace it with the spec-mandated one.
        if "package " not in text:
            text = f"{_PACKAGE_LINE}\n\n{text}"
        else:
            text = re.sub(
                r"^package\s+[^;]+;",
                _PACKAGE_LINE,
                text,
                count=1,
                flags=re.MULTILINE,
            )

        # Insert APEX header above the package line if not already present.
        if "APEX-GENERATED TEST" not in text:
            lines = text.split("\n", 1)
            if lines and lines[0].startswith("package "):
                text = header + lines[0] + ("\n" + lines[1] if len(lines) > 1 else "")
            else:
                text = header + text

        # Sonnet sometimes picks its own class name (cleaner, more semantic)
        # which disagrees with the filename we computed from the goal. Java
        # requires `public class X` to live in `X.java`, so rename the class
        # in the source to match what we'll write to disk. This eliminates
        # the most common compile-gate rejection ("class X should be in a
        # file named X.java").
        declared = _PUBLIC_CLASS_RE.search(text)
        if declared and declared.group(1) != class_name:
            sonnet_name = declared.group(1)
            # Word-bounded substitution so "ApexLandingTest" doesn't break
            # an unrelated identifier that just happens to contain it.
            text = re.sub(
                rf"\b{re.escape(sonnet_name)}\b",
                class_name,
                text,
            )

        # Final newline keeps Java source tools happy.
        if not text.endswith("\n"):
            text += "\n"
        return text

    @staticmethod
    def _confidence_heuristic(source: str) -> int:
        """Rough confidence score based on structural markers in the output."""
        score = 50
        markers = {
            "@Test": 12,
            "WebDriverWait": 10,
            "Assert.": 8,
            "extends BaseTest": 12,
            _PACKAGE_LINE: 8,
        }
        for marker, weight in markers.items():
            if marker in source:
                score += weight
        if "Thread.sleep" in source:
            score -= 25
        return max(0, min(100, score))

    @staticmethod
    def _fallback_source(*, class_name: str, header: str, reason: str) -> str:
        """Minimal compilable stub when generation fails — prevents crashes downstream."""
        return (
            header
            + _PACKAGE_LINE + "\n\n"
            + "import org.testng.annotations.Test;\n\n"
            + f"public class {class_name} {{\n"
            + f"    // APEX generation failed: {reason}\n"
            + "    @Test\n"
            + f"    public void apexGenerationFailed() {{\n"
            + "        org.testng.Assert.fail(\"APEX could not generate this test — see run report.\");\n"
            + "    }\n"
            + "}\n"
        )
