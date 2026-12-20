"""Quick voice notes for the Helper.

The owner says "remember this: ..." — spoken aloud in hands-free
voice, typed in chat, or through the command line — and the words
are kept as a memory row (kind "voice_note") in the forever store,
under the same never-fades rule as all memory: a note is never
hard-deleted, only hidden or superseded like any other row.

What is stored is the TEXT of what was said, plus the date. No
audio is ever recorded, no audio file is ever kept — the text is
the note. This module never touches a microphone and never opens
one; the hearing happened elsewhere (the voice loop) and only the
transcribed words arrive here.

Surfacing, two ways:
  (a) the owner asks "what did I note?" / "what were my notes?" and
      the notes are listed, newest first, each with its date;
  (b) when a later conversation touches a note's topic, the note is
      recalled with the retrieval, and the reply says plainly that
      it came from a voice note, and when.

This module only builds rows in a store dict handed to it — it
never opens the real self/ files itself. The caller loads the
store (tools.forever_memory.load_memories), calls the functions
here, and saves it back. That keeps the module testable with temp
dirs and keeps the save decision with the caller, like the rest
of the CLI.

Genderless language throughout: the owner is "the owner" / "them",
never gendered. No personal names anywhere.
"""

from __future__ import annotations

import re
from pathlib import Path

from tools import forever_memory as fm

NOTE_KIND = "voice_note"
NOTE_IMPORTANCE = 80
NOTE_CONFIDENCE = 100

# Phrases that open a voice note. The note is everything after the
# trigger. "remember this" is the main one; "note this" / "make a
# note" are accepted too. "write a note" / "write this down" are
# the same ask in plainer words (D17, Phase 2 live, Nov 21:
# "Write a note: ..." fell through to make-a-way because only
# "make a note" was listed). A bare "remember ..." with no "this" is
# NOT a note — that is ordinary talk ("remember when we..."), and
# the normal memory judge already decides whether to keep it.
_NOTE_TRIGGERS = (
    r"remember this fact",
    r"remember this",
    r"note to self",
    r"note this",
    r"make a note",
    r"write a note",
    r"write this down",
    r"jot this down",
    r"keep in mind(?: that)?",
    # "Don't forget X" is a POSITIVE remember ask — the
    # negation is part of the trigger, so the negated_before
    # guard (which looks before the trigger) never refuses it.
    r"(?:don't|do not|never) forget(?: that)?",
    r"remember that",
    # A bare "remember <fact>" ("remember my sister lives in
    # Ohio"): the fact must open with a personal word, so
    # "remember when we..." (chat), "remember the good old
    # days" (reminiscing), "remember to water the plants" (a
    # reminder) and "remember what I said" (a question) never
    # store a note. "Please remember the shop closes at five"
    # is handled separately in extract_note_text — the please
    # is what makes a definite fact an ask, not a memory.
    r"remember(?: that)? (?=(?:my|our|i|his|her|their)\b)",
)
_NOTE_RE = re.compile(
    r"(?:" + "|".join(_NOTE_TRIGGERS) + r")\s*:?\s*,?\s*([^:\s].*?)\s*$",
    re.IGNORECASE | re.DOTALL)
# The trigger on its own ("remember this", "remember this:") — a
# note request with nothing after it. Kept separate from _NOTE_RE:
# the body there must start with a real character, so a lone colon
# can never be captured as the note itself.
_NOTE_ONLY_RE = re.compile(
    r"^\s*(?:" + "|".join(_NOTE_TRIGGERS) + r")\s*:?\s*$",
    re.IGNORECASE)

# Phrases that ask for the notes back. All of them mean "list my
# voice notes" — none of them stores anything.
_NOTES_QUESTION_RES = (
    re.compile(r"\bwhat did i note\b", re.IGNORECASE),
    re.compile(r"\bwhat were my notes\b", re.IGNORECASE),
    re.compile(r"\bwhat are my notes\b", re.IGNORECASE),
    re.compile(r"\bwhat notes did i (take|make|leave)\b", re.IGNORECASE),
    re.compile(r"\b(show|list|read|show me|list out)\b.{0,20}\bmy notes\b",
               re.IGNORECASE),
    re.compile(r"^\s*(my notes|show notes|list notes)\s*[?.!]*\s*$",
               re.IGNORECASE),
)


