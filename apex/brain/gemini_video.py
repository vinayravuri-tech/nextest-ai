"""Gemini video analysis client.

Sends a session MP4 to Gemini and parses a list of timestamped findings —
animation glitches, layout shifts, race conditions visible in the recording,
loading-state inconsistencies, etc.

Lazy import: ``google.generativeai`` is only loaded when
``GOOGLE_API_KEY`` is set. Without it, ``available`` returns False and the
caller skips the analysis.
"""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from apex.brain._base_claude import extract_json
from apex.config import get_config
from apex.models.bug_finding import VideoFinding
from apex.utils.logger import get_logger
from apex.utils.retry import retry_api


_VIDEO_PROMPT = (
    "You are analysing a browser session recording for QA purposes.\n"
    "Watch this recording carefully and identify:\n"
    "  1. Visual glitches, flickers, or animation errors\n"
    "  2. Elements that appear or disappear unexpectedly\n"
    "  3. Timing issues — things that happen too fast or too slow\n"
    "  4. Layout shifts or reflow problems\n"
    "  5. Scroll or transition glitches\n"
    "  6. Loading-state inconsistencies\n\n"
    "Return ONLY valid JSON. Schema:\n"
    '{"findings": [\n'
    '  {"timestamp_seconds": 12.4, "description": "...", "severity": "CRITICAL|HIGH|MEDIUM|LOW",\n'
    '   "category": "Animation|Layout|Timing|Loading|Other", "impact": "..."}\n'
    "]}"
)


class GeminiVideoClient:
    """Wrapper around Gemini's multimodal video analysis."""

    def __init__(self, model: Optional[str] = None) -> None:
        self.cfg = get_config()
        self.log = get_logger("BRAIN-GEMINI")
        self.model_name = model or self.cfg.model_gemini
        self._model = None

    @property
    def available(self) -> bool:
        return self.cfg.has_gemini

    @retry_api()
    def analyse_session(self, video_path: str) -> List[VideoFinding]:
        path = Path(video_path)
        if not self.available or not path.exists():
            return []

        try:
            import google.generativeai as genai  # type: ignore
        except Exception as exc:
            self.log.warning("google-generativeai not installed: %s", exc)
            return []

        try:
            genai.configure(api_key=self.cfg.google_api_key)

            self.log.info("Uploading session video to Gemini (%.1f MB)...", path.stat().st_size / 1024 / 1024)
            uploaded = genai.upload_file(path=str(path), mime_type="video/mp4")
            # The SDK requires waiting until the file is "ACTIVE" before sending.
            # Ten 1-second polls is plenty for a few-MB clip.
            for _ in range(10):
                refreshed = genai.get_file(uploaded.name)
                if getattr(refreshed, "state", None) and str(refreshed.state).endswith("ACTIVE"):
                    break

            if self._model is None:
                self._model = genai.GenerativeModel(self.model_name)

            response = self._model.generate_content([_VIDEO_PROMPT, uploaded])
            text = getattr(response, "text", "") or ""
            data = extract_json(text)
        except Exception as exc:
            self.log.error("Gemini video analysis failed: %s", exc)
            return []

        results: List[VideoFinding] = []
        for entry in data.get("findings") or []:
            if not isinstance(entry, dict):
                continue
            results.append(VideoFinding(
                timestamp_seconds=float(entry.get("timestamp_seconds") or 0.0),
                description=str(entry.get("description") or ""),
                severity=str(entry.get("severity") or "LOW").upper(),
                category=str(entry.get("category") or "Visual"),
                impact=str(entry.get("impact") or ""),
            ))
        if results:
            self.log.info("Gemini found %d video-level finding(s)", len(results))
        return results
