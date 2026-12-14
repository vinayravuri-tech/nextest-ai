"""Voice input — capture mic audio, hand to Whisper, return transcript.

The audio capture path uses ``speech_recognition`` (sr) because it bundles
silence detection that pyaudio alone doesn't provide. pyaudio is platform-
specific; if it isn't installed we surface a friendly message rather than
crashing.
"""
from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Optional

from apex.brain.openai_whisper import WhisperClient
from apex.config import get_config
from apex.utils.logger import get_logger


class VoiceInput:
    """Listen for a single utterance and return its transcript."""

    DEFAULT_TIMEOUT = 8.0          # seconds to wait for speech to start
    DEFAULT_PHRASE_LIMIT = 30.0    # max length of a single utterance

    def __init__(self, *, whisper: Optional[WhisperClient] = None) -> None:
        self.cfg = get_config()
        self.log = get_logger("VOICE-IN")
        self.whisper = whisper

    @property
    def available(self) -> bool:
        if not self.cfg.has_openai:
            return False
        try:
            import speech_recognition  # type: ignore  # noqa: F401
            import pyaudio  # type: ignore  # noqa: F401
        except Exception:
            return False
        return True

    def listen_for_goal(
        self,
        *,
        timeout: float = DEFAULT_TIMEOUT,
        phrase_time_limit: float = DEFAULT_PHRASE_LIMIT,
    ) -> str:
        """Block until a phrase ends; return the Whisper transcript."""
        if not self.cfg.has_openai:
            raise RuntimeError("OPENAI_API_KEY required for voice input (Whisper)")

        try:
            import speech_recognition as sr  # type: ignore
        except Exception as exc:
            raise RuntimeError(f"speech_recognition not installed: {exc}") from exc

        recognizer = sr.Recognizer()
        with sr.Microphone() as source:
            self.log.info("Calibrating ambient noise...")
            recognizer.adjust_for_ambient_noise(source, duration=0.5)
            self.log.info("Listening — speak your goal")
            audio = recognizer.listen(source, timeout=timeout, phrase_time_limit=phrase_time_limit)

        wav_bytes = audio.get_wav_data()
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as fh:
            fh.write(wav_bytes)
            tmp_path = Path(fh.name)
        try:
            client = self.whisper or WhisperClient()
            text = client.transcribe(str(tmp_path)).strip()
            self.log.info("Transcribed: %s", text)
            return text
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
