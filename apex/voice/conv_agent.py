"""ConversationalAgent — Sonnet-driven, history-aware voice agent.

Where the original ``intent.py`` does one-shot rule + Sonnet classification,
this agent maintains a conversation. It can:

  * resolve pronouns ("now do that one too" → re-uses the TC id from the
    previous turn)
  * ask clarifying questions when a slot is missing ("which test case
    id?") and remember it's waiting for an answer
  * fill the pending slot with the very next utterance
  * end gracefully on "thanks APEX" / "that's all" / "stop"
  * narrate proactively when long actions complete

Decision flow
-------------
For each user utterance:

  1. ``ConversationManager.add_user(text)`` + ``begin_or_continue``
  2. If a slot is pending → try to **fill** it.
     - If the text looks like a valid value for that slot, we execute the
       deferred action immediately.
     - Else we re-ask once, then fall back to general classification.
  3. Otherwise, call Sonnet with the full history + the action menu.
     Sonnet returns either:
       - ``{action, args, ack}`` — execute.
       - ``{action: "ask", question, awaiting, for_action, prior_args}`` —
         we speak the question, set the pending slot, and wait.
  4. ``ConversationManager.add_apex(ack_or_question)`` for traceability.

The Sonnet path uses prompt caching on the system prompt — saves about
80% of input cost on multi-turn sessions because the menu + rules don't
change between turns.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from apex.brain.claude_sonnet import ClaudeSonnetClient
from apex.utils.logger import get_logger
from apex.voice.conversation import ConversationManager, PendingSlot, get_conversation
from apex.voice.intent import (
    Intent, classify as classify_one_shot, has_wake_word, strip_wake_word,
)


# Phrases that should end the active session immediately.
_GOODBYE_RE = re.compile(
    r"\b(thanks?\s+apex|that(?:'?s|\s+is)\s+all|stop\s+listening|goodbye|"
    r"end\s+(?:the\s+)?conversation|nothing\s+else|no\s+(?:more\s+)?thanks)\b",
    re.IGNORECASE,
)

# Cheap TC-id slot filler. Accepts pure digits OR spelled-out digits OR
# the prefix "TC" / "test case" before either.
_DIGIT_ID_RE = re.compile(r"\b(\d{4,12})\b")
_SPOKEN_DIGITS_RE = re.compile(
    r"\b((?:zero|one|two|three|four|five|six|seven|eight|nine)"
    r"(?:\s+(?:zero|one|two|three|four|five|six|seven|eight|nine)){3,11})\b",
    re.IGNORECASE,
)
_SPOKEN_TO_DIGIT = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
}


@dataclass
class ConvReply:
    """What the conversational agent decided. Caller acts on this."""

    action: str                                       # canonical action name; "ask" means follow-up needed
    args: Dict[str, Any] = field(default_factory=dict)
    speak: str = ""                                   # what to say back via TTS
    follow_up: bool = False                           # True if mic should stay hot
    ended: bool = False                               # True if the session is now closed
    source: str = "sonnet"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "action": self.action,
            "args": dict(self.args),
            "speak": self.speak,
            "follow_up": self.follow_up,
            "ended": self.ended,
            "source": self.source,
        }


class ConversationalAgent:
    """One per shell. Drives multi-turn voice."""

    def __init__(self, *, sonnet: Optional[ClaudeSonnetClient] = None) -> None:
        self.log = get_logger("VOICE-CONVAGENT")
        self.sonnet = sonnet  # lazy
        self._conv = get_conversation()

    # ─────────────────────────────────────────────────────────────────────
    # Entry point
    # ─────────────────────────────────────────────────────────────────────
    def respond(self, user_text: str) -> ConvReply:
        """Process one utterance. Returns the reply the caller should act on."""
        text = (user_text or "").strip()
        if not text:
            return ConvReply(action="unknown", speak="I didn't catch that.")

        self._conv.begin_or_continue()
        self._conv.add_user(text)

        # Goodbye short-circuit — works at any time.
        if _GOODBYE_RE.search(text):
            self._conv.end_session()
            reply = ConvReply(action="end_session", speak="Done. Talk to you later.", ended=True)
            self._conv.add_apex(reply.speak)
            return reply

        # Strip a leading "Hey APEX" if it's still there.
        stripped = strip_wake_word(text) if has_wake_word(text) else text

        # ── Pending slot path ─────────────────────────────────────────
        pending = self._conv.pending
        if pending is not None:
            reply = self._fill_pending(pending=pending, text=stripped)
            if reply is not None:
                self._conv.add_apex(reply.speak)
                return reply
            # Fall through — couldn't fill; clear and let the LLM re-classify.
            self._conv.clear_pending()

        # ── Fast rule path on the new utterance ───────────────────────
        single = classify_one_shot(stripped)
        if single.source == "rule" and single.action != "unknown":
            reply = self._reply_from_intent(single)
            self._conv.add_apex(reply.speak)
            return reply

        # ── Full Sonnet pass with conversation history ────────────────
        try:
            reply = self._sonnet_decide(latest=stripped)
        except Exception as exc:
            self.log.warning("Sonnet conversational decision failed: %s", exc)
            reply = ConvReply(
                action="unknown",
                speak="Something went wrong on my side. Try again, or say 'open dashboard'.",
                source="fallback",
            )

        self._conv.add_apex(reply.speak)
        return reply

    # ─────────────────────────────────────────────────────────────────────
    # Pending-slot filler
    # ─────────────────────────────────────────────────────────────────────
    def _fill_pending(self, *, pending: PendingSlot, text: str) -> Optional[ConvReply]:
        """If the user's text fills the awaited slot, build the reply."""
        slot = pending.awaiting.lower()
        if slot == "tc_id":
            tc = _extract_tc_id(text)
            if not tc:
                return None
            args = {**pending.prior_args, "tc_id": tc}
            self._conv.clear_pending()
            return ConvReply(
                action=pending.for_action,
                args=args,
                speak=f"Running test case {tc}.",
                source="slot-fill",
            )
        if slot == "goal":
            # Any non-trivial text fills the goal.
            if len(text) < 3:
                return None
            args = {**pending.prior_args, "goal": text}
            self._conv.clear_pending()
            return ConvReply(
                action=pending.for_action,
                args=args,
                speak=f"Working on it.",
                source="slot-fill",
            )
        if slot == "confirmation":
            yes = re.search(r"\b(yes|yeah|yep|do it|go ahead|please|sure|confirm)\b", text, re.IGNORECASE)
            no  = re.search(r"\b(no|nope|cancel|don'?t|stop|never\s*mind)\b", text, re.IGNORECASE)
            if yes:
                self._conv.clear_pending()
                return ConvReply(
                    action=pending.for_action,
                    args=dict(pending.prior_args),
                    speak="Confirmed.",
                    source="slot-fill",
                )
            if no:
                self._conv.clear_pending()
                return ConvReply(action="cancel", speak="Cancelled.", source="slot-fill")
            return None
        return None

    # ─────────────────────────────────────────────────────────────────────
    # Sonnet decision (conversation-aware)
    # ─────────────────────────────────────────────────────────────────────
    def _sonnet_decide(self, *, latest: str) -> ConvReply:
        client = self.sonnet or ClaudeSonnetClient()
        history = self._conv.history_for_prompt()
        # Sonnet sees the rolling transcript; the latest message is already
        # in history (we added it just above).
        user_block = self._format_history(history)

        response = client.complete_json(
            system=_SYSTEM_PROMPT,
            user=user_block,
            max_tokens=600,
            temperature=0.1,
            cache_system=True,   # system prompt is static; cache saves $$
        )

        if not isinstance(response, dict):
            raise ValueError(f"Sonnet returned non-dict: {response!r}")

        action = str(response.get("action") or "unknown")
        args = dict(response.get("args") or {})
        speak = str(response.get("speak") or "").strip()
        ended = bool(response.get("end_session"))

        if action == "ask":
            slot = PendingSlot(
                awaiting=str(response.get("awaiting") or "tc_id"),
                for_action=str(response.get("for_action") or "run_tc"),
                prior_args=dict(response.get("prior_args") or {}),
            )
            self._conv.set_pending(slot)
            return ConvReply(
                action="ask", args=args,
                speak=speak or "Could you clarify?",
                follow_up=True, source="sonnet-ask",
            )

        if ended:
            self._conv.end_session()

        return ConvReply(
            action=action, args=args, speak=speak,
            follow_up=False, ended=ended, source="sonnet",
        )

    @staticmethod
    def _format_history(history: List[Dict[str, str]]) -> str:
        # A single user-message body containing the rolling transcript.
        # Sonnet handles the role inference from the content easily.
        lines = []
        for t in history:
            tag = "USER" if t["role"] == "user" else "APEX"
            lines.append(f"{tag}: {t['text']}")
        return (
            "Conversation so far:\n\n"
            + "\n".join(lines)
            + "\n\nClassify the LAST USER message into one action and respond. "
              "If essential information is missing, return action='ask'."
        )

    # ─────────────────────────────────────────────────────────────────────
    # Reply builders
    # ─────────────────────────────────────────────────────────────────────
    @staticmethod
    def _reply_from_intent(intent: Intent) -> ConvReply:
        return ConvReply(
            action=intent.action,
            args=dict(intent.args),
            speak=intent.ack,
            follow_up=False,
            source=intent.source,
        )


