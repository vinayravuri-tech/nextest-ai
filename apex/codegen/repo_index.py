"""RepoIndex — RAG index over the team's Java test files.

Indexing flow (incremental):
  1. ``list_files`` against Azure Repos to enumerate Java test classes.
  2. For each file, compare its current ``objectId`` (Git SHA) against the
     last-indexed SHA recorded in ``repo_index_state.json``.
  3. Embed only files whose SHA changed (or new files).
  4. Persist the updated SHA map.

Retrieval flow:
  - Build a query string from the test case (title + module + first few step
    actions) — this is the same shape as the documents we indexed.
  - Run a Chroma similarity search; return the top-N hits as
    ``[{"path": ..., "content": ..., "distance": ...}]``.

Document text we embed is the full file source, capped at MAX_INDEX_BYTES so
giant helpers don't dominate the vector space.

Dependencies:
  - ``EmbeddingClient`` (OpenAI primary, sentence-transformers fallback)
  - ``ChromaStore``    (no-op when chromadb isn't installed)
  - ``ReposClient``    (no-op when Azure isn't configured)

If any dependency is unavailable, ``RepoIndex.available`` returns False and
``retrieve_similar`` returns an empty list — the CoderAgent then falls back
to bundled samples.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from apex.config import get_config
from apex.memory.chroma_store import ChromaStore
from apex.memory.embedding_client import EmbeddingClient
from apex.utils.logger import get_logger


COLLECTION = "apex_repo_code"
INDEX_STATE_FILE = "repo_index_state.json"
DEFAULT_PATH_PREFIX = "/src/test/java"
MAX_INDEX_BYTES = 16_000  # cap per-file content used for embedding


class RepoIndex:
    """RAG index over the team's Java test files."""

    def __init__(
        self,
        *,
        embedder: Optional[EmbeddingClient] = None,
        store: Optional[ChromaStore] = None,
        repos_client: Optional[object] = None,
    ) -> None:
        self.cfg = get_config()
        self.log = get_logger("CODER-RAG")
        self.embedder = embedder or EmbeddingClient()
        self.store = store or ChromaStore(embedder=self.embedder)
        self._repos = repos_client
        self._state_path = Path(self.cfg.reports_dir).parent / "models" / INDEX_STATE_FILE

    # ─────────────────────────────────────────────────────────────────────
    @property
    def available(self) -> bool:
        """True only if every dependency we need is up.

        Either a local repo path (preferred — cheap, no network) OR a
        configured Azure Repos backend works as the source. The embedder
        and Chroma store are always required regardless of source.
        """
        has_source = self.cfg.has_local_repo or (
            self.cfg.has_azure and bool(self.cfg.azure_repo_name)
        )
        return has_source and self.embedder.available and self.store.available

    def _ensure_repos(self):
        """Return the right read source: local-first, Azure second."""
        if self._repos is None:
            if self.cfg.has_local_repo:
                from apex.codegen.local_repo_source import LocalRepoSource
                self._repos = LocalRepoSource(self.cfg.local_repo_path)
                self.log.info("Indexing from local repo at %s", self.cfg.local_repo_path)
            else:
                from apex.ado.repos_client import ReposClient
                self._repos = ReposClient()
        return self._repos

    # ─────────────────────────────────────────────────────────────────────
    # Indexing
    # ─────────────────────────────────────────────────────────────────────
    def index_if_stale(self, *, path_prefix: str = DEFAULT_PATH_PREFIX, force: bool = False) -> int:
        """Pull the file list and embed any new/changed files.

        Returns the number of files (re-)embedded this run.
        """
        if not self.available:
            self.log.info(
                "RepoIndex unavailable (local=%s azure=%s embedder=%s chroma=%s) — skipping index",
                self.cfg.has_local_repo, self.cfg.has_azure,
                self.embedder.available, self.store.available,
            )
            return 0

        repos = self._ensure_repos()
        try:
            files = repos.list_files(path_prefix=path_prefix, extension=".java")
        except Exception as exc:
            self.log.warning("Repo listing failed: %s", exc)
            return 0
        if not files:
            self.log.info("No Java files found under %s", path_prefix)
            return 0

        state = {} if force else self._load_state()
        to_index: List[Dict[str, Any]] = []
        for f in files:
            path = f.get("path") or ""
            obj_id = f.get("objectId") or ""
            if not path.lower().endswith(".java"):
                continue
            if state.get(path) == obj_id:
                continue
            to_index.append(f)

        if not to_index:
            self.log.info("RepoIndex up to date (%d files, no changes)", len(files))
            return 0

        self.log.info("Indexing %d Java file(s) (out of %d total)...", len(to_index), len(files))

        ids: List[str] = []
        documents: List[str] = []
        metadatas: List[Dict[str, Any]] = []
        new_state = dict(state)

        for f in to_index:
            path = f["path"]
            obj_id = f.get("objectId") or ""
            try:
                content = repos.get_file_content(path=path)
            except Exception as exc:
                self.log.debug("Could not fetch %s: %s", path, exc)
                continue
            if not content:
                continue
            ids.append(path)
            documents.append(content[:MAX_INDEX_BYTES])
            metadatas.append({
                "path": path,
                "objectId": obj_id,
                "size": int(f.get("size") or 0),
                "module": _module_of(path),
            })
            new_state[path] = obj_id

        if ids:
            self.store.add(
                collection=COLLECTION,
                ids=ids,
                documents=documents,
                metadatas=metadatas,
            )
        self._save_state(new_state)
        self.log.info("Indexed %d file(s); index now contains %d total",
                      len(ids), self.store.count(COLLECTION))
        return len(ids)

    # ─────────────────────────────────────────────────────────────────────
    # Retrieval
    # ─────────────────────────────────────────────────────────────────────
    def retrieve_similar(self, *, query_text: str, n_results: int = 3) -> List[Dict[str, str]]:
        """Return up to ``n_results`` Java files most similar to ``query_text``.

        Each result: ``{"path": ..., "content": ..., "distance": float}``.
        """
        if not self.available or not query_text:
            return []
        hits = self.store.query(
            collection=COLLECTION,
            query_text=query_text,
            n_results=n_results,
        )
        out: List[Dict[str, str]] = []
        for hit in hits:
            out.append({
                "path": hit.get("metadata", {}).get("path") or hit.get("id", "?"),
                "content": hit.get("document", "") or "",
                "distance": hit.get("distance"),
            })
        return out

    # ─────────────────────────────────────────────────────────────────────
    # Persistence
    # ─────────────────────────────────────────────────────────────────────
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
            self.log.warning("Could not persist index state: %s", exc)


def _module_of(path: str) -> str:
    """Reuse ConventionLearner's right-to-left container-walk so RAG metadata
    matches the bucketing used elsewhere."""
    from apex.codegen.convention_learner import _extract_module
    return _extract_module(path)