# An explicit "do NOT keep this": the owner naming a remember
# verb under a negation. "Don't forget X" is NOT here — that is
# the positive synonym above. A negated remember stores
# NOTHING: handle_turn answers it plainly instead of letting
# the turn fall through to the memory judge, which might file
# the very fact the owner said not to keep.
_NEGATED_REMEMBER_RE = re.compile(
    r"\b(?:don't|do not|never)\s+"
    r"(?:please\s+)?"
    r"(?:remember|keep in mind|note(?: to self| this)?|"
    r"write (?:this|it) down|jot (?:this|it) down|"
    r"make a note)\b",
    re.IGNORECASE)
# A question ABOUT remembering is not a note: "do you remember
# my sister?", "can you remember that day?" ask, they do not
# tell. (A note whose BODY is a question — "remember this:
# what time is the train?" — still stores: the trigger there
# is "remember this", not a bare remember-fact.)
_REMEMBER_QUESTION_RE = re.compile(
    r"^\s*(?:do|does|did|can|could|will|would)\s+you\s+"
    r"(?:still\s+)?remember\b",
    re.IGNORECASE)


def is_negated_remember(text: str) -> bool:
    """True when the turn explicitly says NOT to keep something
    ("don't remember this: ...", "please don't remember my
    sister lives in Ohio", "never note to self ..."). Never
    raises."""
    try:
        return bool(_NEGATED_REMEMBER_RE.search(text or ""))
    except Exception:
        return False


def extract_note_text(text: str) -> str | None:
    """The note body after a "remember this" trigger, or None when
    the text is not a note request. Forgiving (Nov 14): the
    trigger may sit anywhere in the turn ("hey, remember this:
    buy tea", "can you remember this, buy tea") and politeness
    around it is stripped. A negation before the trigger
    refuses it ("don't remember this" keeps nothing). A trigger
    with nothing after it (\"remember this\" and then silence)
    returns None — there is nothing to keep, and the caller
    says so plainly."""
    if not text or not text.strip():
        return None
    if is_negated_remember(text):
        return None
    from tools import phrase_match as _pm
    stripped = _pm.strip_politeness(text.strip())
    # "I remember my childhood" is the owner remembering, not
    # asking Wren to keep a fact.
    if re.match(r"^(?:i|we)\s+remember\b", stripped):
        return None
    m = _NOTE_RE.search(stripped)
    if m and not _pm.negated_before(stripped, m.start()):
        # A question about remembering ("do you remember my
        # sister?") is not a note — but "can you remember
        # this, buy tea" IS one: the guard only refuses the
        # bare remember-fact trigger, never an explicit
        # remember-this/that/note trigger with a body.
        trigger = stripped[m.start():].split(None, 2)
        bare_fact = (len(trigger) > 1
                     and trigger[0] == "remember"
                     and trigger[1] in ("my", "our", "i", "his",
                                        "her", "their"))
        if not (bare_fact
                and _REMEMBER_QUESTION_RE.match(text.strip())):
            body = m.group(1).strip().strip("\"'").strip()
            return body or None
    # "Please remember <fact>" — the please makes it an ask
    # even when the fact opens with "the" ("please remember
    # the shop closes at five"). Politeness stripping ate the
    # please above, so read it off the original turn.
    pm = re.search(
        r"\bplease\s+remember(?:\s+that)?\s*:?,?\s*(.+?)\s*$",
        _pm.normalize(text))
    if pm:
        body = pm.group(1).strip().strip("\"'").strip()
        if body and body not in ("this", "that"):
            return body
    return None


def is_note_request(text: str) -> bool:
    """True when the text is a "remember this: ..." note request
    with actual words to keep."""
    return extract_note_text(text) is not None


def is_notes_question(text: str) -> bool:
    """True when the text asks for the notes back
    ("what did I note?", "show my notes")."""
    if not text or not text.strip():
        return False
    lowered = text.strip().lower()
    return any(rx.search(lowered) for rx in _NOTES_QUESTION_RES)


