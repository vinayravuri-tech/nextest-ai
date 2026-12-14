"""Unified embedding interface with provider fallback chain.

Resolution order
----------------
  1. OpenAI ``text-embedding-3-small`` if ``OPENAI_API_KEY`` is set and
     ``APEX_EMBEDDING_PROVIDER`` is not forced to something else.
  2. Local sentence-transformers/all-MiniLM-L6-v2 — only if it can be
     loaded WITHOUT touching the network. We check for:
       (a) ``APEX_EMBEDDING_MODEL_PATH`` pointing to a local model dir, OR
       (b) the model already cached under ``~/.cache/huggingface``.
     Either path → load locally with ``HF_HUB_OFFLINE=1``.
  3. **Lexical fallback** (hash-trick TF-IDF, ``HashedTfIdfEmbedder``).
     Pure Python, no internet, no model. Lower retrieval quality but
     keeps RAG / PO / memory working through any firewall.

Override via env
----------------
``APEX_EMBEDDING_PROVIDER`` ∈ {"openai", "sentence-transformers",
"lexical", "auto"} forces a specific provider. Default is "auto".

``APEX_EMBEDDING_MODEL_PATH`` points to a directory containing the
sentence-transformers all-MiniLM-L6-v2 model files (config.json,
pytorch_model.bin, tokenizer.json, etc.). When set, ST loads from disk
and the HF firewall is irrelevant.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import List, Optional

from apex.config import get_config
from apex.utils.logger import get_logger


class EmbeddingClient:
    """Picks the best available embedding provider at construction time."""

    PROVIDER_OPENAI = "openai"
    PROVIDER_LOCAL = "sentence-transformers"
    PROVIDER_LEXICAL = "lexical"
    PROVIDER_NONE = "none"

    LOCAL_MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
    LOCAL_DIM = 384
    OPENAI_DIM = 1536
    LEXICAL_DIM = 1024

    def __init__(self) -> None:
        self.cfg = get_config()
        self.log = get_logger("MEMORY-EMBED")
        self.provider = self._select_provider()
        self._openai = None
        self._local = None
        self._lexical = None
        self.dimension = self._dimension_for(self.provider)
        self.log.info("Embedding provider: %s (dim=%d)", self.provider, self.dimension)

    # ─────────────────────────────────────────────────────────────────────
    @property
    def available(self) -> bool:
        # Lexical is ALWAYS available — never None unless we forced it off.
        return self.provider != self.PROVIDER_NONE

    def embed(self, texts: List[str]) -> List[List[float]]:
        if not texts:
            return []
        if self.provider == self.PROVIDER_OPENAI:
            return self._embed_openai(texts)
        if self.provider == self.PROVIDER_LOCAL:
            return self._embed_local(texts)
        if self.provider == self.PROVIDER_LEXICAL:
            return self._embed_lexical(texts)
        raise RuntimeError("No embedding provider available")

    def embed_one(self, text: str) -> List[float]:
        return self.embed([text])[0]

    # ─────────────────────────────────────────────────────────────────────
    # Selection
    # ─────────────────────────────────────────────────────────────────────
    def _select_provider(self) -> str:
        """Honour APEX_EMBEDDING_PROVIDER override; otherwise auto-select.

        Auto-selection picks the highest-quality option that can ACTUALLY
        run in this environment — no provider is chosen if its
        prerequisites aren't satisfied.
        """
        forced = (os.getenv("APEX_EMBEDDING_PROVIDER") or "").strip().lower()
        valid = {self.PROVIDER_OPENAI, self.PROVIDER_LOCAL, self.PROVIDER_LEXICAL}
        if forced in valid:
            self.log.info("Embedding provider forced by env: %s", forced)
            return forced

        # 1. OpenAI — only if key is set AND we have network reachability
        # to api.openai.com. We don't ping eagerly; an OpenAI call that
        # fails will surface to the caller. has_openai is a cheap
        # signal that the user expects this path.
        if self.cfg.has_openai:
            return self.PROVIDER_OPENAI

        # 2. Local ST — only if we can avoid the network entirely.
        if self._has_loadable_local_model():
            os.environ.setdefault("HF_HUB_OFFLINE", "1")
            os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
            return self.PROVIDER_LOCAL

        # 3. Lexical fallback — always works.
        self.log.info(
            "Falling back to lexical embeddings — no OPENAI_API_KEY and no "
            "cached sentence-transformers model. Set OPENAI_API_KEY for "
            "semantic retrieval, or point APEX_EMBEDDING_MODEL_PATH at a "
            "local copy of all-MiniLM-L6-v2."
        )
        return self.PROVIDER_LEXICAL

    @staticmethod
    def _has_loadable_local_model() -> bool:
        """True iff sentence-transformers can load WITHOUT a network call."""
        # Explicit override.
        explicit = os.getenv("APEX_EMBEDDING_MODEL_PATH")
        if explicit and Path(explicit).is_dir() and (Path(explicit) / "config.json").exists():
            return True
        # HF cache location.
        cache_root = Path(os.getenv("HF_HOME", str(Path.home() / ".cache" / "huggingface")))
        # ST stores models under hub/models--<org>--<name>/snapshots/<sha>/.
        candidates = list(cache_root.rglob("config.json"))
        for c in candidates:
            parent_name = c.parent.parent.parent.name.lower() if c.parent.parent.parent else ""
            if "all-minilm-l6-v2" in parent_name or "all-minilm-l6-v2" in str(c).lower():
                return True
        return False

    def _dimension_for(self, provider: str) -> int:
        return {
            self.PROVIDER_OPENAI: self.OPENAI_DIM,
            self.PROVIDER_LOCAL: self.LOCAL_DIM,
            self.PROVIDER_LEXICAL: self.LEXICAL_DIM,
        }.get(provider, 0)

    # ─────────────────────────────────────────────────────────────────────
    # Providers
    # ─────────────────────────────────────────────────────────────────────
    def _embed_openai(self, texts: List[str]) -> List[List[float]]:
        if self._openai is None:
            from apex.brain.openai_embeddings import OpenAIEmbeddingsClient
            self._openai = OpenAIEmbeddingsClient()
        return self._openai.embed(texts)

    def _embed_local(self, texts: List[str]) -> List[List[float]]:
        if self._local is None:
            from sentence_transformers import SentenceTransformer  # type: ignore
            explicit = os.getenv("APEX_EMBEDDING_MODEL_PATH")
            target = explicit if explicit and Path(explicit).is_dir() else self.LOCAL_MODEL_NAME
            self.log.info("Loading sentence-transformers from %s (offline)", target)
            self._local = SentenceTransformer(target)
        embeddings = self._local.encode(texts, convert_to_numpy=False, show_progress_bar=False)
        return [list(map(float, emb)) for emb in embeddings]

    def _embed_lexical(self, texts: List[str]) -> List[List[float]]:
        if self._lexical is None:
            from apex.memory.lexical_embedder import HashedTfIdfEmbedder
            self._lexical = HashedTfIdfEmbedder(dim=self.LEXICAL_DIM)
        return self._lexical.embed(texts)

    def describe(self) -> dict:
        """Self-description for the capability beacon and the doctor."""
        return {
            "provider": self.provider,
            "dimension": self.dimension,
            "available": self.available,
            "forced_by_env": bool(os.getenv("APEX_EMBEDDING_PROVIDER")),
            "openai_key_set": self.cfg.has_openai,
            "model_path_set": bool(os.getenv("APEX_EMBEDDING_MODEL_PATH")),
        }
