"""OpenAI text-embedding-3-small client.

Used by the MemoryAgent when ``OPENAI_API_KEY`` is configured. When it isn't,
MemoryAgent falls back to a local sentence-transformers model — see
``apex.memory.embedding_client``.

The OpenAI SDK is imported lazily so APEX can run without the dependency
installed (only ``has_openai=True`` paths require it).
"""
from __future__ import annotations

from typing import List, Optional

from apex.config import get_config
from apex.utils.logger import get_logger
from apex.utils.retry import retry_api


class OpenAIEmbeddingsClient:
    """Wraps text-embedding-3-small with batching + retry."""

    DEFAULT_MODEL = "text-embedding-3-small"
    DIMENSIONS = 1536  # default for text-embedding-3-small

    def __init__(self, model: Optional[str] = None) -> None:
        self.cfg = get_config()
        if not self.cfg.has_openai:
            raise RuntimeError("OPENAI_API_KEY is not set; cannot construct OpenAIEmbeddingsClient")
        self.model = model or self.DEFAULT_MODEL
        self.log = get_logger("BRAIN-EMBED-OAI")
        self._client = None  # lazy

    def _ensure_client(self):
        if self._client is None:
            import openai  # type: ignore
            self._client = openai.OpenAI(api_key=self.cfg.openai_api_key)
        return self._client

    @retry_api()
    def embed(self, texts: List[str]) -> List[List[float]]:
        if not texts:
            return []
        client = self._ensure_client()
        # OpenAI accepts up to ~2048 inputs per call; typical APEX batches are tiny.
        response = client.embeddings.create(model=self.model, input=texts)
        return [item.embedding for item in response.data]

    def embed_one(self, text: str) -> List[float]:
        return self.embed([text])[0]
