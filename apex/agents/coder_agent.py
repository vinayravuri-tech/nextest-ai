"""CoderAgent — high-level coordinator for Java script generation.

End-to-end flow:
  1. RepoIndex.index_if_stale()       (RAG over Java test files)
  2. PageObjectIndex.index_if_stale() (RAG over *Page.java page objects)
  3. ConventionLearner.learn()         (Sonnet pass over sample Java)
  4. RepoIndex.retrieve_similar()      (top-N nearest existing tests)
  5. PageObjectIndex.retrieve_relevant() (top-N relevant Page Objects)
  6. ScriptGenerator.generate()        (Sonnet writes the test class with PO context)
  7. CodeReviewer.review()             (deterministic + Sonnet review pass)
  8. Persist the script to ``output/generated/{ClassName}.java``

RAG-related steps are no-ops when the dependencies aren't configured (Azure
absent, Chroma absent, embedder unavailable). The generator falls back to
bundled samples + the conventions document, exactly as before.

POM-awareness: when ``page_object_index`` is provided AND the index has been
built (via ``apex index``), generated Java prefers calling existing
page-object methods over inlining Selenium calls. This produces team-style
code rather than auto-generated boilerplate.
"""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional

from apex.brain.claude_sonnet import ClaudeSonnetClient
from apex.codegen.code_reviewer import CodeReviewer
from apex.codegen.convention_learner import ConventionLearner
from apex.codegen.pom_index import PageObjectIndex
from apex.codegen.repo_index import RepoIndex
from apex.codegen.script_generator import ScriptGenerator
from apex.codegen.training_corpus import TrainingCorpus
from apex.config import get_config
from apex.models.bug_finding import BugFinding
from apex.models.execution_step import ExecutionLog
from apex.models.generated_script import GeneratedScript
from apex.models.test_case import TestCase
from apex.utils.logger import get_logger