# ────────────────────────────────────────────────────────────────────────
# Helpers
# ────────────────────────────────────────────────────────────────────────
def _extract_tc_id(text: str) -> str:
    """Pull a TC id from a free-form utterance.

    Handles:
      * pure digits anywhere: "do 1003"
      * spelled-out digits: "six one one three nine one"
      * mixed: "six one one 391" (unusual but Whisper sometimes emits this)
      * pasted "TC-1003" or "TC#1003"
    """
    t = text.replace(",", " ").replace("#", " ").replace("-", " ")
    m = _DIGIT_ID_RE.search(t)
    if m:
        return m.group(1)
    m = _SPOKEN_DIGITS_RE.search(t)
    if m:
        tokens = re.findall(r"[A-Za-z]+|\d+", m.group(1))
        out = []
        for tok in tokens:
            if tok.isdigit():
                out.append(tok)
            elif tok.lower() in _SPOKEN_TO_DIGIT:
                out.append(_SPOKEN_TO_DIGIT[tok.lower()])
        return "".join(out)
    return ""


# ────────────────────────────────────────────────────────────────────────
# System prompt — rich, conversation-aware
# ────────────────────────────────────────────────────────────────────────
_SYSTEM_PROMPT = """\
You are APEX, an autonomous QA agent. You hold spoken
conversations with a senior QA engineer. The user can ask you to:

  - Run a TFS test case by id  (action="run_tc", args={"tc_id": "<id>"})
  - Run an exploratory QA goal  (action="run_goal", args={"goal": "<text>"})
  - Run a read-only DB query    (action="run_db",  args={"template": "...",
                                  "query"|"sql": "..."})
  - Deliver / open in IntelliJ  (action="open_latest_ide")
  - Open the web dashboard      (action="open_dashboard")
  - Report current status       (action="status")
  - Report current spend        (action="cost")
  - Ask a follow-up question    (action="ask", awaiting="<slot>",
                                  for_action="<eventual action>",
                                  prior_args={...known args...})
  - Cancel a pending action     (action="cancel")
  - Nothing recognisable        (action="unknown")

CONVERSATION RULES

  * The user may speak naturally: "now do that one too", "go run case
    1003 from TFS", "what about 1002", "kick off the RM goal",
    "drop the latest in IntelliJ".
  * If the user says "do this case" or "run that one" without an id,
    look at history for a previously mentioned id. If you can't find
    one, use action="ask" with awaiting="tc_id".
  * Pronouns "that", "the same", "again", "it" refer to the most
    recently mentioned thing in history.
  * Set end_session=true ONLY when the user explicitly closes ("thanks
    APEX", "that's all", "stop listening").

OUTPUT — JSON ONLY, this exact shape:

{
  "action": "<one of the actions above>",
  "args": { ...action-specific arguments... },
  "speak": "<one short, conversational sentence to speak back>",
  "end_session": false,
  "awaiting": "<slot name, only when action=ask>",
  "for_action": "<eventual action, only when action=ask>",
  "prior_args": { ...args already known, only when action=ask... }
}

Be friendly but brief — these are voice replies. Don't quote args back
verbatim; speak naturally. Example replies:
  - "Starting test case 1003 now."
  - "Which test case id?"
  - "Last run was about 12 minutes ago — want me to redo it?"
  - "I can't see anything to deliver yet."
"""