def add_note(store: dict, text: str, date: str | None = None,
             source: str = "voice note") -> dict | None:
    """Store a note request as a live voice_note row. ``text`` is
    the full turn ("remember this: buy more tea") — the trigger
    words are stripped, only the note itself is stored. Returns
    the new row, or None when the text holds no note (trigger with
    nothing after it, or not a note request at all). The caller
    saves the store; nothing is written here.

    A voice note is the owner's explicit instruction to keep
    something, so it stores at importance 80 and confidence 100:
    the words are exactly what was said. It is a plain row in the
    forever store, so the no-fade rule covers it — it is never
    hard-deleted, only hidden or superseded through the normal
    memory paths."""
    body = extract_note_text(text)
    if body is None:
        return None
    date = date or fm.today()
    # V36, Nov 18: a note is the owner's words, but when those
    # words ARE a classifiable fact about a person ("my friend
    # Sam likes to paint"), the row must carry the tag with it —
    # person + polarity (+ topic) — or the person-question
    # handlers can never see it and answer "you haven't told
    # me" for a fact that was told. The classification runs on
    # the ORIGINAL turn (the stored body is lowercased by the
    # forgiving trigger match, and the name patterns need the
    # capital). The note itself is unchanged: same words, same
    # kind, same importance — only the tag fields are added,
    # and only when the words classify as a person's fact.
    extras: dict = {}
    try:
        classified = fm.classify_turn(text)
    except Exception:
        classified = None
    if classified:
        # Only the person + polarity tags travel: the topic
        # stays the note's own derived topic (its words), and
        # the note's text, kind and importance are untouched.
        for key in ("person", "polarity"):
            if classified.get(key):
                extras[key] = classified[key]
    return fm.store_row(
        store, body, kind=NOTE_KIND, importance=NOTE_IMPORTANCE,
        confidence=NOTE_CONFIDENCE, source=source,
        topic=fm._derive_topic(body), date=date, **extras)


def store_note_text(store: dict, body: str,
                    date: str | None = None,
                    source: str = "voice note") -> dict | None:
    """Store ``body`` itself as a voice-note row — no trigger
    words to strip. The listen-quietly-and-remember mode
    (tools/listen_remember.py) files each dictated turn this
    way: the owner said to just remember, so the words are
    kept exactly, at the same importance as an explicit
    "remember this: ...". Returns the row, or None for an
    empty body. The caller saves the store."""
    body = (body or "").strip()
    if not body:
        return None
    extras: dict = {}
    try:
        classified = fm.classify_turn(body)
    except Exception:
        classified = None
    if classified:
        for key in ("person", "polarity"):
            if classified.get(key):
                extras[key] = classified[key]
    return fm.store_row(
        store, body, kind=NOTE_KIND, importance=NOTE_IMPORTANCE,
        confidence=NOTE_CONFIDENCE, source=source,
        topic=fm._derive_topic(body), date=date or fm.today(),
        **extras)


def list_notes(store: dict) -> list[dict]:
    """All live voice notes, newest first (by date, then by row
    id). Hidden and superseded notes never appear — a note the
    owner asked to forget stays forgotten."""
    notes = [r for r in fm.live_rows(store) if r.get("kind") == NOTE_KIND]
    notes.sort(key=lambda r: (r.get("created", ""), r.get("id", 0)),
               reverse=True)
    return notes


def format_note(row: dict) -> str:
    """One note as a plain line: its date and its words."""
    return "On %s you noted: %s" % (
        row.get("created", row.get("valid_from", "")), row.get("text", ""))


def format_notes(store: dict) -> str:
    """All live voice notes as plain text, newest first — or one
    plain line when there are none yet."""
    notes = list_notes(store)
    if not notes:
        return "No voice notes yet — say \"remember this: ...\" and I will keep it."
    return "\n".join(format_note(row) for row in notes)


def answer_notes_question(store: dict) -> str:
    """The reply to "what did I note?" — the notes list, plainly."""
    return format_notes(store)


def recall_notes_for(store: dict, text: str, top_k: int = 3) -> list[dict]:
    """Voice notes whose topic touches the given text — for a later
    conversation that comes back to something noted earlier.

    Scored by shared content words (the same tokenising the
    forever store uses, stopwords dropped, light stemming), so
    "tea" finds a note about "tea" and "buy more tea" finds it
    even better. A note needs at least one shared content word;
    with nothing shared, nothing is recalled — never the
    least-bad match. Returns [{"row": row, "score": int}] best
    first, at most top_k. Hidden and superseded notes never
    enter, and a note that only matches on little words ("the",
    "and") never counts."""
    if not text or not text.strip():
        return []
    query_words = set(fm._tokens(text))
    if not query_words:
        return []
    scored = []
    for row in list_notes(store):
        row_words = set(fm._tokens(row.get("text", "") + " "
                                   + row.get("topic", "")))
        shared = query_words & row_words
        if shared:
            scored.append({"row": row, "score": len(shared)})
    scored.sort(key=lambda d: (-d["score"], -d["row"].get("id", 0)))
    return scored[:top_k]


