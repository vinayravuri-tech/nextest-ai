"""Instant text-to-speech for voice acknowledgements.

Distinct from ``VoiceOutput`` (which generates a Sonnet briefing and
synthesises it to disk). This is the *interactive* surface — short,
immediate, no model call. Acknowledgements like "Running test case
1003" should land within ~50ms of dispatch.

Architecture
------------
A single dedicated **TTS worker thread** owns the pyttsx3 engine. All
``speak()`` calls just push the phrase onto a queue and return
instantly. The worker drains the queue, calling ``runAndWait()`` between
phrases. This is the cleanest way to handle pyttsx3's strict
single-thread requirement (Windows SAPI is COM-affine) without making
every voice ack block the FastAPI request thread.

Provider chain (best to worst)
------------------------------
  1. **pyttsx3** (offline, SAPI on Windows). Owned by the drain thread.
  2. **PowerShell SAPI** (Windows-only fallback if pyttsx3 fails to init).
  3. **gTTS + playsound** — last resort. Needs network. 1-2s latency.
  4. **Log + console print** — always works; falls through silently if
     no audio surface is available.
"""
from __future__ import annotations

import queue
import subprocess
import threading
import time
from pathlib import Path
from typing import Optional

from apex.utils.logger import get_logger


_QUEUE: "queue.Queue[Optional[str]]" = queue.Queue()
_WORKER_STARTED = False
_WORKER_LOCK = threading.Lock()
_PYTTSX3_FAILED = False


def speak(text: str, *, blocking: bool = False) -> bool:
    """Speak ``text``. Returns True if a provider accepted it.

    ``blocking=False`` (default) returns immediately; the phrase is
    queued for the drain thread. ``blocking=True`` waits until that
    queue is empty AND the engine has finished — needed for CLI paths
    where the process exits right after.
    """
    log = get_logger("VOICE-TTS")
    text = (text or "").strip()
    if not text:
        return False

    # Try the queue path first (pyttsx3 owned by worker).
    if not _PYTTSX3_FAILED:
        _ensure_worker()
        _QUEUE.put(text)
        if blocking:
            _QUEUE.join()
        return True

    if _try_powershell_sapi(text, log=log):
        return True
    if _try_gtts_play(text, log=log):
        return True

    log.info("[TTS-FALLBACK] %s", text)
    return False


# ────────────────────────────────────────────────────────────────────────
# Worker
# ────────────────────────────────────────────────────────────────────────
def _ensure_worker() -> None:
    global _WORKER_STARTED
    if _WORKER_STARTED:
        return
    with _WORKER_LOCK:
        if _WORKER_STARTED:
            return
        t = threading.Thread(target=_worker_loop, name="apex-tts-worker", daemon=True)
        t.start()
        _WORKER_STARTED = True


def _worker_loop() -> None:
    """Owns the pyttsx3 engine. Drains the speak queue one phrase at a time."""
    global _PYTTSX3_FAILED
    log = get_logger("VOICE-TTS")
    engine = None
    try:
        import pyttsx3  # type: ignore[import-not-found]
        engine = pyttsx3.init()
        # ~175wpm is comfortable for short acknowledgements.
        try:
            engine.setProperty("rate", 175)
        except Exception:
            pass
    except ImportError:
        _PYTTSX3_FAILED = True
        log.debug("pyttsx3 not installed; speak() will fall through")
        return
    except Exception as exc:
        _PYTTSX3_FAILED = True
        log.debug("pyttsx3 init failed: %s; speak() will fall through", exc)
        return

    while True:
        text = _QUEUE.get()
        try:
            if text is None:
                return  # poison pill (used by tests)
            try:
                engine.say(text)
                engine.runAndWait()
            except Exception as exc:
                log.debug("pyttsx3 say/runAndWait failed: %s", exc)
        finally:
            _QUEUE.task_done()


# ────────────────────────────────────────────────────────────────────────
# Fallback providers
# ────────────────────────────────────────────────────────────────────────
def _try_powershell_sapi(text: str, *, log) -> bool:
    """Windows SAPI via PowerShell. Detached so it doesn't block us."""
    safe = text.replace("'", "''")
    cmd = [
        "powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
        f"Add-Type -AssemblyName System.Speech; "
        f"(New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak('{safe}')",
    ]
    try:
        subprocess.Popen(
            cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return True
    except OSError as exc:
        log.debug("PowerShell SAPI launch failed: %s", exc)
        return False


def _try_gtts_play(text: str, *, log) -> bool:
    try:
        from gtts import gTTS  # type: ignore
    except ImportError:
        return False
    try:
        from playsound import playsound  # type: ignore[import-not-found]
    except ImportError:
        playsound = None  # type: ignore[assignment]

    import tempfile
    try:
        tts = gTTS(text=text, lang="en")
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as fh:
            tmp = Path(fh.name)
        tts.save(str(tmp))
    except Exception as exc:
        log.debug("gTTS render failed: %s", exc)
        return False
    if playsound is None:
        log.debug("playsound missing; gTTS rendered file at %s but couldn't play it", tmp)
        return False
    try:
        threading.Thread(target=lambda: playsound(str(tmp)), daemon=True).start()
        return True
    except Exception as exc:
        log.debug("playsound failed: %s", exc)
        return False
