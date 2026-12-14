"""Voice output — synthesise a spoken summary of a run result.

Provider chain (best to worst, each falls back if the prior fails):
  1. ElevenLabs (most natural)
  2. gTTS  (free, decent)
  3. ``print``  (always works)

The agent generates a 4-sentence briefing via Sonnet first, then renders
it through whichever provider is configured. Audio is written to disk
under ``output/reports/<session>.mp3`` for replay.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from apex.brain.claude_sonnet import ClaudeSonnetClient
from apex.brain.elevenlabs_voice import ElevenLabsClient
from apex.brain.prompt_library import PromptLibrary
from apex.config import get_config
from apex.models.apex_run_result import ApexRunResult
from apex.utils.logger import get_logger


class VoiceOutput:
    """Briefing synthesiser — prose first, audio second."""

    def __init__(
        self,
        *,
        sonnet: Optional[ClaudeSonnetClient] = None,
        elevenlabs: Optional[ElevenLabsClient] = None,
    ) -> None:
        self.cfg = get_config()
        self.log = get_logger("VOICE-OUT")
        self.sonnet = sonnet or ClaudeSonnetClient()
        self.elevenlabs = elevenlabs

    # ─────────────────────────────────────────────────────────────────────
    def speak_run_summary(self, run_result: ApexRunResult) -> str:
        """Return the briefing text. Audio file path (if any) is logged."""
        text = self._briefing_text(run_result)
        if not text:
            return ""

        out_path = Path(self.cfg.reports_dir) / f"{run_result.session_id}.mp3"
        if self._try_elevenlabs(text, out_path):
            return text
        if self._try_gtts(text, out_path):
            return text

        # Final fallback — make it visible at least.
        self.log.info("[VOICE BRIEFING] %s", text)
        return text

    # ─────────────────────────────────────────────────────────────────────
    def _briefing_text(self, run_result: ApexRunResult) -> str:
        try:
            return self.sonnet.reason(
                system=PromptLibrary.VOICE_BRIEFING_SYSTEM,
                user=PromptLibrary.user_voice_briefing(run_result.to_dict()),
                max_tokens=300,
                temperature=0.5,
            ).strip()
        except Exception as exc:
            self.log.warning("Briefing text generation failed: %s", exc)
            return self._fallback_briefing(run_result)

    @staticmethod
    def _fallback_briefing(run_result: ApexRunResult) -> str:
        bug_count = len(run_result.bugs_found)
        critical = len(run_result.critical_bugs)
        if bug_count == 0:
            return (
                f"APEX run complete for {run_result.test_case.id}. "
                f"All {run_result.passed_steps} steps passed and no bugs were detected. "
                "A fresh Java test script and run report are ready for review."
            )
        return (
            f"APEX run complete for {run_result.test_case.id}. "
            f"It found {bug_count} bug{'s' if bug_count != 1 else ''}"
            f"{f', {critical} critical' if critical else ''}. "
            f"Out of {run_result.total_steps} steps, {run_result.passed_steps} passed. "
            "The full evidence and a generated Java test are attached in the report."
        )

    # ─────────────────────────────────────────────────────────────────────
    # Provider attempts
    # ─────────────────────────────────────────────────────────────────────
    def _try_elevenlabs(self, text: str, out_path: Path) -> bool:
        client = self.elevenlabs or ElevenLabsClient()
        if not client.available:
            return False
        result = client.synthesize(text, out_path=out_path)
        return result is not None

    def _try_gtts(self, text: str, out_path: Path) -> bool:
        try:
            from gtts import gTTS  # type: ignore
        except Exception as exc:
            self.log.debug("gTTS not available: %s", exc)
            return False
        try:
            tts = gTTS(text=text, lang="en")
            out_path.parent.mkdir(parents=True, exist_ok=True)
            tts.save(str(out_path))
            self.log.info("gTTS audio written: %s", out_path)
            return True
        except Exception as exc:
            self.log.warning("gTTS synthesis failed: %s", exc)
            return False
