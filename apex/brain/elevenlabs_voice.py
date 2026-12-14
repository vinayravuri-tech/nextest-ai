"""ElevenLabs voice synthesis client.

The voice output layer prefers ElevenLabs (most natural enterprise voice),
falls back to gTTS (free, lower quality), and finally to ``print`` so APEX
never blocks on voice.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from apex.config import get_config
from apex.utils.logger import get_logger


class ElevenLabsClient:
    """Synthesise spoken text into an MP3 file via the ElevenLabs API."""

    def __init__(self, *, voice_id: Optional[str] = None) -> None:
        self.cfg = get_config()
        self.log = get_logger("BRAIN-ELEVEN")
        self.voice_id = voice_id or self.cfg.elevenlabs_voice_id

    @property
    def available(self) -> bool:
        return self.cfg.has_elevenlabs and bool(self.voice_id)

    def synthesize(self, text: str, *, out_path: Path) -> Optional[Path]:
        if not self.available or not text.strip():
            return None
        try:
            from elevenlabs.client import ElevenLabs  # type: ignore
        except Exception as exc:
            self.log.warning("elevenlabs SDK unavailable (%s)", exc)
            return None

        try:
            client = ElevenLabs(api_key=self.cfg.elevenlabs_api_key)
            audio_iter = client.text_to_speech.convert(
                voice_id=self.voice_id,
                text=text,
                model_id="eleven_multilingual_v2",
            )
            out_path.parent.mkdir(parents=True, exist_ok=True)
            with out_path.open("wb") as fh:
                for chunk in audio_iter:
                    if chunk:
                        fh.write(chunk)
            self.log.info("ElevenLabs audio written: %s", out_path)
            return out_path
        except Exception as exc:
            self.log.error("ElevenLabs synthesis failed: %s", exc)
            return None
