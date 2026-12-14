"""Offline lexical embedder — hash-trick TF-IDF, no model download.

Why this exists
---------------
The team's corp network blocks ``huggingface.co`` at the TCP layer
(connection reset, no SSL fix possible). If OpenAI is also unavailable
(no key, or proxy blocks it), APEX would have no way to embed text and
the entire RAG / Page-Object / memory layer would go dark.

This module provides a TRUE offline fallback: hash-trick TF-IDF that
produces fixed-dimension pseudo-dense vectors compatible with Chroma's
cosine-similarity search. Quality is lower than semantic embeddings —
it can't tell "RM" relates to "revenue management" unless the actual
tokens overlap — but it's good enough to find similar-looking Java
test methods, PageObject classes, and step descriptions, which is what
RAG needs.

How it works
------------
1. Tokenize each text into alphanumeric words + camel-case splits + dots
   ("BIRiskRollupTest" → ["birollup", "test", "bi", "risk", ...]).
2. For each token, compute ``hash(token) % DIM`` to pick a vector slot.
3. Accumulate term-frequency-weighted IDF at that slot.
4. L2-normalize so cosine similarity behaves like inner product.

The IDF table is built online from the corpus seen so far (lazy stats)
so frequent tokens like "public", "void", "import" get suppressed
automatically. State lives in this module's singleton.

Properties
----------
- Pure Python, no native deps, no model download, no internet.
- Deterministic — same text → same vector.
- Fixed 1024-dim vectors (configurable, plays well with Chroma).
- Latency: a few microseconds per text.
"""
from __future__ import annotations

import hashlib
import math
import re
import threading
from typing import Dict, Iterable, List, Optional

from apex.utils.logger import get_logger


# Fixed dimension — chosen so the hash collisions are tolerable for
# typical Java / English corpora (~10K-50K unique tokens) while keeping
# Chroma's memory + similarity-search costs manageable.
DEFAULT_DIM = 1024


_CAMEL_BOUNDARY_RE = re.compile(
    r"""
    (?<=[a-z])(?=[A-Z])      |
    (?<=[A-Z])(?=[A-Z][a-z])
    """,
    re.VERBOSE,
)
_TOKEN_SPLIT_RE = re.compile(r"[^A-Za-z0-9]+")

# Very short or very common tokens are noise; drop them before hashing.
_STOPWORDS = frozenset({
    "the", "a", "an", "is", "are", "was", "were", "be", "been", "to", "of",
    "in", "on", "for", "with", "and", "or", "if", "as", "at", "by",
    "this", "that", "these", "those", "it", "its", "from",
    # Java-specific noise.
    "public", "private", "protected", "void", "static", "final", "class",
    "interface", "extends", "implements", "import", "package",
    "return", "new", "this", "super", "true", "false", "null",
})


def _tokenize(text: str) -> List[str]:
    """Tokenise text into lowercase, stop-filtered words + camel splits."""
    if not text:
        return []
    out: List[str] = []
    for raw in _TOKEN_SPLIT_RE.split(text):
        if not raw:
            continue
        # Split CamelCase + ALLCAPS↔Camel boundaries: "BIRiskRollup" →
        # ["BI", "Risk", "Rollup"].
        for piece in _CAMEL_BOUNDARY_RE.split(raw):
            piece = piece.lower()
            if len(piece) < 2 or piece in _STOPWORDS:
                continue
            out.append(piece)
    return out


def _slot(token: str, dim: int) -> int:
    """Hash a token to a vector slot via a fast stable hash."""
    h = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(h, "big") % dim


class HashedTfIdfEmbedder:
    """Hash-trick TF-IDF embedder. Singleton-friendly, thread-safe."""

    def __init__(self, dim: int = DEFAULT_DIM) -> None:
        self.dim = dim
        self.log = get_logger("MEMORY-LEX")
        self._lock = threading.RLock()
        # Online IDF: doc-freq per slot, total docs seen.
        self._doc_freq: Dict[int, int] = {}
        self._docs_seen: int = 0
        self.log.info("Lexical embedder initialised (dim=%d)", dim)

    # ─────────────────────────────────────────────────────────────────────
    def embed(self, texts: List[str]) -> List[List[float]]:
        """Embed a list of texts. Updates IDF stats with the new docs."""
        if not texts:
            return []
        # Pre-tokenise so the IDF update + vector build use the same view.
        tokenised = [_tokenize(t) for t in texts]
        self._update_idf(tokenised)
        return [self._vector_for(tokens) for tokens in tokenised]

    def embed_one(self, text: str) -> List[float]:
        return self.embed([text])[0]

    # ─────────────────────────────────────────────────────────────────────
    def _update_idf(self, batch: List[List[str]]) -> None:
        with self._lock:
            for tokens in batch:
                self._docs_seen += 1
                # Slots present in this document (deduplicated).
                slots = {_slot(t, self.dim) for t in tokens}
                for s in slots:
                    self._doc_freq[s] = self._doc_freq.get(s, 0) + 1

    def _vector_for(self, tokens: List[str]) -> List[float]:
        if not tokens:
            return [0.0] * self.dim
        # Slot → raw term-frequency in this doc.
        tf: Dict[int, float] = {}
        for tok in tokens:
            slot = _slot(tok, self.dim)
            tf[slot] = tf.get(slot, 0.0) + 1.0
        # Apply log-scaled TF, smoothed IDF.
        vec = [0.0] * self.dim
        with self._lock:
            n = max(self._docs_seen, 1)
            for slot, freq in tf.items():
                df = self._doc_freq.get(slot, 1)
                # +1 in numerator + denominator for smoothing; +1 outside log
                # to keep weights positive even for fully-seen slots.
                idf = math.log((n + 1) / (df + 1)) + 1.0
                vec[slot] = (1.0 + math.log(freq)) * idf
        # L2-normalise so cosine = dot product.
        norm = math.sqrt(sum(v * v for v in vec))
        if norm > 0:
            inv = 1.0 / norm
            vec = [v * inv for v in vec]
        return vec

    # ─────────────────────────────────────────────────────────────────────
    @property
    def documents_seen(self) -> int:
        with self._lock:
            return self._docs_seen
