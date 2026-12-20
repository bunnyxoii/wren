"""Listen quietly and remember (plain asks, Dec 20 2026).

The owner says, in plain words, to just listen and remember —
"just listen", "be quiet and remember", "don't reply, just
remember", "hear me out", "don't interrupt" — and from then on
each thing they say is KEPT (a voice-note row in the forever
store, tools/voice_notes.py) with NO reply: no brain turn, no
door, no interruption. "Talk again" (or "you can talk now")
ends it, plainly.

Why a mode, not a snooze: the proactive quiet
(tools/proactive_state.py) only stops UNPROMPTED talk — Wren
still answers when spoken to. This is the opposite ask: the
owner is dictating, and an answer to every line is the
interruption they asked not to get. The two states are
separate files and neither flips the other.

State: ``self/listen_remember.json`` under the tree base —
{"on": bool, "since": epoch}. It persists across turns and
surfaces (typed chat, CLI, always-listening voice all read the
same file), because the owner may start it by voice and end it
by typing, or the other way round. Owner only: a guest turn
never starts it, never dictates into it, and never ends it.

The start turn itself gets ONE plain acknowledgement (the
owner needs to know it took); dictated follow-ups get silence
(the empty reply — callers must treat "" as handled, never as
"no door claimed it, ask the brain"). Words dictated in the
same breath as the ask ("don't reply, just remember: my
appointment is Tuesday") are stored too.

Stdlib only. Never raises.
"""

import json
import re
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
STATE_NAME = "listen_remember.json"

ACK = ("Okay — I'm listening quietly and remembering. "
       "Say \"talk again\" when you want me to reply.")
CLEAR_ACK = "Okay — I'm talking again."

# Start asks. Each may carry dictated words after a colon,
# comma, or "that" — captured separately in _start_body().
# Anchored to the clause start (after politeness): "I just
# listen to music all day" is chat about the owner, not an ask.
_START_RES = (
    re.compile(r"^(?:just\s+)?listen(?:\s+quietly)?"
               r"(?:\s+to\s+me)?"
               r"(?:\s+and\s+(?:just\s+)?remember"
               r"(?:\s+what\s+i\s+say)?"
               r"|\s+and\s+(?:don'?t|do\s+not)\s+"
               r"(?:reply|answer|talk|interrupt)(?:\s+me)?)?\b",
               re.I),
    re.compile(r"^(?:be\s+quiet|stay\s+quiet|quiet)"
               r"(?:\s+and\s+(?:just\s+)?"
               r"(?:listen|remember)(?:\s+what\s+i\s+say)?)+\b",
               re.I),
    re.compile(r"^(?:don'?t|do\s+not|never)\s+"
               r"(?:reply|answer|talk|interrupt)(?:\s+me)?"
               r"(?:\s*[,;]?\s*(?:just\s+)?"
               r"(?:listen|remember)(?:\s+what\s+i\s+say)?)?\b",
               re.I),
    re.compile(r"^hear\s+me\s+out\b", re.I),
    re.compile(r"^(?:just\s+)?remember\s+what\s+i\s+say\b", re.I),
)
# A bare "just listen" / "hear me out" with nothing about
# remembering still starts the mode: listening without
# replying, in this build, always keeps what was said — that
# is the whole point of asking. ("Listen to this song" does
# not match: the patterns end at "listen"/"listen to me".)
_START_TAIL_OK = re.compile(
    r"^\s*(?:please|for\s+(?:a\s+)?(?:bit|while|minute)|now)?"
    r"\s*[.!]*\s*$", re.I)

_CLEAR_RES = (
    re.compile(r"^(?:okay\s+|ok\s+)?(?:you\s+can\s+)?"
               r"(?:talk|reply|answer|speak)\s+"
               r"(?:again|now)\b", re.I),
    re.compile(r"^(?:okay\s+|ok\s+)?you\s+can\s+"
               r"(?:talk|reply|answer|speak)\b", re.I),
    re.compile(r"^(?:start|begin)\s+(?:talking|replying)\s+again\b",
               re.I),
    re.compile(r"^i'?m\s+done[,.]?\s+(?:you\s+can\s+)?"
               r"(?:talk|reply)\b", re.I),
)


def _state_path(base=None):
    root = Path(base) if base else BASE
    return root / "self" / STATE_NAME


