"""Design memory (V40.12, Bunny Dec 9): what Wren built and
designed, and how to make it better later.

When Wren builds or designs something for the user, it keeps a
design record — not just the finished thing, but how it got
there: what it is, what it is for, the decisions made and why,
what Wren did NOT know at the time, what could be better, which
model built it, and when. Later it can look back and improve the
design: with a new model (re-read past designs with the new
brain, note what could be better now), or with research from
trusted sources (web switch gated, owner + research only, never
strangers). Improvement notes are written on the record — the
design itself is never silently rewritten.

The anti-overwhelm rule: improvement work happens in free time
(downtime, the same daily rhythm as the self-summary review) or
when improving that design IS the priority — never above the
user's current work, never a constant grind. Wren proposes
improvements in its own words (brain words, never a fixed
template). It applies a change only when the user asked for it,
or when improving that design is the current priority — and every
applied change goes in the action ledger with a plain
announcement of what changed and why.

Boundaries (non-negotiable):
- Wren never edits its own code. It improves the USER's designs
  (programs, scripts, plans, things it built for the user) —
  never its own source.
- Research is trusted sources only, web switch gated.
- Design records are the user's work: the owner can see them,
  ask about them, and tell Wren to drop one. "Remove" means
  supersede or hide — never hard-delete (standing memory law).
- Guesses are labelled as guesses. Nothing is presented as
  improved until it is tested — never trust just the code, run
  it and see.

Records live under ``self/`` (so backup/restore carries them),
next to the action ledger. Same shape as tools/action_ledger.py:
JSON store, atomic write, never raises.
"""

import json
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
STORE_NAME = "designs.json"
MAX_NOTES = 50

# Note kinds.
NOTE_MODEL_CHANGE = "model-change"
NOTE_RESEARCH = "research"
NOTE_REVIEW = "review"
NOTE_APPLIED = "applied"


def store_path(base=None):
    """Path of the design store."""
    try:
        root = Path(base) if base else BASE
    except Exception:
        root = BASE
    return root / "self" / STORE_NAME


def load(base=None):
    """All design records, oldest first. Corrupt/missing reads []."""
    try:
        path = store_path(base)
        if not path.is_file():
            return []
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            return []
        out = []
        for row in data:
            if isinstance(row, dict) and row.get("id"):
                out.append(row)
        return out
    except Exception:
        return []


def _save(base, records):
    """Atomic write (tmp + replace). Returns True on success."""
    try:
        path = store_path(base)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(records, indent=2),
                       encoding="utf-8")
        tmp.replace(path)
        return True
    except Exception:
        return False


def _next_id(records):
    next_id = 1
    for row in records:
        try:
            next_id = max(next_id, int(row.get("id") or 0) + 1)
        except Exception:
            pass
    return next_id


def create(base=None, name="", purpose="", kind="program",
           decisions=None, did_not_know=None, could_be_better=None,
           built_by_model=None, path=None, at=None):
    """Create one design record. Returns the record dict, or None
    when nothing could be recorded (no name, or the write failed).
    ``decisions`` is a list of {"decision", "why"}; the other lists
    are plain strings. Never raises."""
    try:
        name = (name or "").strip()
        if not name:
            return None
        records = load(base)
        record = {
            "id": _next_id(records),
            "at": at if at is not None else time.time(),
            "name": name,
            "purpose": (purpose or "").strip(),
            "kind": (kind or "program").strip() or "program",
            "decisions": [{"decision": str(d.get("decision", "")),
                           "why": str(d.get("why", ""))}
                          for d in (decisions or [])
                          if isinstance(d, dict)],
            "did_not_know": [str(x) for x in (did_not_know or [])],
            "could_be_better": [str(x)
                                for x in (could_be_better or [])],
            "built_by_model": (built_by_model or "").strip() or None,
            "path": (str(path) if path else None),
            "notes": [],
            "status": "active",
            "superseded_by": None,
        }
        records.append(record)
        if not _save(base, records):
            return None
        return record
    except Exception:
        return None


def get(base=None, design_id=None):
    """One record by id, or None. Never raises."""
    try:
        for row in load(base):
            if int(row.get("id") or 0) == int(design_id):
                return row
        return None
    except Exception:
        return None


def list_active(base=None):
    """Active records only (not superseded, not hidden), oldest
    first. Never raises."""
    try:
        return [r for r in load(base)
                if (r.get("status") or "active") == "active"]
    except Exception:
        return []


def add_note(base=None, design_id=None, kind=NOTE_REVIEW, text="",
             source=None, model=None, at=None):
    """Add an improvement note to a record. Returns the note, or
    None when the record is missing, the text is empty, or the
    write failed. A research note REQUIRES a source (trusted
    source only — the caller checks the web switch first); a
    note without one is refused, never recorded sourceless.
    Never raises."""
    try:
        text = (text or "").strip()
        if not text:
            return None
        if kind == NOTE_RESEARCH and not (source or "").strip():
            return None
        records = load(base)
        for row in records:
            if int(row.get("id") or 0) != int(design_id):
                continue
            if (row.get("status") or "active") != "active":
                return None
            note = {
                "at": at if at is not None else time.time(),
                "kind": kind,
                "text": text,
                "source": (source or "").strip() or None,
                "model": (model or "").strip() or None,
            }
            notes = list(row.get("notes") or [])
            notes.append(note)
            row["notes"] = notes[-MAX_NOTES:]
            if not _save(base, records):
                return None
            return note
        return None
    except Exception:
        return None


