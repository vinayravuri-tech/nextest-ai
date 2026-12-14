"""Test case + step models.

A ``TestCase`` is what APEX receives as input — typically fetched from Azure
Test Plans by the IntegratorAgent, but can also be synthesised from a plain
English goal via ClaudeSonnet.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class TestStep:
    """A single written step inside a test case (NOT an execution result)."""

    step_number: int
    action: str
    expected_result: str = ""

    def to_dict(self) -> Dict[str, object]:
        return {
            "step_number": self.step_number,
            "action": self.action,
            "expected_result": self.expected_result,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, object]) -> "TestStep":
        return cls(
            step_number=int(data.get("step_number", 0)),
            action=str(data.get("action", "")),
            expected_result=str(data.get("expected_result", "")),
        )


@dataclass
class TestCase:
    """A TFS / Azure Test Plans test case after parsing."""

    id: str
    title: str
    priority: int = 3  # 1=Critical, 2=High, 3=Medium, 4=Low
    steps: List[TestStep] = field(default_factory=list)
    expected_result: str = ""
    test_data: Dict[str, str] = field(default_factory=dict)
    module: str = ""
    suite_name: str = ""
    description: str = ""

    @property
    def short_slug(self) -> str:
        """A safe filename fragment derived from the title (max 40 chars)."""
        cleaned = "".join(c if c.isalnum() else "-" for c in self.title.lower())
        cleaned = "-".join(filter(None, cleaned.split("-")))
        return cleaned[:40]

    def to_dict(self) -> Dict[str, object]:
        return {
            "id": self.id,
            "title": self.title,
            "priority": self.priority,
            "steps": [s.to_dict() for s in self.steps],
            "expected_result": self.expected_result,
            "test_data": self.test_data,
            "module": self.module,
            "suite_name": self.suite_name,
            "description": self.description,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, object]) -> "TestCase":
        steps_data = data.get("steps") or []
        steps = [TestStep.from_dict(s) for s in steps_data] if isinstance(steps_data, list) else []
        return cls(
            id=str(data.get("id", "")),
            title=str(data.get("title", "")),
            priority=int(data.get("priority", 3) or 3),
            steps=steps,
            expected_result=str(data.get("expected_result", "")),
            test_data=dict(data.get("test_data") or {}),
            module=str(data.get("module", "")),
            suite_name=str(data.get("suite_name", "")),
            description=str(data.get("description", "")),
        )
