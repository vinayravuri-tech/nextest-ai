"""VoiceShell — the "Hey APEX, do X" surface.

Two operating modes
-------------------
  * **push-to-talk** — user hits Ctrl+Shift+V (or clicks the tray entry);
    we capture one utterance, transcribe, dispatch. Privacy-respecting:
    the mic is OFF unless the user explicitly invokes capture.
  * **wake-word** — opt-in. A background thread continuously listens via
    speech_recognition's silence-detection; each captured phrase is sent
    to Whisper; if the transcript starts with "Hey APEX" / "APEX" we
    treat the rest as a command, otherwise discard. The microphone is
    only sending audio to OpenAI when SPEECH is detected (energy-based
    VAD), not 24/7.

Dispatch
--------
Every captured transcript flows through one ``dispatch(text)`` method:

  1. Strip the wake word (if present).
  2. Classify the intent (rule first, Sonnet fallback). See ``intent.py``.
  3. Map the intent to an action — most go through ``ShellRuntime``;
     a few (open_dashboard, open_latest_ide, status, cost) call into the
     shell's other surfaces directly.
  4. Speak a short acknowledgement using ``tts.speak``.

The voice loop NEVER blocks the rest of the shell — capture/transcribe
happens on a daemon thread; the dispatch handoff is non-blocking
(``submit_job`` returns immediately even when the worker is busy).
"""
from __future__ import annotations

import threading
import time
import webbrowser
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from apex.shell.runtime import (
    JOB_KIND_DB, JOB_KIND_GOAL, JOB_KIND_TC, ShellRuntime, get_runtime,
)
from apex.utils.logger import get_logger
from apex.voice.intent import Intent, classify, has_wake_word, strip_wake_word
from apex.voice.tts import speak as tts_speak


# Push-to-talk recording window (seconds). Whisper handles up to 25MB
# audio so we don't need a hard cap, but a sensible one helps avoid the
# "user walked away with mic open" case.
PUSH_TO_TALK_TIMEOUT_S = 6.0
PUSH_TO_TALK_PHRASE_LIMIT_S = 12.0

# Wake-word loop tuning.
WAKE_PHRASE_LIMIT_S = 8.0
WAKE_LOOP_IDLE_BACKOFF_S = 0.5


@dataclass
class DispatchOutcome:
    """What the voice loop actually did with one transcript."""

    transcript: str = ""
    intent: Dict[str, Any] = field(default_factory=dict)
    accepted: bool = False
    reason: str = ""
    job_id: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "transcript": self.transcript,
            "intent": dict(self.intent),
            "accepted": self.accepted,
            "reason": self.reason,
            "job_id": self.job_id,
        }