def review_prompt(record, new_model=None):
    """The prompt for the brain to re-read a design with a new
    model: what it is, why it was built that way, what Wren did
    not know then, what could already be better, and what the new
    model should look for. The brain's words come back as a
    model-change note — this only formats the record, it never
    calls the brain. Never raises."""
    try:
        record = record or {}
        lines = [
            "You built this design%s:" % (
                " with %s" % record.get("built_by_model")
                if record.get("built_by_model") else ""),
            "What it is: %s" % (record.get("name") or "?"),
            "What it is for: %s" % (record.get("purpose") or "?"),
        ]
        for d in (record.get("decisions") or []):
            lines.append("Decision: %s — why: %s"
                         % (d.get("decision", ""),
                            d.get("why", "")))
        for x in (record.get("did_not_know") or []):
            lines.append("What you did not know then: %s" % x)
        for x in (record.get("could_be_better") or []):
            lines.append("What could already be better: %s" % x)
        for n in (record.get("notes") or []):
            lines.append("Earlier note (%s): %s"
                         % (n.get("kind", "note"), n.get("text", "")))
        lines.append(
            "You are now %s. Look at this design again with what "
            "you know now: what could you do better now that you "
            "could not do before? What did you not know then that "
            "you know now? Answer in your own words, plainly — "
            "say what could be better and why, and label anything "
            "you are guessing as a guess."
            % (new_model or "a newer model"))
        return "\n".join(lines)
    except Exception:
        return ""


def review_candidates(base=None, current_model=None):
    """Active records a model change should re-read: built by a
    different model than the current one, and with no
    model-change note from the current model yet. Oldest first.
    Never raises."""
    try:
        current = (current_model or "").strip()
        if not current:
            return []
        out = []
        for row in list_active(base):
            if (row.get("built_by_model") or "") == current:
                continue
            noted = any(
                (n.get("kind") == NOTE_MODEL_CHANGE
                 and (n.get("model") or "") == current)
                for n in (row.get("notes") or []))
            if not noted:
                out.append(row)
        return out
    except Exception:
        return []


def review_next_candidate(base=None, current_model=None,
                          generate_fn=None):
    """One bounded downtime review: take the next candidate for
    the current model, ask the brain to re-read it (via
    ``generate_fn``, the caller's brain), and record its words
    as a model-change note. Returns the note, or None when there
    is no candidate, no brain, or the brain said nothing. The
    note is the brain's own words — this module never invents
    one. Never raises."""
    try:
        candidates = review_candidates(base, current_model)
        if not candidates or generate_fn is None:
            return None
        record = candidates[0]
        prompt = review_prompt(record, current_model)
        if not prompt:
            return None
        try:
            text = generate_fn(prompt)
        except Exception:
            return None
        text = (text or "").strip()
        if not text:
            return None
        return add_note(base, record.get("id"),
                        kind=NOTE_MODEL_CHANGE, text=text,
                        model=current_model)
    except Exception:
        return None


def supersede(base=None, design_id=None, superseded_by=None):
    """Mark a record superseded (a newer design replaced it).
    The record stays — "remove" never hard-deletes. Returns
    True on success. Never raises."""
    try:
        records = load(base)
        for row in records:
            if int(row.get("id") or 0) != int(design_id):
                continue
            row["status"] = "superseded"
            row["superseded_by"] = superseded_by
            return _save(base, records)
        return False
    except Exception:
        return False


def hide(base=None, design_id=None):
    """Mark a record hidden (the owner asked to drop it). The
    record stays, hidden — "remove" never hard-deletes. Returns
    True on success. Never raises."""
    try:
        records = load(base)
        for row in records:
            if int(row.get("id") or 0) != int(design_id):
                continue
            row["status"] = "hidden"
            return _save(base, records)
        return False
    except Exception:
        return False


def apply_change(base=None, design_id=None, change_text="",
                 model=None):
    """Record an applied improvement: the change goes in the
    action ledger (so it is announced like every other action
    Wren takes) and as an "applied" note on the record. Returns
    the plain announcement string, or None when nothing was
    recorded. The caller speaks the announcement; this module
    never speaks. Never raises."""
    try:
        change_text = (change_text or "").strip()
        if not change_text:
            return None
        record = get(base, design_id)
        if record is None:
            return None
        from tools import action_ledger as _ledger
        _ledger.record(
            base=base, action="design_improvement",
            canonical="improve design: %s" % record.get("name"),
            did="Improved %s: %s" % (record.get("name"),
                                     change_text),
            context="design %s" % record.get("name"),
            source="asked")
        add_note(base, design_id, kind=NOTE_APPLIED,
                 text=change_text, model=model)
        return ("I improved %s: %s"
                % (record.get("name"), change_text))
    except Exception:
        return None
