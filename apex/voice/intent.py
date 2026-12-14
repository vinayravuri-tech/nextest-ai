"""Intent classifier — map a spoken transcript to a structured shell job.

Why a separate module
---------------------
The shell already has a clean job-submission API (``ShellRuntime.submit_job``).
Voice transcripts are noisy and varied — "run six one one three nine one",
"could you run test case six-one-one-three-nine-one", "kick off TC 1003"
all mean the same thing. The classifier collapses that variation into one
canonical ``Intent``.

Implementation
--------------
Two-stage:

  1. **Fast rule-based path** (no model call) handles the easy patterns —
     "open dashboard", "what's the cost", "cancel", and well-formed
     "run test case <digits>". ~0ms latency, $0.
  2. **Sonnet fallback** when rules don't match. One JSON-shaped Sonnet
     call returns ``{action, args, confidence, ack}``. ~1-2s, ~$0.001 per
     call. We only fire it when the rules genuinely don't know.

Available intents (must stay in sync with VoiceShell.dispatch)
--------------------------------------------------------------
  * ``run_tc``           args.tc_id           → ShellRuntime.submit_job(kind=tc)
  * ``run_goal``         args.goal            → ShellRuntime.submit_job(kind=goal)
  * ``run_db``           args.template, args.query | args.sql → kind=db
  * ``deliver``                                → POST /api/deliver
  * ``open_dashboard``                          → webbrowser.open(...)
  * ``open_latest_ide``                         → tray._deliver_latest
  * ``status``                                  → speak current status
  * ``cost``                                    → speak current spend
  * ``cancel``                                  → no-op (acknowledge only)
  * ``unknown``          args.raw_text         → speak "I didn't catch that"
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from apex.brain.claude_sonnet import ClaudeSonnetClient
from apex.utils.logger import get_logger


# Wake words / addressees we strip before classifying.
_WAKE_PATTERNS = re.compile(
    r"^\s*(?:hey\s+apex|ok\s+apex|okay\s+apex|hi\s+apex|hello\s+apex|apex)\s*[,\.:;]?\s*",
    re.IGNORECASE,
)

# Spoken digits → digit chars, for "six one one three nine one" → "1003"
_SPOKEN_DIGITS = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
}


@dataclass
class Intent:
    """Structured outcome of intent classification."""

    action: str                                       # see module docstring
    args: Dict[str, Any] = field(default_factory=dict)
    confidence: int = 0                               # 0-100
    ack: str = ""                                     # short spoken acknowledgement
    transcript: str = ""                              # the cleaned text we classified
    source: str = "unknown"                           # 'rule' | 'sonnet' | 'fallback'

    def to_dict(self) -> Dict[str, Any]:
        return {
            "action": self.action,
            "args": dict(self.args),
            "confidence": self.confidence,
            "ack": self.ack,
            "transcript": self.transcript,
            "source": self.source,
        }


def strip_wake_word(text: str) -> str:
    """Remove leading 'Hey APEX' / 'APEX' from a transcript."""
    return _WAKE_PATTERNS.sub("", text or "", count=1).strip()


def has_wake_word(text: str) -> bool:
    return bool(_WAKE_PATTERNS.match(text or ""))


def classify(
    text: str,
    *,
    sonnet: Optional[ClaudeSonnetClient] = None,
) -> Intent:
    """Return an ``Intent`` for the given transcript.

    The caller is responsible for stripping the wake word first; we
    accept either form (with or without "hey apex") since the rule
    path can recover either way. Each classification publishes one
    ``AgentDecision`` so the dashboard's Decision Trace shows where
    each intent came from (rule / sonnet / fallback).
    """
    log = get_logger("VOICE-INTENT")
    raw = (text or "").strip()
    if not raw:
        return Intent(action="unknown", args={"raw_text": ""},
                      ack="I didn't hear anything.", source="fallback")

    cleaned = strip_wake_word(raw)
    if not cleaned:
        return Intent(action="unknown", args={"raw_text": raw},
                      ack="Yes? What should I do?", source="rule")

    # ── Fast rule path ─────────────────────────────────────────────────
    rule = _rule_classify(cleaned)
    if rule is not None:
        log.info("Intent (rule): action=%s args=%s", rule.action, rule.args)
        _publish_intent_decision(rule, transcript=cleaned)
        return rule

    # ── Sonnet fallback ─────────────────────────────────────────────────
    try:
        client = sonnet or ClaudeSonnetClient()
        sonnet_intent = _sonnet_classify(cleaned, client=client)
        sonnet_intent.transcript = cleaned
        sonnet_intent.source = "sonnet"
        log.info("Intent (sonnet): action=%s confidence=%d",
                 sonnet_intent.action, sonnet_intent.confidence)
        _publish_intent_decision(sonnet_intent, transcript=cleaned)
        return sonnet_intent
    except Exception as exc:
        log.warning("Sonnet intent classification failed: %s", exc)
        fallback = Intent(
            action="unknown",
            args={"raw_text": cleaned},
            ack="I'm not sure what you meant by that. Try 'run test case' or 'open dashboard'.",
            transcript=cleaned,
            source="fallback",
        )
        _publish_intent_decision(fallback, transcript=cleaned)
        return fallback


def _publish_intent_decision(intent: Intent, *, transcript: str) -> None:
    """Best-effort publish — never raises into the caller."""
    try:
        from apex.observability import publish
        publish(
            agent="voice",
            action=f"intent → {intent.action}",
            why=f"{intent.source} path on '{transcript[:60]}'",
            confidence=intent.confidence,
            severity="success" if intent.action != "unknown" else "warn",
            evidence={
                "args": dict(intent.args),
                "ack": intent.ack[:120],
                "source": intent.source,
            },
        )
    except Exception:
        pass


# ────────────────────────────────────────────────────────────────────────
# Rule path
# ────────────────────────────────────────────────────────────────────────
_RULE_OPEN_DASHBOARD = re.compile(
    r"\b(open|show|launch|bring\s+up)\s+(the\s+)?(dashboard|ui|console)\b",
    re.IGNORECASE,
)
_RULE_OPEN_IDE = re.compile(
    r"\b(open|launch|show)\s+(the\s+)?(latest|new|generated)\s+(script|java|file|test)?\s*"
    r"(in\s+)?(intellij|ide|idea)?\b",
    re.IGNORECASE,
)
_RULE_DELIVER = re.compile(
    r"\b(deliver|drop|place|push)\s+(the\s+)?(latest|new|generated)?\s*(script|java|file|test|code)\b",
    re.IGNORECASE,
)
_RULE_STATUS = re.compile(r"\b(status|what(?:'?s|\s+is)\s+(?:the\s+)?status|are\s+you\s+busy)\b",
                          re.IGNORECASE)
_RULE_COST = re.compile(
    r"\b(cost|spend|budget|how\s+much\s+have\s+(?:you|we)\s+spent|what(?:'?s|\s+is)\s+(?:the\s+)?(?:cost|spend|budget))\b",
    re.IGNORECASE,
)
_RULE_CANCEL = re.compile(r"\b(cancel|never\s*mind|stop|forget\s+it|abort)\b", re.IGNORECASE)
# Match "run/do/execute/kick off/start/fetch/go (run) test case 1003", with
# optional 'the', 'this', 'that', 'TFS', 'a', 'an', 'number', '#', '-'.
# Also matches the bare prefix "TC" or "test case" with an id, no verb
# ("TC 1003"). The trailing id capture is non-greedy and lenient so it
# survives Whisper transcripts like "test case six one one three nine one".
_RULE_TC = re.compile(
    r"\b(?:(?:run|do|execute|kick\s+off|start|fetch|go(?:\s+run)?|launch|fire)\s+"
    r"(?:the\s+|this\s+|that\s+|a\s+|an\s+|tfs\s+|from\s+tfs\s+)*)?"
    r"(?:test\s*case|tc|case)\s*(?:id\s+|number\s+|#\s*)?"
    r"(?P<id>[\w\-\s]+?)\s*$",
    re.IGNORECASE,
)


def _rule_classify(text: str) -> Optional[Intent]:
    text_norm = re.sub(r"\s+", " ", text).strip()
    text_norm = re.sub(r"\.$", "", text_norm)   # trailing period

    if _RULE_CANCEL.search(text_norm):
        return Intent(action="cancel", ack="Cancelled.", transcript=text_norm,
                      source="rule", confidence=95)
    if _RULE_STATUS.search(text_norm):
        return Intent(action="status", ack="", transcript=text_norm,
                      source="rule", confidence=95)
    if _RULE_COST.search(text_norm):
        return Intent(action="cost", ack="", transcript=text_norm,
                      source="rule", confidence=95)
    if _RULE_OPEN_DASHBOARD.search(text_norm):
        return Intent(action="open_dashboard", ack="Opening the dashboard.",
                      transcript=text_norm, source="rule", confidence=95)
    if _RULE_OPEN_IDE.search(text_norm) or _RULE_DELIVER.search(text_norm):
        return Intent(
            action="open_latest_ide",
            ack="Delivering the latest script and opening IntelliJ.",
            transcript=text_norm, source="rule", confidence=90,
        )

    # Numeric TC id — accept both digits and spelled-out digits.
    tc_match = _RULE_TC.search(text_norm)
    if tc_match:
        raw_id = tc_match.group("id") or ""
        normalised = _normalise_id(raw_id)
        if normalised and normalised.isdigit():
            return Intent(
                action="run_tc",
                args={"tc_id": normalised},
                ack=f"Running test case {normalised}.",
                transcript=text_norm, source="rule", confidence=95,
            )

    return None


def _normalise_id(raw: str) -> str:
    """Convert 'six one one three nine one' → '1003'; pass through digit strings."""
    tokens = re.findall(r"[A-Za-z0-9]+", raw.lower())
    if not tokens:
        return ""
    # If already a pure digit string, return as-is.
    joined = "".join(tokens)
    if joined.isdigit():
        return joined
    # Spelled-out digits
    out = []
    for tok in tokens:
        if tok.isdigit():
            out.append(tok)
        elif tok in _SPOKEN_DIGITS:
            out.append(_SPOKEN_DIGITS[tok])
        else:
            # Anything else → bail; the Sonnet path will handle complex ids.
            return ""
    return "".join(out)


# ────────────────────────────────────────────────────────────────────────
# Sonnet path
# ────────────────────────────────────────────────────────────────────────
_SONNET_SYSTEM = """\
You are APEX's voice intent classifier. Convert a user's spoken instruction
into a JSON object describing the action to take. APEX exposes these
actions:

  - "run_tc"          — execute a TFS test case. args: {"tc_id": "<id>"}
  - "run_goal"        — execute a plain-English QA goal. args: {"goal": "<text>"}
  - "run_db"          — read-only DB query. args: {"template": "<bean>",
                         "query": "<name>" OR "sql": "<single SELECT>"}
  - "deliver" / "open_latest_ide" — place latest generated Java and open IDE
  - "open_dashboard"  — open the web UI in browser
  - "status"          — report whether APEX is idle / running
  - "cost"            — report current Anthropic spend
  - "cancel"          — no-op, acknowledge only
  - "unknown"         — couldn't map to a known action

Return ONLY valid JSON:
{
  "action": "<one of the actions above>",
  "args": { ... action-specific args ... },
  "confidence": <0-100>,
  "ack": "<short spoken acknowledgement, 1 sentence, present-tense>"
}

Rules:
  - If the user mentions a test case ID (digits or spelled-out), action="run_tc".
  - If the user describes a QA scenario in prose, action="run_goal" and put
    the whole phrase in args.goal verbatim.
  - If unsure, return action="unknown" with confidence < 50.
  - Never invent test case IDs or DB query names.
"""


def _sonnet_classify(cleaned: str, *, client: ClaudeSonnetClient) -> Intent:
    user = f'User said: "{cleaned}"\n\nClassify.'
    response = client.reason_json(system=_SONNET_SYSTEM, user=user, max_tokens=400)
    if not isinstance(response, dict):
        raise ValueError("Sonnet returned non-dict intent")
    return Intent(
        action=str(response.get("action") or "unknown"),
        args=dict(response.get("args") or {}),
        confidence=int(response.get("confidence") or 0),
        ack=str(response.get("ack") or ""),
        transcript=cleaned,
        source="sonnet",
    )