class VoiceShell:
    """Voice surface glued to the existing ShellRuntime."""

    def __init__(
        self,
        *,
        runtime: Optional[ShellRuntime] = None,
        web_url: str = "http://127.0.0.1:7777",
    ) -> None:
        self.runtime = runtime or get_runtime()
        self.web_url = web_url
        self.log = get_logger("VOICE-SHELL")
        self._wake_stop_event = threading.Event()
        self._wake_thread: Optional[threading.Thread] = None

    # ─────────────────────────────────────────────────────────────────────
    # Push-to-talk — single capture cycle
    # ─────────────────────────────────────────────────────────────────────
    def push_to_talk(self) -> DispatchOutcome:
        """Block, capture one utterance, dispatch. Returns the outcome.

        Speaks a small acknowledgement BEFORE capture ("Listening...") and
        a result acknowledgement AFTER. The dispatch handoff itself is
        non-blocking — we return as soon as the job has been queued.
        """
        tts_speak("Listening.", blocking=False)
        text = self._capture_once(timeout=PUSH_TO_TALK_TIMEOUT_S,
                                  phrase_limit=PUSH_TO_TALK_PHRASE_LIMIT_S)
        if not text:
            tts_speak("I didn't catch that.", blocking=False)
            return DispatchOutcome(transcript="", accepted=False, reason="empty transcript")
        return self.dispatch(text)

    # ─────────────────────────────────────────────────────────────────────
    # Wake-word loop (opt-in background mode)
    # ─────────────────────────────────────────────────────────────────────
    def start_wake_loop(self) -> bool:
        """Start the background wake-word listener. Idempotent."""
        if self._wake_thread is not None and self._wake_thread.is_alive():
            return True
        if not _voice_input_available():
            self.log.warning("Wake loop unavailable — speech_recognition / pyaudio / "
                             "OPENAI_API_KEY missing")
            return False
        self._wake_stop_event.clear()
        self._wake_thread = threading.Thread(
            target=self._wake_loop, name="apex-voice-wake", daemon=True,
        )
        self._wake_thread.start()
        self.log.info("Wake-word loop started; say 'Hey APEX' to issue a command")
        tts_speak("Voice listening on.", blocking=False)
        return True

    def stop_wake_loop(self) -> None:
        self._wake_stop_event.set()
        self._wake_thread = None
        self.log.info("Wake-word loop stopped")
        tts_speak("Voice listening off.", blocking=False)

    @property
    def wake_loop_active(self) -> bool:
        return self._wake_thread is not None and self._wake_thread.is_alive()

    def _wake_loop(self) -> None:
        """Continuously listen → transcribe → check-for-wake-word → dispatch."""
        from apex.voice.voice_input import VoiceInput
        listener = VoiceInput()
        while not self._wake_stop_event.is_set():
            try:
                text = listener.listen_for_goal(
                    timeout=60.0, phrase_time_limit=WAKE_PHRASE_LIMIT_S,
                )
            except Exception as exc:
                # Most common error path: silence timeout. Backoff briefly
                # and try again — that's cheaper than restarting a mic
                # context per cycle.
                self.log.debug("Wake-loop listen failed: %s", exc)
                time.sleep(WAKE_LOOP_IDLE_BACKOFF_S)
                continue
            if not text or not has_wake_word(text):
                # Background chatter — ignore.
                self.log.debug("Wake-loop heard '%s' (no wake word); ignoring", text[:80])
                continue
            self.log.info("Wake word detected: '%s'", text)
            self.dispatch(text)

    # ─────────────────────────────────────────────────────────────────────
    # Conversational dispatch (multi-turn, history-aware)
    # ─────────────────────────────────────────────────────────────────────
    def converse(self, transcript: str) -> "DispatchOutcome":
        """Process one utterance through the conversational agent.

        Honours pending slots ("which test case id?" → next utterance fills
        it), resolves pronouns from history, and asks follow-ups when
        information is missing. The mic stays hot afterwards if
        ``follow_up=True`` so the user can keep talking without a button.
        """
        from apex.voice.conv_agent import ConversationalAgent
        agent = ConversationalAgent()
        reply = agent.respond(transcript)
        outcome = DispatchOutcome(transcript=transcript, intent=reply.to_dict())

        if reply.action == "ask":
            # Speak the question and wait for the next utterance.
            if reply.speak:
                tts_speak(reply.speak)
            outcome.accepted = True
            outcome.reason = "awaiting follow-up"
            return outcome

        if reply.action == "end_session":
            if reply.speak:
                tts_speak(reply.speak)
            outcome.accepted = True
            outcome.reason = "session ended"
            return outcome

        # Map the conversational action to the existing dispatch path,
        # which already knows how to talk to ShellRuntime.
        synthetic_intent = {
            "action": reply.action,
            "args": reply.args,
            "ack": reply.speak,
            "source": reply.source,
            "transcript": transcript,
        }
        # Reuse dispatch() by injecting a pre-classified intent. Cleanest
        # way: replicate the dispatch_action logic here without rerunning
        # classify().
        return self._act_on_intent(synthetic_intent, transcript=transcript)

    def _act_on_intent(self, intent_dict: Dict[str, Any], *, transcript: str) -> "DispatchOutcome":
        """Execute an already-classified intent. Reused by both dispatch + converse."""
        outcome = DispatchOutcome(transcript=transcript, intent=intent_dict)
        action = intent_dict.get("action") or "unknown"
        args = intent_dict.get("args") or {}
        ack = intent_dict.get("ack") or ""

        if action in ("cancel", "end_session"):
            outcome.accepted = True
            outcome.reason = "cancelled" if action == "cancel" else "ended"
            if ack:
                tts_speak(ack)
            return outcome

        if action == "open_dashboard":
            webbrowser.open(self.web_url)
            outcome.accepted = True
            outcome.reason = "opened dashboard"
            tts_speak(ack or "Opening the dashboard.")
            return outcome

        if action == "open_latest_ide":
            from apex.shell.tray import _deliver_latest
            tts_speak(ack or "Opening the latest script in IntelliJ.")
            threading.Thread(target=lambda: _deliver_latest(self.log), daemon=True).start()
            outcome.accepted = True
            outcome.reason = "delivering"
            return outcome

        if action == "status":
            status = self.runtime.get_status()
            cur = status.get("current_job")
            if status.get("status") == "running" and cur:
                ack = f"Running {cur.get('kind','?')} {str(cur.get('value',''))[:40]}."
            else:
                ack = "Idle. Ready for a command."
            tts_speak(ack)
            outcome.accepted = True
            outcome.reason = "status report"
            outcome.intent["speak"] = ack
            self._record_apex_turn(ack)
            return outcome

        if action == "cost":
            try:
                from apex.quality.cost_tracker import get_tracker
                snap = get_tracker().snapshot()
                ack = f"Session spend is ${snap.total_usd:.4f} of ${snap.budget_usd:.0f} across {snap.total_calls} calls."
            except Exception:
                ack = "Cost tracker unavailable."
            tts_speak(ack)
            outcome.accepted = True
            outcome.reason = "cost report"
            outcome.intent["speak"] = ack
            self._record_apex_turn(ack)
            return outcome

        if action == "run_tc":
            tc_id = str(args.get("tc_id") or "").strip()
            if not tc_id:
                tts_speak("I didn't catch the test case id.")
                outcome.reason = "missing tc_id"
                return outcome
            result = self.runtime.submit_job(kind=JOB_KIND_TC, value=tc_id)
            self._announce_submission(result, ack or f"Running test case {tc_id}.")
            outcome.accepted = bool(result.get("accepted"))
            outcome.reason = result.get("reason", "")
            outcome.job_id = result.get("job_id", "")
            return outcome

        if action == "run_goal":
            goal = str(args.get("goal") or transcript or "").strip()
            if not goal:
                tts_speak("I didn't catch the goal.")
                outcome.reason = "missing goal"
                return outcome
            result = self.runtime.submit_job(kind=JOB_KIND_GOAL, value=goal)
            self._announce_submission(result, ack or "Working on it.")
            outcome.accepted = bool(result.get("accepted"))
            outcome.reason = result.get("reason", "")
            outcome.job_id = result.get("job_id", "")
            return outcome

        if action == "run_db":
            template = str(args.get("template") or "").strip()
            query = str(args.get("query") or "").strip()
            sql = str(args.get("sql") or "").strip()
            if not template or not (query or sql):
                tts_speak("I need a template and either a query name or SQL.")
                outcome.reason = "missing db args"
                return outcome
            payload = f"{template}|query:{query}" if query else f"{template}|sql:{sql}"
            result = self.runtime.submit_job(kind=JOB_KIND_DB, value=payload)
            self._announce_submission(result, ack or f"Querying {template}.")
            outcome.accepted = bool(result.get("accepted"))
            outcome.reason = result.get("reason", "")
            outcome.job_id = result.get("job_id", "")
            return outcome

        tts_speak(ack or "I'm not sure what you meant. Try 'run test case X', 'open dashboard', or 'cost'.")
        outcome.reason = "unknown intent"
        return outcome

    # ─────────────────────────────────────────────────────────────────────
    # Dispatch (legacy single-shot — kept for tray / hotkey / CLI paths)
    # ─────────────────────────────────────────────────────────────────────
    def dispatch(self, transcript: str) -> DispatchOutcome:
        """Classify + act + acknowledge. Safe to call from any thread."""
        intent = classify(transcript)
        outcome = DispatchOutcome(transcript=intent.transcript, intent=intent.to_dict())

        action = intent.action
        ack = intent.ack or ""

        if action == "cancel":
            outcome.accepted = True
            outcome.reason = "cancelled by user"
            if ack:
                tts_speak(ack)
            return outcome

        if action == "open_dashboard":
            webbrowser.open(self.web_url)
            outcome.accepted = True
            outcome.reason = "opened dashboard"
            tts_speak(ack or "Opening the dashboard.")
            return outcome

        if action == "open_latest_ide":
            # Reuse the tray helper to keep one delivery path.
            from apex.shell.tray import _deliver_latest
            tts_speak(ack or "Opening the latest script in IntelliJ.")
            threading.Thread(target=lambda: _deliver_latest(self.log), daemon=True).start()
            outcome.accepted = True
            outcome.reason = "delivering"
            return outcome

        if action == "status":
            status = self.runtime.get_status()
            cur = status.get("current_job")
            if status.get("status") == "running" and cur:
                ack = f"Running {cur.get('kind','?')} {cur.get('value','')[:40]}."
            else:
                ack = "Idle. Ready for a command."
            tts_speak(ack)
            outcome.accepted = True
            outcome.reason = "status report"
            return outcome

        if action == "cost":
            try:
                from apex.quality.cost_tracker import get_tracker
                snap = get_tracker().snapshot()
                ack = f"Session spend is ${snap.total_usd:.4f} of ${snap.budget_usd:.0f} across {snap.total_calls} calls."
            except Exception:
                ack = "Cost tracker unavailable."
            tts_speak(ack)
            outcome.accepted = True
            outcome.reason = "cost report"
            return outcome

        if action == "run_tc":
            tc_id = str(intent.args.get("tc_id") or "").strip()
            if not tc_id:
                tts_speak("I didn't catch the test case id.")
                outcome.reason = "missing tc_id"
                return outcome
            result = self.runtime.submit_job(kind=JOB_KIND_TC, value=tc_id)
            self._announce_submission(result, ack or f"Running test case {tc_id}.")
            outcome.accepted = bool(result.get("accepted"))
            outcome.reason = result.get("reason", "")
            outcome.job_id = result.get("job_id", "")
            return outcome

        if action == "run_goal":
            goal = str(intent.args.get("goal") or intent.transcript or "").strip()
            if not goal:
                tts_speak("I didn't catch the goal.")
                outcome.reason = "missing goal"
                return outcome
            result = self.runtime.submit_job(kind=JOB_KIND_GOAL, value=goal)
            self._announce_submission(result, ack or "Working on it.")
            outcome.accepted = bool(result.get("accepted"))
            outcome.reason = result.get("reason", "")
            outcome.job_id = result.get("job_id", "")
            return outcome

        if action == "run_db":
            template = str(intent.args.get("template") or "").strip()
            query = str(intent.args.get("query") or "").strip()
            sql = str(intent.args.get("sql") or "").strip()
            if not template or not (query or sql):
                tts_speak("I need a template and either a query name or SQL.")
                outcome.reason = "missing db args"
                return outcome
            payload = f"{template}|query:{query}" if query else f"{template}|sql:{sql}"
            result = self.runtime.submit_job(kind=JOB_KIND_DB, value=payload)
            self._announce_submission(result, ack or f"Querying {template}.")
            outcome.accepted = bool(result.get("accepted"))
            outcome.reason = result.get("reason", "")
            outcome.job_id = result.get("job_id", "")
            return outcome

        # action == "unknown" or anything else
        tts_speak(ack or "I'm not sure what you meant. Try 'run test case', 'open dashboard', or 'what's the cost'.")
        outcome.reason = "unknown intent"
        return outcome

    # ─────────────────────────────────────────────────────────────────────
    # Helpers
    # ─────────────────────────────────────────────────────────────────────
    def _capture_once(self, *, timeout: float, phrase_limit: float) -> str:
        try:
            from apex.voice.voice_input import VoiceInput
            listener = VoiceInput()
        except Exception as exc:
            self.log.warning("VoiceInput unavailable: %s", exc)
            return ""
        if not listener.available:
            self.log.warning(
                "VoiceInput unavailable — needs OPENAI_API_KEY + speech_recognition + pyaudio"
            )
            return ""
        try:
            return listener.listen_for_goal(timeout=timeout, phrase_time_limit=phrase_limit)
        except Exception as exc:
            self.log.warning("Voice capture failed: %s", exc)
            return ""

    def _announce_submission(self, submit_result: Dict[str, Any], ack_if_ok: str) -> None:
        if submit_result.get("accepted"):
            tts_speak(ack_if_ok)
            self._record_apex_turn(ack_if_ok)
        else:
            reason = submit_result.get("reason") or "not accepted"
            ack = f"Sorry, can't do that. {reason}"
            tts_speak(ack)
            self._record_apex_turn(ack)

    @staticmethod
    def _record_apex_turn(text: str) -> None:
        """Push the spoken ack into the conversation history so the UI can render it."""
        if not text:
            return
        try:
            from apex.voice.conversation import get_conversation
            get_conversation().add_apex(text)
        except Exception:
            pass


# ────────────────────────────────────────────────────────────────────────
# Module-level singleton for shared access from tray + CLI + web shell
# ────────────────────────────────────────────────────────────────────────
_INSTANCE: Optional[VoiceShell] = None
_INSTANCE_LOCK = threading.Lock()


def get_voice_shell() -> VoiceShell:
    global _INSTANCE
    if _INSTANCE is not None:
        return _INSTANCE
    with _INSTANCE_LOCK:
        if _INSTANCE is None:
            _INSTANCE = VoiceShell()
    return _INSTANCE


def _voice_input_available() -> bool:
    """Cheap check for the wake-loop's prerequisites."""
    try:
        from apex.voice.voice_input import VoiceInput
        return VoiceInput().available
    except Exception:
        return False
