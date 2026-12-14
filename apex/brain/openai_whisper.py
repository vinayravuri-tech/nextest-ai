"""OpenAI Whisper speech-to-text client.

Used by the voice input path — we hand it a WAV and get back the transcript.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from apex.config import get_config
from apex.utils.logger import get_logger
from apex.utils.retry import retry_api


class WhisperClient:
    """Lightweight wrapper over the Whisper transcription endpoint."""

    DEFAULT_MODEL = "whisper-1"

    def __init__(self, model: Optional[str] = None) -> None:
        self.cfg = get_config()
        if not self.cfg.has_openai:
            raise RuntimeError("OPENAI_API_KEY required for WhisperClient")
        self.model = model or self.DEFAULT_MODEL
        self.log = get_logger("BRAIN-WHISPER")
        self._client = None

    def _ensure_client(self):
        if self._client is None:
            import openai  # type: ignore
            self._client = openai.OpenAI(api_key=self.cfg.openai_api_key)
        return self._client

    @retry_api()
    def transcribe(self, audio_path: str) -> str:
        path = Path(audio_path)
        if not path.exists():
            raise FileNotFoundError(f"Audio file not found: {audio_path}")
        client = self._ensure_client()
        with path.open("rb") as fh:
            resp = client.audio.transcriptions.create(model=self.model, file=fh)
        return getattr(resp, "text", "") or ""
