"""TrainingCorpus — paired (TC step → Java implementation) training data.

This module's job is to teach APEX HOW your team actually writes test code
for specific kinds of TFS test cases. Not generic RAG over Java files —
*supervised pairs* of `(test case steps, the Java method the team wrote
for it)`.

How it works
------------
1. ``build()`` walks every ``*Test.java`` / ``*Tests.java`` under the local
   repo and looks for ``@AzureTestCaseId(...testCaseIds = {"1001", ...})``
   annotations on test methods.
2. For each annotated test method, it fetches the linked TFS test case via
   the existing ``TestPlansClient`` and extracts the step list.
3. It packages each match as a ``TrainingPair``: TC steps text + Java
   method body + module + Page Objects used.
4. The pair is embedded into Chroma collection ``apex_training_pairs``
   using a representation that mixes TC semantics with Java structure,
   so retrieval by a NEW TC's steps lands the team's actual implementation
   of similar past TCs.
5. ``retrieve_similar(test_case, n=3)`` returns the top-N pairs for any
   incoming TestCase, ready to feed into the JAVA_GENERATION prompt.

Style distillation
------------------
``distill_style()`` calls Sonnet ONCE with a sampling of pairs and asks it
to produce a structured ``team_style_guide.md`` covering: typical class
structure, common helper methods, assertion idioms, page-factory usage,
reporting wrappers, error-handling conventions. The output is cached on
disk and merged into the JAVA_GENERATION system prompt on every code-gen
call thereafter.

This is as close to "training" as you can get without fine-tuning Claude:
a structured, persistent representation of HOW your team writes tests,
that the agent reads as authoritative every time it generates code.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from apex.config import get_config
from apex.memory.chroma_store import ChromaStore
from apex.memory.embedding_client import EmbeddingClient
from apex.utils.logger import get_logger


COLLECTION = "apex_training_pairs"
CORPUS_STATE_FILE = "training_corpus_state.json"
STYLE_GUIDE_FILE = "team_style_guide.md"

DEFAULT_PATH_PREFIX = "/src/test/java"


# ────────────────────────────────────────────────────────────────────────
# Data model
# ────────────────────────────────────────────────────────────────────────
@dataclass
class TrainingPair:
    """One supervised pair: a TFS test case + the Java method the team wrote for it."""

    tc_id: str
    tc_title: str
    tc_module: str
    tc_steps_text: str
    java_file_path: str
    java_package: str
    java_class: str
    java_method_name: str
    java_method_body: str
    po_classes_used: List[str] = field(default_factory=list)

    def embedding_text(self) -> str:
        """Build the embedding text that mixes TC + Java semantic signal."""
        po_block = ", ".join(self.po_classes_used[:10]) if self.po_classes_used else ""
        return (
            f"TC {self.tc_id}: {self.tc_title} | module {self.tc_module} | "
            f"Steps: {self.tc_steps_text[:600]} | "
            f"Implemented in {self.java_class}.{self.java_method_name} | "
            f"Uses POs: {po_block}"
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tc_id": self.tc_id,
            "tc_title": self.tc_title,
            "tc_module": self.tc_module,
            "tc_steps_text": self.tc_steps_text,
            "java_file_path": self.java_file_path,
            "java_package": self.java_package,
            "java_class": self.java_class,
            "java_method_name": self.java_method_name,
            "java_method_body": self.java_method_body,
            "po_classes_used": list(self.po_classes_used),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "TrainingPair":
        return cls(
            tc_id=str(data.get("tc_id", "")),
            tc_title=str(data.get("tc_title", "")),
            tc_module=str(data.get("tc_module", "")),
            tc_steps_text=str(data.get("tc_steps_text", "")),
            java_file_path=str(data.get("java_file_path", "")),
            java_package=str(data.get("java_package", "")),
            java_class=str(data.get("java_class", "")),
            java_method_name=str(data.get("java_method_name", "")),
            java_method_body=str(data.get("java_method_body", "")),
            po_classes_used=list(data.get("po_classes_used") or []),
        )


# ────────────────────────────────────────────────────────────────────────
# Parser regexes
# ────────────────────────────────────────────────────────────────────────
# Captures @AzureTestCaseId followed (within ~300 chars) by an @Test annotation
# and the method signature + body. Handles single-id and multi-id arrays.
#
# Critical regex traps avoided:
#   - The negative-lookahead ``(?!Test\b)`` prevents the greedy "any other
#     annotation" group from consuming ``@Test`` itself.
#   - The @Test args matcher is ``\([^)]*\)``, NOT ``[^{]*?``. @Test
#     annotations commonly contain ``{`` inside arrays like
#     ``groups = { "REGRESSION" }``; ``[^{]*?`` would fail to span them.
_AZURE_TC_RE = re.compile(
    r"""
    @AzureTestCaseId\s*\(\s*
        (?:productName\s*=\s*["'](?P<product>[^"']+)["']\s*,\s*)?
        testCaseIds\s*=\s*\{\s*
            (?P<ids>[^}]+)
        \s*\}
        [^)]*
    \)
    \s*
    (?:@(?!Test\b)\w+\s*(?:\([^)]*\)\s*)?)*    # other annotations, NOT @Test
    @Test\b
    \s*
    (?:\([^)]*\))?                              # optional @Test argument list
    \s*
    (?:@(?!Test\b)\w+\s*(?:\([^)]*\)\s*)?)*    # any annotations after @Test too
    \s*
    public\s+(?:[\w<>,\s\[\]]+?)\s+(?P<method>\w+)\s*\([^)]*\)
    \s*(?:throws\s+[\w,\s.]+)?\s*
    \{
    """,
    re.VERBOSE | re.DOTALL,
)

_PACKAGE_RE = re.compile(r"^\s*package\s+([\w.]+)\s*;", re.MULTILINE)
_CLASS_RE = re.compile(r"public\s+(?:abstract\s+|final\s+)?class\s+(\w+)")
_IMPORT_PAGE_RE = re.compile(r"^\s*import\s+([\w.]+\.([A-Z]\w*Page))\s*;", re.MULTILINE)


def _extract_method_body(source: str, start_idx: int) -> str:
    """Given the position of the opening ``{`` of a method, return the full
    method body (including the braces). Handles nested braces."""
    depth = 0
    body_start = start_idx
    for i in range(start_idx, min(len(source), start_idx + 80000)):
        ch = source[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return source[body_start:i + 1]
    return source[body_start:body_start + 4000]  # fallback: clip


def _id_list_from_ids_group(raw: str) -> List[str]:
    """Parse the ids portion of testCaseIds = {"1", "2"} into a Python list."""
    return [m.group(1) for m in re.finditer(r"['\"](\d+)['\"]", raw)]


def parse_training_pairs_from_source(
    *, source: str, file_path: str, tc_loader,
) -> List[TrainingPair]:
    """Walk a single Java file, build TrainingPair objects for every annotated method.

    ``tc_loader`` is a callable ``(tc_id: str) -> Optional[TestCase]`` — usually
    ``TestPlansClient.fetch_test_case`` (wrapped to swallow errors). Allows
    this parser to be unit-tested with stub loaders.
    """
    pkg_m = _PACKAGE_RE.search(source)
    cls_m = _CLASS_RE.search(source)
    if not cls_m:
        return []
    package = pkg_m.group(1) if pkg_m else ""
    class_name = cls_m.group(1)

    # Collect imported PageObject class names (anything matching *Page).
    imported_pages = [
        full_name.split(".")[-1]
        for full_name, page_class in _IMPORT_PAGE_RE.findall(source)
        if page_class
    ]

    out: List[TrainingPair] = []
    for match in _AZURE_TC_RE.finditer(source):
        ids_raw = match.group("ids") or ""
        method_name = match.group("method")
        ids = _id_list_from_ids_group(ids_raw)
        if not ids:
            continue
        # The method body starts at the `{` immediately after the closing `)`.
        body_start = match.end() - 1  # the regex captures up through the `{`
        method_body = _extract_method_body(source, body_start)
        # Determine which imported PageObjects the method actually references.
        used_pos = [p for p in imported_pages if p in method_body]

        for tc_id in ids:
            try:
                test_case = tc_loader(tc_id)
            except Exception:
                continue
            if test_case is None:
                continue
            steps_text = "\n".join(
                f"{s.step_number}. {s.action} -> expected: {s.expected_result}"
                for s in test_case.steps
            )
            out.append(TrainingPair(
                tc_id=tc_id,
                tc_title=test_case.title,
                tc_module=test_case.module,
                tc_steps_text=steps_text,
                java_file_path=file_path,
                java_package=package,
                java_class=class_name,
                java_method_name=method_name,
                java_method_body=method_body[:6000],  # cap for embedding
                po_classes_used=used_pos,
            ))
    return out


# ────────────────────────────────────────────────────────────────────────
# Corpus
# ────────────────────────────────────────────────────────────────────────
class TrainingCorpus:
    """Builds + queries the paired (TC, Java) training corpus."""

    def __init__(
        self,
        *,
        embedder: Optional[EmbeddingClient] = None,
        store: Optional[ChromaStore] = None,
        repos_client: Optional[object] = None,
        tfs_client: Optional[object] = None,
    ) -> None:
        self.cfg = get_config()
        self.log = get_logger("CODER-TRAIN")
        self.embedder = embedder or EmbeddingClient()
        self.store = store or ChromaStore(embedder=self.embedder)
        self._repos = repos_client
        self._tfs = tfs_client
        self._state_path = Path(self.cfg.reports_dir).parent / "models" / CORPUS_STATE_FILE
        self._style_guide_path = Path(self.cfg.reports_dir).parent / "models" / STYLE_GUIDE_FILE

    # ─────────────────────────────────────────────────────────────────────
    @property
    def available(self) -> bool:
        """Can the corpus be queried right now?

        Needs an embedder + Chroma. TFS is only needed at BUILD time, not at
        retrieval time — so retrieval works after build even if TFS goes
        offline.
        """
        return self.embedder.available and self.store.available

    @property
    def style_guide_path(self) -> Path:
        return self._style_guide_path

    def has_style_guide(self) -> bool:
        return self._style_guide_path.exists() and self._style_guide_path.stat().st_size > 200

    def read_style_guide(self) -> str:
        if not self.has_style_guide():
            return ""
        try:
            return self._style_guide_path.read_text(encoding="utf-8")
        except OSError:
            return ""

    # ─────────────────────────────────────────────────────────────────────
    # Build
    # ─────────────────────────────────────────────────────────────────────
    def build(
        self,
        *,
        path_prefix: str = DEFAULT_PATH_PREFIX,
        force: bool = False,
        max_files: int = 0,
    ) -> Dict[str, Any]:
        """Walk Java tests, extract @AzureTestCaseId, fetch TCs, embed pairs.

        Returns a build summary suitable for printing.
        Set ``max_files`` to bound the scan during dev/testing.
        """
        if not self.available:
            self.log.warning(
                "TrainingCorpus unavailable (embedder=%s, chroma=%s) — cannot build",
                self.embedder.available, self.store.available,
            )
            return {"status": "skipped", "reason": "embedder or chroma unavailable"}

        repos = self._ensure_repos()
        tfs = self._ensure_tfs()
        if tfs is None:
            return {"status": "skipped", "reason": "TFS read access required for build"}

        files = repos.list_files(path_prefix=path_prefix, extension=".java")
        test_files = [f for f in files if (f.get("path") or "").endswith(("Test.java", "Tests.java"))]
        if max_files > 0:
            test_files = test_files[:max_files]
        if not test_files:
            return {"status": "skipped", "reason": "no test files found"}

        self.log.info(
            "TrainingCorpus build: scanning %d test files under %s",
            len(test_files), path_prefix,
        )

        state = {} if force else self._load_state()
        # In-process TC cache to avoid re-fetching the same TC if multiple
        # Java methods link to it.
        tc_cache: Dict[str, Optional[object]] = {}

        def tc_loader(tc_id: str):
            if tc_id in tc_cache:
                return tc_cache[tc_id]
            try:
                tc = tfs.fetch_test_case(tc_id)
            except Exception as exc:
                self.log.debug("TFS fetch %s failed: %s", tc_id, exc)
                tc = None
            tc_cache[tc_id] = tc
            return tc

        files_scanned = 0
        files_with_pairs = 0
        pairs_total = 0
        tcs_fetched = 0
        tcs_skipped = 0

        ids: List[str] = []
        documents: List[str] = []
        metadatas: List[Dict[str, Any]] = []
        new_state = dict(state)
        total = len(test_files)

        # Fail-fast guards. If the first N TFS attempts all fail, the corpus
        # build will take hours producing nothing — abort early instead.
        FAIL_FAST_AFTER = 8       # consecutive failures
        FAIL_FAST_TIME_S = 90.0   # total elapsed budget for the first batch
        consecutive_fails = 0
        import time as _time
        build_start_ts = _time.monotonic()

        for f in test_files:
            path = f.get("path") or ""
            obj_id = f.get("objectId") or ""
            files_scanned += 1
            # Skip files whose @AzureTestCaseId pairs we already extracted
            # at this commit-id (no point re-fetching unchanged TCs).
            if state.get(path) == obj_id:
                # Log every 25 cached-skips so the operator sees progress.
                if files_scanned % 25 == 0:
                    self.log.info("  [%3d/%d] cached, skipping...", files_scanned, total)
                continue
            try:
                source = repos.get_file_content(path=path)
            except Exception as exc:
                self.log.debug("Could not fetch %s: %s", path, exc)
                continue
            if not source:
                continue

            # Count TCs cached BEFORE this file's parse, so we can attribute
            # new fetches to the file being processed.
            tcs_seen_before = len(tc_cache)
            pairs = parse_training_pairs_from_source(
                source=source, file_path=path, tc_loader=tc_loader,
            )
            new_tc_calls = len(tc_cache) - tcs_seen_before
            new_state[path] = obj_id

            # ── Fail-fast guard: if every TFS fetch in this file failed,
            #    AND we've now had FAIL_FAST_AFTER consecutive failures
            #    across the build, the TFS server is unreachable. Abort.
            new_failed = sum(
                1 for tc_id, val in tc_cache.items()
                if val is None and tc_id not in ()  # all failures so far
            )
            if pairs:
                consecutive_fails = 0
            elif new_tc_calls > 0:
                consecutive_fails += new_tc_calls
                elapsed = _time.monotonic() - build_start_ts
                if (
                    consecutive_fails >= FAIL_FAST_AFTER
                    or (elapsed > FAIL_FAST_TIME_S and pairs_total == 0)
                ):
                    self.log.error(
                        "TFS appears unreachable: %d consecutive fetch failures, "
                        "%.0fs elapsed, %d pairs extracted. Aborting build. "
                        "Check VPN / network connectivity to %s.",
                        consecutive_fails, elapsed, pairs_total,
                        getattr(tfs, "session", None) and tfs.session.cfg.azure_base or "TFS",
                    )
                    raise RuntimeError(
                        f"Aborting training-corpus build: TFS unreachable. "
                        f"{consecutive_fails} consecutive fetch failures in "
                        f"{elapsed:.0f}s. Restore network connectivity and rerun."
                    )

            # Per-file progress log: visible signal that the loop is alive.
            # Logs ALWAYS for files that yielded pairs, and every 10 files
            # otherwise to avoid spamming.
            file_name = path.rsplit("/", 1)[-1]
            if pairs:
                files_with_pairs += 1
                self.log.info(
                    "  [%3d/%d] %s — %d pair(s) extracted (TFS calls this file: %d)",
                    files_scanned, total, file_name, len(pairs), new_tc_calls,
                )
            elif files_scanned % 10 == 0 or new_tc_calls > 0:
                self.log.info(
                    "  [%3d/%d] %s — no @AzureTestCaseId pairs (TFS calls this file: %d)",
                    files_scanned, total, file_name, new_tc_calls,
                )

            if not pairs:
                continue
            for pair in pairs:
                pair_id = f"{pair.tc_id}::{pair.java_class}.{pair.java_method_name}"
                ids.append(pair_id)
                documents.append(pair.embedding_text())
                metadatas.append({
                    "tc_id": pair.tc_id,
                    "tc_module": pair.tc_module,
                    "java_class": pair.java_class,
                    "java_method": pair.java_method_name,
                    "po_classes": ",".join(pair.po_classes_used[:10]),
                    # Stash the full pair so retrieve_similar can return rich
                    # objects without re-parsing.
                    "payload": json.dumps(pair.to_dict()),
                })
                pairs_total += 1

        tcs_fetched = sum(1 for v in tc_cache.values() if v is not None)
        tcs_skipped = sum(1 for v in tc_cache.values() if v is None)

        # ── Dedupe by pair_id before the Chroma add ─────────────────────
        # Real-world repos sometimes have the same TC linked to the same
        # method by multiple @AzureTestCaseId annotations (copy-paste, or
        # listing the same id twice in the array). Without dedup, Chroma
        # rejects the entire batch with "Expected IDs to be unique" and we
        # lose all the TFS work.
        if ids:
            seen: set = set()
            dedup_ids: List[str] = []
            dedup_docs: List[str] = []
            dedup_metas: List[Dict[str, Any]] = []
            for pid, doc, meta in zip(ids, documents, metadatas):
                if pid in seen:
                    continue
                seen.add(pid)
                dedup_ids.append(pid)
                dedup_docs.append(doc)
                dedup_metas.append(meta)
            duplicates_dropped = len(ids) - len(dedup_ids)
            if duplicates_dropped > 0:
                self.log.info(
                    "Dropped %d duplicate pair id(s) (same TC↔method linked twice)",
                    duplicates_dropped,
                )
            ids, documents, metadatas = dedup_ids, dedup_docs, dedup_metas

        # Persist pairs to JSON BEFORE the Chroma add so we have a recovery
        # artifact if embedding/chroma fail. Cheap insurance against losing
        # the (expensive) TFS fetch work.
        if ids:
            backup_path = self._state_path.parent / "training_pairs_backup.json"
            try:
                backup = [
                    {"id": pid, "document": doc, "metadata": meta}
                    for pid, doc, meta in zip(ids, documents, metadatas)
                ]
                backup_path.write_text(
                    json.dumps(backup, indent=2), encoding="utf-8",
                )
                self.log.info("Wrote pair backup to %s (%d entries)", backup_path.name, len(backup))
            except OSError as exc:
                self.log.warning("Could not write pair backup: %s", exc)

        if ids:
            self.log.info(
                "Embedding %d unique pairs into Chroma (single batch write)...",
                len(ids),
            )

        if ids:
            self.store.add(
                collection=COLLECTION,
                ids=ids,
                documents=documents,
                metadatas=metadatas,
            )
        self._save_state(new_state)

        summary = {
            "status": "ok" if pairs_total else "no-pairs",
            "files_scanned": files_scanned,
            "files_with_pairs": files_with_pairs,
            "pairs_added": pairs_total,
            "tcs_fetched": tcs_fetched,
            "tcs_skipped_or_failed": tcs_skipped,
            "collection_size": self.store.count(COLLECTION),
            "completed_at": datetime.now(timezone.utc).isoformat(),
        }
        self.log.info(
            "TrainingCorpus build complete: %d pairs added (%d files yielded pairs, %d TCs fetched, %d skipped); store now has %d pairs",
            pairs_total, files_with_pairs, tcs_fetched, tcs_skipped, summary["collection_size"],
        )
        return summary

    # ─────────────────────────────────────────────────────────────────────
    # Retrieval
    # ─────────────────────────────────────────────────────────────────────
    def retrieve_similar(self, *, test_case, n_results: int = 3) -> List[TrainingPair]:
        """Top-N most similar training pairs for a TestCase."""
        if not self.available or test_case is None:
            return []
        query_parts = [test_case.title or "", test_case.module or ""]
        query_parts.extend(s.action for s in test_case.steps[:6])
        query = " | ".join(p for p in query_parts if p)
        hits = self.store.query(
            collection=COLLECTION, query_text=query, n_results=n_results,
        )
        out: List[TrainingPair] = []
        for hit in hits:
            payload = (hit.get("metadata") or {}).get("payload")
            if not payload:
                continue
            try:
                out.append(TrainingPair.from_dict(json.loads(payload)))
            except Exception:
                continue
        return out

    # ─────────────────────────────────────────────────────────────────────
    # Style guide distillation (one-shot)
    # ─────────────────────────────────────────────────────────────────────
    def distill_style(self, *, sonnet, sample_n: int = 12) -> str:
        """Read up to ``sample_n`` diverse pairs from the corpus, ask Sonnet
        to distill a structured ``team_style_guide.md``, persist it, return
        the text.

        Sampling: tries to draw across modules so a single product team's
        idioms don't dominate the guide.
        """
        if not self.available:
            return ""
        # Pull a wide pool, then group by module so we get diversity.
        sample_pool = self.store.query(
            collection=COLLECTION,
            query_text="test method implementation Java",
            n_results=max(sample_n * 4, 24),
        )
        by_module: Dict[str, List[TrainingPair]] = {}
        for hit in sample_pool:
            payload = (hit.get("metadata") or {}).get("payload")
            if not payload:
                continue
            try:
                pair = TrainingPair.from_dict(json.loads(payload))
            except Exception:
                continue
            by_module.setdefault(pair.tc_module or "(unknown)", []).append(pair)

        # Round-robin across modules to hit ``sample_n`` diverse pairs.
        chosen: List[TrainingPair] = []
        modules = sorted(by_module.keys())
        idx = {m: 0 for m in modules}
        while len(chosen) < sample_n and modules:
            progressed = False
            for m in list(modules):
                if len(chosen) >= sample_n:
                    break
                if idx[m] >= len(by_module[m]):
                    continue
                chosen.append(by_module[m][idx[m]])
                idx[m] += 1
                progressed = True
            if not progressed:
                break

        if not chosen:
            return ""

        sample_block = "\n\n".join(
            f"### Example {i+1}: TC {p.tc_id} — {p.tc_title}\n"
            f"Module: {p.tc_module}\n"
            f"TC Steps:\n{p.tc_steps_text[:800]}\n\n"
            f"Java ({p.java_class}.{p.java_method_name}):\n```java\n{p.java_method_body[:2400]}\n```"
            for i, p in enumerate(chosen)
        )

        system = (
            "You are reading a sample of supervised pairs from a real test "
            "automation repository: each pair shows a TFS test case's plain-"
            "English steps and the Java test method the team actually wrote "
            "for it. Distill the TEAM'S STYLE into a structured guide that "
            "another AI can follow to write Java that looks like it came "
            "from this team. Cover:\n"
            "  - Class structure (extends, fields, lifecycle)\n"
            "  - Page Object instantiation pattern (getPageFactory? new? @PageInit?)\n"
            "  - Reporting wrapper usage (AtuReports, Reporter, etc.)\n"
            "  - Wait + assertion idioms\n"
            "  - @Test annotation attributes typically set (groups, dataProvider, priority)\n"
            "  - @AzureTestCaseId / linking annotations style\n"
            "  - Common helper method invocations\n"
            "  - Error handling + step-result reporting\n"
            "  - File / package naming patterns\n"
            "  - Anything else the team consistently does\n\n"
            "Output: Markdown. Be SPECIFIC — quote actual code snippets from "
            "the samples when it makes a point clearer. Maximum 1500 words."
        )
        user = f"Sample pairs from the team's test repo:\n\n{sample_block}"
        try:
            guide = sonnet.reason(
                system=system, user=user, max_tokens=3000, temperature=0.2,
            ).strip()
        except Exception as exc:
            self.log.warning("Style-guide distillation failed: %s", exc)
            return ""

        self._style_guide_path.parent.mkdir(parents=True, exist_ok=True)
        self._style_guide_path.write_text(guide, encoding="utf-8")
        self.log.info("Team style guide written: %s (%d chars)", self._style_guide_path, len(guide))
        return guide

    # ─────────────────────────────────────────────────────────────────────
    # Internals
    # ─────────────────────────────────────────────────────────────────────
    def _ensure_repos(self):
        if self._repos is None:
            if self.cfg.has_local_repo:
                from apex.codegen.local_repo_source import LocalRepoSource
                self._repos = LocalRepoSource(self.cfg.local_repo_path)
            else:
                from apex.ado.repos_client import ReposClient
                self._repos = ReposClient()
        return self._repos

    def _ensure_tfs(self):
        """Return a TFS client wrapper, or None if no TFS access is configured."""
        if self._tfs is not None:
            return self._tfs
        if not self.cfg.has_azure:
            self.log.warning("Cannot build training corpus — no Azure DevOps configured")
            return None
        try:
            from apex.ado.test_plans_client import TestPlansClient
            self._tfs = TestPlansClient()
            return self._tfs
        except Exception as exc:
            self.log.warning("TFS client init failed: %s", exc)
            return None

    def _load_state(self) -> Dict[str, str]:
        if not self._state_path.exists():
            return {}
        try:
            return json.loads(self._state_path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _save_state(self, state: Dict[str, str]) -> None:
        try:
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            self._state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
        except OSError as exc:
            self.log.warning("Could not persist training-corpus state: %s", exc)