def is_on(base=None):
    """True while listen-quietly-and-remember is on. A missing
    or corrupt state file reads as off. Never raises."""
    try:
        data = json.loads(
            _state_path(base).read_text(encoding="utf-8"))
        return bool(isinstance(data, dict) and data.get("on"))
    except Exception:
        return False


def set_on(on, base=None):
    """Turn the mode on or off, persisted. Returns the new
    state. Never raises."""
    try:
        path = _state_path(base)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(
            {"on": bool(on), "since": time.time() if on else None}),
            encoding="utf-8")
        tmp.replace(path)
    except Exception:
        pass
    return bool(on)


def _stripped(text):
    try:
        from tools import phrase_match as _pm
        return _pm.strip_politeness_keep_case(text or "")
    except Exception:
        return (text or "").strip()


def _start_match(text):
    """(matched, dictated_body) for a start ask. The body is
    what was dictated in the same breath, or "". A start ask
    followed by unrelated words ("just listen to the radio")
    is not a start ask at all."""
    t = _stripped(text)
    if not t:
        return False, ""
    # "Don't just listen, answer me" is the opposite ask.
    if re.match(r"^(?:don'?t|do\s+not|never)\s+(?:just\s+)?"
                r"(?:listen|be\s+quiet|hear\s+me\s+out)\b", t, re.I):
        return False, ""
    for rx in _START_RES:
        m = rx.match(t)
        if not m:
            continue
        tail = t[m.end():].strip()
        if not tail or _START_TAIL_OK.match(tail):
            return True, ""
        # Dictated words in the same breath: after a colon, a
        # comma/semicolon/dash, or "that ...".
        body = re.match(r"^(?:[:;,\-—]\s*|that\s+)(.+)$", tail,
                        re.I | re.S)
        if body and body.group(1).strip():
            return True, body.group(1).strip()
        return False, ""
    return False, ""


def is_start_ask(text):
    """True when the turn asks to listen quietly and remember,
    in plain words. Never raises."""
    try:
        return _start_match(text)[0]
    except Exception:
        return False


def is_clear_ask(text):
    """True when the turn ends the mode ("talk again", "you
    can talk now"). Never raises."""
    try:
        t = _stripped(text)
        return bool(t) and any(rx.match(t) for rx in _CLEAR_RES)
    except Exception:
        return False


def should_handle(text, base=None, speaker="owner"):
    """True when this turn belongs to the mode: a start ask, a
    clear ask while on, or any owner turn while on (dictated).
    Callers that file memory BEFORE the doors (the
    always-listening loop) ask this first, so a dictated turn
    is stored once, by the mode, and a negated/plain turn is
    never double-filed. Never raises."""
    try:
        if speaker != "owner":
            return False
        if is_start_ask(text):
            return True
        return is_on(base)
    except Exception:
        return False


def handle_chat_turn(text, store=None, base=None, speaker="owner",
                     day=None):
    """One turn through the mode. Returns:

    - the acknowledgement, on a start ask (mode now on; any
      words dictated in the same breath are stored);
    - "" (silence, handled) for a dictated follow-up while on
      — the words are stored as a voice note, no reply;
    - the clear acknowledgement on "talk again" (mode off);
    - None when the turn is not the mode's (ordinary chat, a
      guest turn, a clear ask while already off).

    ``store`` is the forever-memory dict the dictated words
    land in; the CALLER saves it (the chat paths do). With no
    store, the words are appended to the tree's memories file
    directly, so a caller with no store in hand still keeps
    them. Never raises."""
    try:
        if speaker != "owner":
            return None
        text = (text or "").strip()
        if not text:
            return None
        started, body = _start_match(text)
        if started:
            set_on(True, base=base)
            if body:
                _store(body, store, base, day)
            return ACK
        if not is_on(base):
            return None
        if is_clear_ask(text):
            set_on(False, base=base)
            return CLEAR_ACK
        _store(text, store, base, day)
        return ""
    except Exception:
        return None


def _store(body, store, base, day):
    """Keep one dictated turn as a voice note. With a store
    dict, into the dict (caller saves); without one, straight
    into the tree's memories file. Never raises."""
    try:
        from tools import voice_notes as _vn
        if store is not None:
            _vn.store_note_text(
                store, body, date=day,
                source="listen and remember")
            return
        root = Path(base) if base else BASE
        from tools import forever_memory as _fm
        path = root / "self" / "memories.json"
        loaded = _fm.load_memories(path)
        if _vn.store_note_text(
                loaded, body, date=day,
                source="listen and remember") is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            _fm.save_memories(loaded, path)
    except Exception:
        pass
