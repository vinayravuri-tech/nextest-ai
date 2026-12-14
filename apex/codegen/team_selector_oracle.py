"""TeamSelectorOracle — runtime-RAG over the team's Java for live selectors.

Why this exists
---------------
The team has solved every selector problem already. Their Page Objects
declare canonical ``@FindBy`` locators for every element on every page,
and their tests call helper methods like
``landingPage.clickModuleTile()``. APEX's runtime navigator was
relearning all of that from screenshots — fragile, slow, and prone to
drift.

The oracle bridges these two worlds. Before each step, the navigator
asks the oracle "how does the team do this?". The oracle queries the
PageObject index for matching POs, extracts their ``@FindBy`` locators
and public method names, ranks them, and returns hints. The navigator
attaches these hints to its Haiku decision prompt — Haiku now sees BOTH
the screenshot AND the team's canonical selectors and can pick the one
that matches.

Output is advisory, not commanding: Haiku still has final say, the
selector verifier still checks uniqueness, and the healer still runs if
the chosen selector misses. This means a stale team selector degrades
gracefully into the existing learn-from-screenshot path.

Performance: one Chroma query (~50ms) per step. No model call. Cheap.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from apex.codegen.pom_index import PageObjectIndex
from apex.utils.logger import get_logger


@dataclass
class SelectorHint:
    """One team-style selector hint for the navigator."""

    by: str               # 'id' | 'css' | 'xpath' | 'name' | 'className' | 'linkText' | ...
    value: str            # the selector string itself
    page_object: str      # e.g. 'LandingPage'
    field_name: str       # e.g. 'rmTile'
    confidence: int       # 0-100 — higher = better match to step intent
    is_list: bool = False
    related_methods: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "by": self.by, "value": self.value,
            "page_object": self.page_object, "field_name": self.field_name,
            "confidence": self.confidence, "is_list": self.is_list,
            "related_methods": list(self.related_methods),
        }

    @property
    def as_prompt_line(self) -> str:
        """One-line representation suitable for the Haiku prompt."""
        method_hint = (f"  // related team methods: {', '.join(self.related_methods[:3])}"
                       if self.related_methods else "")
        return (f"  • By.{self.by.upper()} = {self.value!r}  "
                f"(from {self.page_object}.{self.field_name}, conf={self.confidence}%)"
                + method_hint)


class TeamSelectorOracle:
    """Returns ranked selector hints from the team's indexed Page Objects."""

    DEFAULT_PO_HITS = 3
    PER_PO_FIELD_CAP = 6

    def __init__(self, pom_index: Optional[PageObjectIndex] = None) -> None:
        self.pom = pom_index or PageObjectIndex()
        self.log = get_logger("CODER-ORACLE")

    @property
    def available(self) -> bool:
        return self.pom.available

    def find_selectors_for(
        self, *, step_intent: str, n: int = 10,
    ) -> List[SelectorHint]:
        """Return up to ``n`` team selector hints relevant to the step.

        Ranking: hints from the higher-ranked PO get higher confidence.
        Within a PO, fields whose name contains keywords from the step
        intent get a boost.
        """
        if not step_intent or not self.available:
            return []
        try:
            pos = self.pom.retrieve_relevant(
                query_text=step_intent, n_results=self.DEFAULT_PO_HITS,
            )
        except Exception as exc:
            self.log.debug("PO retrieval failed: %s", exc)
            return []

        intent_tokens = _intent_tokens(step_intent)
        hints: List[SelectorHint] = []
        for rank, po in enumerate(pos):
            # PO-level base confidence: top-ranked PO = 85, second = 70, third = 55.
            base = max(85 - rank * 15, 40)
            method_names = [m.name for m in po.methods[:8]]
            for f in po.fields[: self.PER_PO_FIELD_CAP]:
                if not f.selector or not f.strategy:
                    continue
                boost = _field_keyword_boost(f.name, intent_tokens)
                confidence = min(100, max(0, base + boost))
                hints.append(SelectorHint(
                    by=_normalise_strategy(f.strategy),
                    value=f.selector,
                    page_object=po.class_name,
                    field_name=f.name,
                    confidence=confidence,
                    is_list=f.is_list,
                    related_methods=method_names,
                ))

        # Stable sort by confidence (descending), then by PO rank.
        hints.sort(key=lambda h: -h.confidence)
        return hints[:n]


# ────────────────────────────────────────────────────────────────────────
# Helpers
# ────────────────────────────────────────────────────────────────────────
def _intent_tokens(text: str) -> set:
    import re
    return {t.lower() for t in re.findall(r"[A-Za-z]{3,}", text or "")}


def _field_keyword_boost(field_name: str, intent_tokens: set) -> int:
    """Boost confidence when the PO field's name shares tokens with the step intent."""
    if not field_name or not intent_tokens:
        return 0
    # Split camelCase + lowercase.
    import re
    parts = re.findall(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z0-9]+|[A-Z]+", field_name)
    field_tokens = {p.lower() for p in parts if len(p) >= 3}
    overlap = field_tokens & intent_tokens
    return min(15, len(overlap) * 6)


def _normalise_strategy(strategy: str) -> str:
    """Map @FindBy strategy keywords to By.* names Haiku understands."""
    mapping = {
        "id": "id", "css": "css", "name": "name", "xpath": "xpath",
        "classname": "className", "tagname": "tagName",
        "linktext": "linkText", "partiallinktext": "partialLinkText",
    }
    return mapping.get((strategy or "").lower(), strategy)