def format_recall(hit: dict) -> str:
    """One recalled note as a plain line for a reply — it says
    where it came from (a voice note) and when, never pretending
    it is a fresh fact."""
    row = hit["row"]
    return "From a voice note on %s: %s" % (
        row.get("created", row.get("valid_from", "")), row.get("text", ""))


def notes_for_reply(store: dict, text: str, top_k: int = 3,
                    profile: dict | None = None,
                    date: str | None = None) -> list[str]:
    """Voice-note lines to add to a reply's context for ``text``.
    Each line says plainly it came from a voice note, and when.
    Recalling a note also counts as using it (the same recall
    signal the rest of memory uses), so the note's topic words
    matter a little more next time — only when a profile is
    passed in. Returns [] when nothing touches a note's topic."""
    hits = recall_notes_for(store, text, top_k=top_k)
    if profile is not None:
        for hit in hits:
            fm.note_recall(store, hit["row"]["id"], profile,
                           date=date or fm.today())
    return [format_recall(hit) for hit in hits]


def handle_turn(store: dict, text: str, date: str | None = None,
                source: str = "voice note") -> dict:
    """One entry point for a typed or spoken turn. Returns
    {"action": ..., "reply": str, "row": row|None}:

    - "stored" — the turn was a note request; the note is in the
      store (the caller saves it) and the reply is "Noted." — the
      words the hands-free loop speaks out loud.
    - "listed" — the turn asked for the notes back; the reply is
      the notes list.
    - "none" — the turn was neither; the reply is "" and the
      caller carries on with the normal turn (brain, learning).

    The check order matters: a note request is stored even when
    it also looks like a question, and a notes question never
    stores anything. A trigger with nothing after it ("remember
    this" and then silence) is "none" with a plain reply saying
    there was nothing to keep — the caller speaks that instead
    of "Noted." — so the owner is never told a note was kept
    when it was not."""
    if not text or not text.strip():
        return {"action": "none", "reply": "", "row": None}
    stripped = text.strip()
    if is_negated_remember(stripped):
        # Explicitly not to keep: store nothing, and say so —
        # the caller must not let this turn fall through to
        # the memory judge either.
        return {"action": "not_stored",
                "reply": "Okay — I won't remember that.",
                "row": None}
    from tools import phrase_match as _pm
    if _NOTE_ONLY_RE.match(_pm.strip_politeness(stripped)):
        return {"action": "none",
                "reply": "There was nothing after \"remember this\" — "
                         "say it again with the note itself and I will "
                         "keep it.",
                "row": None}
    row = add_note(store, stripped, date=date, source=source)
    if row is not None:
        return {"action": "stored", "reply": "Noted.", "row": row}
    if is_notes_question(stripped):
        return {"action": "listed",
                "reply": answer_notes_question(store), "row": None}
    return {"action": "none", "reply": "", "row": None}


# ---------------------------------------------------------------------------
# File convenience: load the store, add a note, save it back.
# The CLI patch calls this; the GUI calls add_note on a store it
# already holds. The path is the caller's — tests pass a temp dir.
# ---------------------------------------------------------------------------

def add_note_to_file(text: str, memories_path: str | Path | None = None,
                     date: str | None = None) -> dict:
    """Add a note to the store file at ``memories_path`` (default:
    the real self/memories.json). Returns {"row": row|None,
    "reply": str}: "Noted." on success, a plain reason otherwise.
    A save failure is reported plainly and the row is NOT
    claimed as stored."""
    store = fm.load_memories(memories_path)
    result = handle_turn(store, text, date=date)
    if result["action"] != "stored":
        return {"row": None, "reply": result["reply"]}
    try:
        fm.save_memories(store, memories_path)
    except OSError as e:
        return {"row": None,
                "reply": "I could not save that note (%s) — it is "
                         "not stored. Try again." % e}
    return {"row": result["row"], "reply": "Noted."}


def list_notes_from_file(memories_path: str | Path | None = None) -> str:
    """The notes list from the store file at ``memories_path``
    (default: the real self/memories.json), as plain text."""
    return format_notes(fm.load_memories(memories_path))
