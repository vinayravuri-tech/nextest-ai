"""Screenshot + lightweight session video recording.

For Phase 1+2 we focus on screenshots (the data NavigatorAgent and Vision
need). Video recording is implemented as a background thread that grabs a
screenshot every N ms and stitches them into an MP4. This is good enough
for Gemini's full-session analysis in Phase 5 and avoids the OS-level screen
capture permissions a true desktop recorder would need.
"""
from __future__ import annotations

import base64
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
from selenium.webdriver.remote.webdriver import WebDriver

from apex.config import get_config
from apex.utils.file_utils import safe_filename
from apex.utils.logger import get_logger

_log = get_logger("BROWSER-CAPTURE")


class ScreenCapture:
    """Per-session screenshot + video recorder."""

    def __init__(self, driver: WebDriver, session_id: str):
        self.driver = driver
        self.session_id = session_id
        cfg = get_config()
        self.screenshots_dir = Path(cfg.screenshots_dir) / session_id
        self.videos_dir = Path(cfg.videos_dir)
        self.screenshots_dir.mkdir(parents=True, exist_ok=True)
        self.videos_dir.mkdir(parents=True, exist_ok=True)

        self._recording = False
        self._record_thread: Optional[threading.Thread] = None
        self._frames: list[np.ndarray] = []
        self._record_interval = max(0.1, cfg.screenshot_delay_ms / 1000.0)
        self._video_path: Optional[Path] = None

    # ── Screenshots ─────────────────────────────────────────────────────
    def capture(self, step_label: str) -> tuple[Path, str]:
        """Capture current viewport. Returns (path, base64-png)."""
        timestamp = datetime.now().strftime("%H%M%S-%f")[:-3]
        filename = f"{timestamp}-{safe_filename(step_label)}.png"
        path = self.screenshots_dir / filename
        png_bytes = self.driver.get_screenshot_as_png()
        path.write_bytes(png_bytes)
        return path, base64.b64encode(png_bytes).decode("ascii")

    def b64_of(self, path: Path) -> str:
        """Re-read a saved screenshot as base64 (for vision calls)."""
        return base64.b64encode(Path(path).read_bytes()).decode("ascii")

    # ── Video recording ─────────────────────────────────────────────────
    def start_recording(self) -> None:
        if self._recording:
            return
        self._recording = True
        self._frames = []
        self._record_thread = threading.Thread(target=self._record_loop, daemon=True)
        self._record_thread.start()
        _log.debug("Started session video recording (interval=%.2fs)", self._record_interval)

    def stop_recording(self) -> Optional[Path]:
        """Stop recording and write out the MP4. Returns the path, or None if no frames."""
        if not self._recording:
            return self._video_path
        self._recording = False
        if self._record_thread:
            self._record_thread.join(timeout=5.0)
        if not self._frames:
            _log.warning("No frames captured — skipping video write")
            return None

        height, width, _ = self._frames[0].shape
        out_path = self.videos_dir / f"{self.session_id}.mp4"
        # mp4v is broadly available; OpenCV uses BGR which is what we already produce.
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        # Effective FPS = 1 / interval, but cap at 10 to keep file sizes sane.
        fps = min(10.0, max(1.0, 1.0 / self._record_interval))
        writer = cv2.VideoWriter(str(out_path), fourcc, fps, (width, height))
        try:
            for frame in self._frames:
                writer.write(frame)
        finally:
            writer.release()
        _log.info("Session video written: %s (%d frames @ %.1f fps)", out_path, len(self._frames), fps)
        self._video_path = out_path
        self._frames = []
        return out_path

    def _record_loop(self) -> None:
        while self._recording:
            try:
                png = self.driver.get_screenshot_as_png()
                arr = np.frombuffer(png, dtype=np.uint8)
                frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                if frame is not None:
                    # Normalise to a fixed size — OpenCV's writer requires a
                    # constant frame size or it silently drops frames.
                    if not self._frames:
                        self._target_size = frame.shape[1], frame.shape[0]
                    elif (frame.shape[1], frame.shape[0]) != self._target_size:
                        frame = cv2.resize(frame, self._target_size)
                    self._frames.append(frame)
            except Exception as exc:  # pragma: no cover — recording is best-effort
                _log.debug("Frame capture failed: %s", exc)
            time.sleep(self._record_interval)
