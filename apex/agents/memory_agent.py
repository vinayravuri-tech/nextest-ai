"""MemoryAgent — APEX's persistent memory across runs.

Capabilities:
  - ``search_similar(query)``   — surface past runs/bugs relevant to a new test.
  - ``store(run_result)``        — persist a run + each bug as embeddings.
  - ``answer_question(text)``    — synthesise a conversational answer over memory.

When the embedder/Chroma stack isn't available (no OPENAI_API_KEY and no
sentence-transformers installed), every method becomes a no-op + log line —
the orchestrator never has to special-case "do we have memory?".
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from apex.brain.claude_sonnet import ClaudeSonnetClient
from apex.brain.prompt_library import PromptLibrary
from apex.memory.chroma_store import ChromaStore
from apex.models.apex_run_result import ApexRunResult
from apex.models.bug_finding import BugFinding
from apex.models.test_case import TestCase
from apex.utils.file_utils import truncate
from apex.utils.logger import get_logger


class MemoryAgent:
    """Thin façade over ChromaStore that speaks APEX dataclasses."""

    def __init__(
        self,
        *,
        store: Optional[ChromaStore] = None,
        sonnet: Optional[ClaudeSonnetClient] = None,
    ) -> None:
        self.store = store or ChromaStore()
        self.sonnet = sonnet or ClaudeSonnetClient()
        self.log = get_logger("MEMORY")

    @property
    def available(self) -> bool:
        return self.store.available

    # ─────────────────────────────────────────────────────────────────────
    # Pre-flight: search before a run
    # ─────────────────────────────────────────────────────────────────────
    def search_similar(self, test_case: TestCase, *, n_results: int = 5) -> List[Dict[str, Any]]:
        if not self.available:
            return []
        query = self._test_case_query_text(test_case)
        bug_hits = self.store.query(collection=ChromaStore.BUGS, query_text=query, n_results=n_results)
        run_hits = self.store.query(collection=ChromaStore.RUNS, query_text=query, n_results=max(2, n_results // 2))
        hits = bug_hits + run_hits
        if hits:
            self.log.info("Memory pre-flight: %d relevant past entries found", len(hits))
        return hits

    def synthesise_context(self, test_case: TestCase, hits: List[Dict[str, Any]]) -> str:
        """Turn raw hits into a 3-6 sentence prose context paragraph."""
        if not hits:
            return ""
        try:
            return self.sonnet.reason(
                system=PromptLibrary.MEMORY_SYNTHESIS_SYSTEM,
                user=PromptLibrary.user_memory_synthesis(
                    query=self._test_case_query_text(test_case),
                    hits=[{"id": h["id"], "document": truncate(h["document"], 280), "metadata": h["metadata"]} for h in hits],
                ),
                max_tokens=600,
                temperature=0.3,
            ).strip()
        except Exception as exc:
            self.log.debug("Memory synthesis failed: %s", exc)
            return ""

    # ─────────────────────────────────────────────────────────────────────
    # Post-flight: store the completed run
    # ─────────────────────────────────────────────────────────────────────
    def store_run(self, run_result: ApexRunResult) -> None:
        if not self.available:
            return
        run_doc = self._run_summary_text(run_result)
        run_meta = {
            "session_id": run_result.session_id,
            "test_case_id": run_result.test_case.id,
            "test_case_title": run_result.test_case.title,
            "module": run_result.test_case.module,
            "goal_achieved": run_result.goal_achieved,
            "bug_count": len(run_result.bugs_found),
            "critical_count": len(run_result.critical_bugs),
            "timestamp": run_result.timestamp,
            "stored_at": datetime.utcnow().isoformat() + "Z",
        }
        self.store.add(
            collection=ChromaStore.RUNS,
            ids=[run_result.session_id],
            documents=[run_doc],
            metadatas=[run_meta],
        )

        # One document per bug — supports targeted "have we seen this exact symptom?" queries.
        bug_ids: List[str] = []
        bug_docs: List[str] = []
        bug_metas: List[Dict[str, Any]] = []
        for bug in run_result.bugs_found:
            bug_ids.append(f"{run_result.session_id}::{bug.id}")
            bug_docs.append(self._bug_text(bug))
            bug_metas.append({
                "session_id": run_result.session_id,
                "test_case_id": run_result.test_case.id,
                "module": bug.affected_module or run_result.test_case.module,
                "category": bug.category,
                "severity": bug.severity,
                "confidence": bug.confidence,
                "timestamp": bug.timestamp,
            })
        if bug_ids:
            self.store.add(
                collection=ChromaStore.BUGS,
                ids=bug_ids,
                documents=bug_docs,
                metadatas=bug_metas,
            )
        self.log.info(
            "Stored run %s (1 run + %d bug(s)) — totals now: runs=%d bugs=%d",
            run_result.session_id,
            len(bug_ids),
            self.store.count(ChromaStore.RUNS),
            self.store.count(ChromaStore.BUGS),
        )

    # ─────────────────────────────────────────────────────────────────────
    # Heal cache — cross-run learning of selector repairs
    # ─────────────────────────────────────────────────────────────────────
    def lookup_heal(
        self,
        *,
        element_description: str,
        url: str,
        max_distance: float = 0.55,
    ) -> Optional[Dict[str, Any]]:
        """Find a previously-recorded heal for a similar element on a similar URL.

        Returns ``None`` if no hit clears the distance threshold. The threshold
        is intentionally STRICT (0.55) because false-positive cache hits are
        catastrophic — they feed a wrong selector to the navigator and cause
        click-the-wrong-element bugs. Previously we ran at 1.20 (very permissive)
        and a single "click the Settings menu" heal would get reused for the
        RM tile, the property selector, and the Combined Forecast toggle —
        all on the same page, all semantically related, but pointing at
        DIFFERENT elements. 0.55 corresponds to near-identical descriptions
        on identical URLs only.
        """
        if not self.available or not element_description:
            return None
        query = self._heal_query_text(element_description, url)
        hits = self.store.query(collection=ChromaStore.HEALS, query_text=query, n_results=1)
        if not hits:
            return None
        top = hits[0]
        distance = top.get("distance")
        if distance is not None and distance > max_distance:
            return None
        # Additional safety: the cached entry must have come from the same
        # URL pattern. Same description on different pages is a different bug.
        meta = top.get("metadata") or {}
        cached_url = meta.get("url_pattern") or ""
        current_url = _url_pattern(url)
        if cached_url and cached_url != current_url:
            return None
        return {
            "selector": meta.get("selector", ""),
            "strategy": meta.get("strategy", ""),
            "stability": meta.get("stability", "medium"),
            "url_pattern": cached_url,
            "recorded_at": meta.get("recorded_at", ""),
            "distance": distance,
        }

    def record_heal(
        self,
        *,
        element_description: str,
        url: str,
        selector: str,
        strategy: str,
        stability: str = "medium",
    ) -> None:
        """Persist a successful heal so subsequent runs can short-circuit vision."""
        if not self.available or not (element_description and selector):
            return
        url_pattern = _url_pattern(url)
        doc = self._heal_query_text(element_description, url)
        meta = {
            "element_description": element_description,
            "url_pattern": url_pattern,
            "selector": selector,
            "strategy": strategy,
            "stability": stability,
            "recorded_at": datetime.utcnow().isoformat() + "Z",
        }
        # Use a deterministic id so the same element heals overwrite rather
        # than accumulating duplicate entries forever.
        heal_id = f"{url_pattern}::{element_description[:80]}"
        self.store.add(
            collection=ChromaStore.HEALS,
            ids=[heal_id],
            documents=[doc],
            metadatas=[meta],
        )
        self.log.debug("Recorded heal: %s on %s -> %s (%s)",
                       element_description[:50], url_pattern, selector, strategy)

    @staticmethod
    def _heal_query_text(element_description: str, url: str) -> str:
        return f"{element_description} @ {_url_pattern(url)}"

    # ─────────────────────────────────────────────────────────────────────
    # ``apex ask`` — natural-language Q&A over memory
    # ─────────────────────────────────────────────────────────────────────
    def answer_question(self, question: str, *, n_results: int = 8) -> str:
        if not self.available:
            return "Memory store unavailable. Set OPENAI_API_KEY or install sentence-transformers + chromadb."
        bug_hits = self.store.query(collection=ChromaStore.BUGS, query_text=question, n_results=n_results)
        run_hits = self.store.query(collection=ChromaStore.RUNS, query_text=question, n_results=max(2, n_results // 2))
        hits = bug_hits + run_hits
        if not hits:
            return "I don't have any matching history for that question yet."
        try:
            answer = self.sonnet.reason(
                system=PromptLibrary.MEMORY_SYNTHESIS_SYSTEM,
                user=PromptLibrary.user_memory_synthesis(
                    query=question,
                    hits=[{"id": h["id"], "document": truncate(h["document"], 320), "metadata": h["metadata"]} for h in hits],
                ),
                max_tokens=700,
                temperature=0.4,
            )
            return answer.strip()
        except Exception as exc:
            self.log.error("answer_question failed: %s", exc)
            return f"Memory query succeeded but synthesis failed: {exc}"

    # ─────────────────────────────────────────────────────────────────────
    # Document builders
    # ─────────────────────────────────────────────────────────────────────
    @staticmethod
    def _test_case_query_text(tc: TestCase) -> str:
        parts = [tc.title, tc.module, tc.description]
        parts.extend(s.action for s in tc.steps)
        return " | ".join(p for p in parts if p)

    @staticmethod
    def _run_summary_text(rr: ApexRunResult) -> str:
        bugs_blurb = "; ".join(f"[{b.severity}] {b.title}" for b in rr.bugs_found[:5]) or "(none)"
        return (
            f"Test {rr.test_case.id} '{rr.test_case.title}' in module {rr.test_case.module}. "
            f"Outcome: {'goal achieved' if rr.goal_achieved else 'issues found'}. "
            f"Steps {rr.passed_steps}/{rr.total_steps} passed. "
            f"Bugs: {bugs_blurb}"
        )

    @staticmethod
    def _bug_text(bug: BugFinding) -> str:  # noqa
        return _bug_text_impl(bug)


def _url_pattern(url: str) -> str:
    """Reduce a URL to a stable cache key.

    Examples:
        https://app.example.com/leases/123/edit?x=1  -> example.com/leases
        https://app.example.com/                      -> example.com/
        about:blank                                   -> about:blank
    """
    if not url:
        return "(no-url)"
    try:
        parsed = urlparse(url)
    except Exception:
        return url[:60]
    if not parsed.scheme.startswith("http"):
        return url.split("?", 1)[0][:60]
    host = parsed.hostname or ""
    # Drop the leading subdomain ("app.") so the same key matches across
    # cosmetically different deployments. This is intentionally lossy.
    parts = host.split(".")
    if len(parts) >= 3 and parts[0] in {"app", "www", "portal"}:
        host = ".".join(parts[1:])
    first_segment = ""
    path_parts = [p for p in parsed.path.split("/") if p]
    if path_parts:
        first_segment = path_parts[0]
    return f"{host}/{first_segment}" if first_segment else f"{host}/"


def _bug_text_impl(bug: BugFinding) -> str:
    return (
        f"[{bug.severity}/{bug.category}] {bug.title}. "
        f"Module: {bug.affected_module}. "
        f"Description: {bug.description}. "
        f"Expected: {bug.expected}. Actual: {bug.actual}. "
        f"Hypothesis: {bug.root_cause_hypothesis}"
    )