class CoderAgent:
    """Coordinates the full code-generation pipeline (RAG + POM-aware + training corpus)."""

    DEFAULT_RAG_N = 3
    DEFAULT_POM_N = 3
    DEFAULT_TRAINING_N = 3

    def __init__(
        self,
        *,
        sonnet: Optional[ClaudeSonnetClient] = None,
        convention_learner: Optional[ConventionLearner] = None,
        generator: Optional[ScriptGenerator] = None,
        reviewer: Optional[CodeReviewer] = None,
        repo_index: Optional[RepoIndex] = None,
        pom_index: Optional[PageObjectIndex] = None,
        training_corpus: Optional[TrainingCorpus] = None,
    ):
        self.cfg = get_config()
        self.sonnet = sonnet or ClaudeSonnetClient()
        self.convention_learner = convention_learner or ConventionLearner(sonnet=self.sonnet)
        self.generator = generator or ScriptGenerator(sonnet=self.sonnet)
        self.reviewer = reviewer or CodeReviewer(sonnet=self.sonnet)
        self.repo_index = repo_index or RepoIndex()
        self.pom_index = pom_index or PageObjectIndex()
        self.training_corpus = training_corpus or TrainingCorpus()
        self.log = get_logger("CODER")

    # ─────────────────────────────────────────────────────────────────────
    # Public API
    # ─────────────────────────────────────────────────────────────────────
    def produce(
        self,
        *,
        test_case: TestCase,
        execution_log: ExecutionLog,
        bugs: List[BugFinding],
        session_id: str,
    ) -> GeneratedScript:
        """Run the full pipeline and persist the resulting Java file."""
        # ── 1. RAG index refresh (cheap when up-to-date) ────────────────
        if self.repo_index.available:
            try:
                self.repo_index.index_if_stale()
            except Exception as exc:
                self.log.warning("Repo indexing failed (continuing): %s", exc)

        # ── 2. Page Object index refresh ───────────────────────────────
        if self.pom_index.available:
            try:
                self.pom_index.index_if_stale()
            except Exception as exc:
                self.log.warning("Page-object indexing failed (continuing): %s", exc)

        # ── 3. Conventions ─────────────────────────────────────────────
        self.log.info("Learning code conventions...")
        conventions = self.convention_learner.learn()

        # ── 4. Retrieve nearest existing tests for few-shot context ────
        nearest_samples = self._retrieve_nearest(test_case)
        if nearest_samples:
            self.log.info(
                "RAG retrieved %d nearest test(s): %s",
                len(nearest_samples),
                ", ".join(Path(s["path"]).name for s in nearest_samples),
            )

        # ── 5. Retrieve relevant Page Objects ──────────────────────────
        page_objects = self._retrieve_page_objects(test_case)
        if page_objects:
            self.log.info(
                "POM-aware: %d relevant Page Object(s) attached: %s",
                len(page_objects),
                ", ".join(po["class_name"] for po in page_objects),
            )

        # ── 6. Retrieve training pairs (paired-corpus learning) ────────
        training_pairs = self._retrieve_training_pairs(test_case)
        if training_pairs:
            self.log.info(
                "Training-corpus: %d paired (TC,Java) example(s) attached: %s",
                len(training_pairs),
                ", ".join(f"TC#{tp['tc_id']}" for tp in training_pairs),
            )

        # ── 7. Load team style guide if it has been distilled ──────────
        team_style_guide = ""
        if self.training_corpus.available and self.training_corpus.has_style_guide():
            team_style_guide = self.training_corpus.read_style_guide()
            if team_style_guide:
                self.log.info(
                    "Training-corpus: team style guide loaded (%d chars)",
                    len(team_style_guide),
                )

        # ── 8. Generate ─────────────────────────────────────────────────
        self.log.info("Generating Java test class...")
        script = self.generator.generate(
            test_case=test_case,
            execution_log=execution_log,
            bugs=bugs,
            conventions=conventions,
            session_id=session_id,
            nearest_samples=nearest_samples or None,
            page_objects=page_objects or None,
            training_pairs=training_pairs or None,
            team_style_guide=team_style_guide,
        )

        # ── 7. Review ───────────────────────────────────────────────────
        self.log.info("Running AI + deterministic code review...")
        script = self.reviewer.review(script)

        self._persist(script)

        # Push the freshly-generated source to the shell runtime so the
        # dashboard's Live Script panel can show the audience the Java
        # APEX just wrote. The panel re-publishes after refactor.
        try:
            from apex.shell.runtime import get_runtime
            get_runtime().set_current_script(
                class_name=script.class_name,
                file_name=script.file_name,
                java_source=script.java_source,
                confidence=script.confidence,
                stage="draft",
            )
        except Exception:
            pass

        # Decision trace — make the codegen reasoning visible.
        try:
            from apex.observability import publish
            publish(
                agent="coder",
                action=f"generated {script.class_name}",
                why=(
                    f"{len(nearest_samples or [])} RAG sample(s), "
                    f"{len(page_objects or [])} PO(s), "
                    f"{len(training_pairs or [])} training pair(s); "
                    f"{'with' if team_style_guide else 'without'} team style guide"
                ),
                confidence=script.confidence,
                severity="success" if script.confidence >= 70 else "warn",
                evidence={
                    "class_name": script.class_name,
                    "file_name": script.file_name,
                    "java_bytes": len(script.java_source),
                    "review_comments": len(script.review_comments),
                    "rag_samples": [Path(s["path"]).name for s in (nearest_samples or [])][:3],
                    "page_objects": [po.get("class_name", "") for po in (page_objects or [])][:3],
                },
                session_id=session_id,
            )
        except Exception:
            pass

        return script

    # ─────────────────────────────────────────────────────────────────────
    # Retrieval helpers
    # ─────────────────────────────────────────────────────────────────────
    def _retrieve_nearest(self, test_case: TestCase) -> List[Dict[str, str]]:
        if not self.repo_index.available:
            return []
        try:
            query = self._query_for(test_case)
            return self.repo_index.retrieve_similar(query_text=query, n_results=self.DEFAULT_RAG_N)
        except Exception as exc:
            self.log.debug("RAG retrieval failed: %s", exc)
            return []

    def _retrieve_training_pairs(self, test_case: TestCase) -> List[Dict[str, object]]:
        """Top-N paired (TC, Java method) examples from the team's own repo."""
        if not self.training_corpus.available:
            return []
        try:
            pairs = self.training_corpus.retrieve_similar(
                test_case=test_case,
                n_results=self.DEFAULT_TRAINING_N,
            )
        except Exception as exc:
            self.log.debug("Training-corpus retrieval failed: %s", exc)
            return []
        return [tp.to_dict() for tp in pairs]

    def _retrieve_page_objects(self, test_case: TestCase) -> List[Dict[str, object]]:
        if not self.pom_index.available:
            return []
        try:
            query = self._query_for(test_case)
            pos = self.pom_index.retrieve_relevant(
                query_text=query,
                n_results=self.DEFAULT_POM_N,
            )
        except Exception as exc:
            self.log.debug("Page-object retrieval failed: %s", exc)
            return []
        return [po.to_dict() for po in pos]

    @staticmethod
    def _query_for(tc: TestCase) -> str:
        """Build a query string aligned with the documents we indexed.

        Mixes test-case metadata with the first few action verbs to land in
        the right semantic neighbourhood for both RAG and POM retrieval."""
        parts = [tc.title or "", tc.module or "", tc.description or ""]
        parts.extend(s.action for s in tc.steps[:6])
        return " | ".join(p for p in parts if p)

    def _persist(self, script: GeneratedScript) -> Path:
        out_path = Path(self.cfg.generated_dir) / script.file_name
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(script.java_source, encoding="utf-8")
        self.log.info("Wrote %s (%d chars, confidence %d%%)", out_path, len(script.java_source), script.confidence)
        return out_path
