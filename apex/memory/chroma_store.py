"""ChromaDB-backed vector store for APEX runs and bug findings.

Two collections:
  - ``apex_runs``  — one document per ApexRunResult (title + module + bug summary).
  - ``apex_bugs``  — one document per BugFinding (title + description + module + cat).

Embeddings are computed by APEX (via ``EmbeddingClient``) rather than by Chroma's
default function so we control the model + provider.

Storage path:
  ``<cfg.reports_dir>/../chroma`` — sibling to reports/, kept inside the project
  so demos are self-contained. Falls back to in-memory if Chroma is unavailable.
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from apex.config import get_config
from apex.memory.embedding_client import EmbeddingClient
from apex.utils.logger import get_logger


class ChromaStore:
    """Thin wrapper over a persistent Chroma client. Survives without chromadb installed."""

    RUNS = "apex_runs"
    BUGS = "apex_bugs"
    HEALS = "apex_heals"
    PAGE_OBJECTS = "apex_page_objects"
    TRAINING_PAIRS = "apex_training_pairs"

    def __init__(self, *, embedder: Optional[EmbeddingClient] = None) -> None:
        self.cfg = get_config()
        self.log = get_logger("MEMORY-CHROMA")
        self.embedder = embedder or EmbeddingClient()
        self._client = None
        self._available: Optional[bool] = None
        self._collections: Dict[str, Any] = {}

    # ─────────────────────────────────────────────────────────────────────
    @property
    def available(self) -> bool:
        if self._available is None:
            self._available = self._init_client()
        return bool(self._available)

    def _init_client(self) -> bool:
        if not self.embedder.available:
            self.log.warning("Embedder unavailable — memory will be disabled this session")
            return False
        try:
            import chromadb  # type: ignore
            persist_dir = Path(self.cfg.reports_dir).parent / "chroma"
            persist_dir.mkdir(parents=True, exist_ok=True)
            self._client = chromadb.PersistentClient(path=str(persist_dir))
            self.log.info("Chroma persistent store at %s", persist_dir)
            return True
        except Exception as exc:
            self.log.warning("Chroma unavailable (%s) — memory disabled", exc)
            return False

    def _collection(self, name: str):
        if name in self._collections:
            return self._collections[name]
        col = self._client.get_or_create_collection(name=name)  # type: ignore[union-attr]
        self._collections[name] = col
        return col

    # ─────────────────────────────────────────────────────────────────────
    # Writes
    # ─────────────────────────────────────────────────────────────────────
    def add(
        self,
        *,
        collection: str,
        ids: Sequence[str],
        documents: Sequence[str],
        metadatas: Sequence[Dict[str, Any]],
    ) -> None:
        if not self.available or not ids:
            return
        try:
            embeddings = self.embedder.embed(list(documents))
            self._collection(collection).add(
                ids=list(ids),
                documents=list(documents),
                metadatas=[_sanitise_metadata(m) for m in metadatas],
                embeddings=embeddings,
            )
        except Exception as exc:
            self.log.warning("Chroma add to %s failed: %s", collection, exc)

    # ─────────────────────────────────────────────────────────────────────
    # Reads
    # ─────────────────────────────────────────────────────────────────────
    def query(
        self,
        *,
        collection: str,
        query_text: str,
        n_results: int = 5,
        where: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        if not self.available or not query_text:
            return []
        try:
            embedding = self.embedder.embed_one(query_text)
            res = self._collection(collection).query(
                query_embeddings=[embedding],
                n_results=n_results,
                where=where,
            )
        except Exception as exc:
            self.log.warning("Chroma query on %s failed: %s", collection, exc)
            return []
        # Chroma returns parallel arrays per query; we only sent one.
        ids = (res.get("ids") or [[]])[0]
        docs = (res.get("documents") or [[]])[0]
        metas = (res.get("metadatas") or [[]])[0]
        dists = (res.get("distances") or [[]])[0] if res.get("distances") else [None] * len(ids)
        return [
            {"id": i, "document": d, "metadata": m or {}, "distance": dist}
            for i, d, m, dist in zip(ids, docs, metas, dists)
        ]

    def count(self, collection: str) -> int:
        if not self.available:
            return 0
        try:
            return int(self._collection(collection).count())
        except Exception:
            return 0


def _sanitise_metadata(meta: Dict[str, Any]) -> Dict[str, Any]:
    """Chroma rejects nested dicts/lists in metadata. Coerce to scalars."""
    out: Dict[str, Any] = {}
    for k, v in meta.items():
        if isinstance(v, (str, int, float, bool)) or v is None:
            out[k] = v
        else:
            out[k] = str(v)
    return out
