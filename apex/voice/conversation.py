"""ConversationManager — turn-by-turn voice memory + pending-slot state.

Before this, every voice utterance was processed in isolation: classify,
dispatch, forget. That made "run TC 1003" work but "now do that one
too" fail, and "do this case from TFS" stall because there was no
mechanism to ask the user "which case?".

This module supplies the missing layer:

  * **History** — last N user/APEX turns, formatted for Sonnet so the
    classifier can resolve pronouns ("that one", "the same") and remember
    what's already been discussed in the session.
  * **Pending slot** — when APEX needs more information before it can
    act ("which test case id?"), it sets a slot like ``{"awaiting":
    "tc_id", "for_action": "run_tc"}``. The next user utterance is then
    interpreted as the filler for that slot instead of a fresh command.
  * **Session lifecycle** — a conversation auto-ends after silence
    (default 90s) so old context doesn't leak into a new question. The
    user can also explicitly end with "thanks APEX" / "that's all" /
    "stop".

Concurrency: methods are guarded by a single lock; the dashboard's
converse endpoint, the wake-loop, and any other surface can all call
into the same instance safely.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Deque, Dict, List, Optional
from collections import deque

from apex.utils.logger import get_logger


# How many user/apex turns to keep in active memory. Sonnet sees the last
# N of these when classifying. 12 is enough for a normal QA chat without
# blowing past Anthropic's context budget on small Haiku-ish calls.
HISTORY_TURN_LIMIT = 12

# Silence timeout — if no user activity within this window, the next
# utterance starts a fresh conversation (history cleared, pending dropped).
SESSION_IDLE_S = 90.0


@dataclass
class Turn:
    role: str          # "user" | "apex"
    text: str
    ts: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {"role": self.role, "text": self.text, "ts": self.ts}


@dataclass
class PendingSlot:
    """APEX is waiting for the user to supply a specific piece of info."""

    awaiting: str               # the slot name; e.g. "tc_id", "goal", "confirmation"
    for_action: str             # the intent we'll execute once filled
    prior_args: Dict[str, Any] = field(default_factory=dict)
    asked_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "awaiting": self.awaiting,
            "for_action": self.for_action,
            "prior_args": dict(self.prior_args),
            "asked_at": self.asked_at,
        }


class ConversationManager:
    """Per-process singleton (one user = one box). Thread-safe."""

    def __init__(self) -> None:
        self.log = get_logger("VOICE-CONV")
        self._lock = threading.RLock()
        self._history: Deque[Turn] = deque(maxlen=HISTORY_TURN_LIMIT)
        self._pending: Optional[PendingSlot] = None
        self._last_user_ts: float = 0.0
        self._session_id: str = ""

    # ─────────────────────────────────────────────────────────────────────
    # Mutation
    # ─────────────────────────────────────────────────────────────────────
    def begin_or_continue(self) -> str:
        """Ensure a session is active. Returns the session id."""
        with self._lock:
            now = time.time()
            if not self._session_id or (now - self._last_user_ts) > SESSION_IDLE_S:
                # New session.
                self._session_id = f"conv-{int(now)}"
                self._history.clear()
                self._pending = None
                self.log.info("Conversation session started: %s", self._session_id)
            return self._session_id

    def add_user(self, text: str) -> None:
        with self._lock:
            self._history.append(Turn(role="user", text=text))
            self._last_user_ts = time.time()

    def add_apex(self, text: str) -> None:
        with self._lock:
            if text:
                self._history.append(Turn(role="apex", text=text))

    def set_pending(self, slot: PendingSlot) -> None:
        with self._lock:
            self._pending = slot
            self.log.info("Pending slot set: awaiting=%s for_action=%s",
                          slot.awaiting, slot.for_action)

    def clear_pending(self) -> None:
        with self._lock:
            if self._pending:
                self.log.debug("Pending slot cleared")
            self._pending = None

    def end_session(self) -> None:
        """Drop history + pending immediately (user said 'thanks APEX' etc.)."""
        with self._lock:
            self._history.clear()
            self._pending = None
            self._session_id = ""

    # ─────────────────────────────────────────────────────────────────────
    # Inspection
    # ─────────────────────────────────────────────────────────────────────
    @property
    def pending(self) -> Optional[PendingSlot]:
        with self._lock:
            return self._pending

    def history_for_prompt(self) -> List[Dict[str, str]]:
        """Render history as a list of `{role, text}` for Sonnet's prompt."""
        with self._lock:
            return [{"role": t.role, "text": t.text} for t in self._history]

    def snapshot(self) -> Dict[str, Any]:
        """Snapshot for the dashboard's Conversation panel."""
        with self._lock:
            return {
                "session_id": self._session_id,
                "active": bool(self._session_id),
                "pending": self._pending.to_dict() if self._pending else None,
                "history": [t.to_dict() for t in self._history],
                "last_user_ts": self._last_user_ts,
                "idle_seconds": (time.time() - self._last_user_ts) if self._last_user_ts else 0,
            }


# Module-level singleton.
_INSTANCE: Optional[ConversationManager] = None
_INSTANCE_LOCK = threading.Lock()


def get_conversation() -> ConversationManager:
    global _INSTANCE
    if _INSTANCE is not None:
        return _INSTANCE
    with _INSTANCE_LOCK:
        if _INSTANCE is None:
            _INSTANCE = ConversationManager()
    return _INSTANCE
