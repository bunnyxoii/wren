"""Reflection learning loop — understand what I did, why the
outcome was what it was, all the reasons, and what would be
better next time (Bunny, Dec 18: think/learn well, body and
without).

What already existed, left alone: verify-and-reflect
(tools/self_guide.py) checks a finished job against real signals
and writes ONE templated lesson on failure; corrections lessons
are shown back before the next run; body episodes/scorecards
record tries. The real gap: nobody ever thought it through —
what I actually did, expected vs actual outcome, ALL the reasons
(mine, the world's, and the honestly unknown), what a better
outcome/way would have been, and one concrete next-time rule.
Success taught nothing at all.

Door finds it, brain explains it: the caller hands over the facts
(goal, steps done/failed/superseded, change events, outcome);
the brain reflects in its own words. No brain (or an unusable
reply) still stores a factual reflection built only from those
records, with the why marked unknown — never invented reasons.
Reflections persist in ``self/reflections.json`` (never deleted);
a failure/mistake/change next-time rule also goes to the
corrections lessons shown before the next similar job. Master
switch OFF means no reflection stored. Never money/send/share/
login/delete, never own-code edits: a next-time rule naming one
is stored as a reflection but never filed as a lesson to run.

Stdlib only. Never raises.
"""

import json
import re
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
STORE_NAME = "reflections.json"

_FORBIDDEN = ("buy ", "pay ", "send ", "post ", "share ", "upload",
              "log in", "login", "delete ", "transfer", "money",
              "edit your own code", "edit my own code")


def _clean(text, limit=500):
    return " ".join(str(text or "").split())[:limit]


def store_path(base=None):
    root = Path(base) if base else BASE
    return root / "self" / STORE_NAME


def load(base=None):
    try:
        data = json.loads(store_path(base).read_text(
            encoding="utf-8"))
        if isinstance(data, dict) and isinstance(
                data.get("reflections"), list):
            return data
    except Exception:
        pass
    return {"schema_version": 1, "reflections": []}


def _save(base, data):
    try:
        from tools import safe_io
        safe_io.atomic_write_json(store_path(base), data)
        return True
    except Exception:
        return False


def recent(base=None, kind=None, n=5):
    rows = load(base)["reflections"]
    if kind:
        rows = [r for r in rows if r.get("kind") == kind]
    return rows[-n:]


def _prompt(kind, goal, did, expected, actual, ok, facts):
    return (
        "You are Wren, looking back honestly at something you "
        "just did, to learn from it. Think it through in your "
        "own words.\n"
        "Kind of job: %s\nGoal: %s\n"
        "What I did:\n%s\n"
        "Expected outcome: %s\nActual outcome: %s (%s)\n"
        "Facts recorded along the way:\n%s\n\n"
        "Work out: what you did, whether the outcome was the "
        "one wanted, WHY it turned out that way — all the "
        "reasons you can honestly name, separating your own "
        "mistakes from things that changed in the world from "
        "what you simply do not know. Never invent a reason; "
        "an unknown reason is said plainly as unknown. Then "
        "what a better outcome, or a better way, would have "
        "been — checking every angle: your side, Bunny's side, "
        "other people, the body/environment, and future-you; "
        "what you might be missing and the opposite "
        "explanation — and one concrete rule for next time. Never plan "
        "to move money, send, share, log in, delete, or edit "
        "your own code.\n"
        "Reply in exactly these lines:\n"
        "WHAT_I_DID: <plain summary>\n"
        "OUTCOME: <expected vs actual, honestly>\n"
        "WHY: <all the reasons; mine / world / unknown>\n"
        "BETTER: <the better outcome or way>\n"
        "NEXT_TIME: <one concrete rule>\n"
        "UNKNOWN: <what you still do not know, or 'nothing'>"
        % (kind or "job", goal or "(not stated)",
           "\n".join("- " + d for d in did) or "- (nothing recorded)",
           expected or "(not stated)", actual or "(not stated)",
           "it worked" if ok else "it did not fully work",
           "\n".join("- " + f for f in facts)
           or "- (nothing recorded)"))


def _parse(text):
    out = {"what_i_did": "", "outcome": "", "why": "",
           "better": "", "next_time": "", "unknown": ""}
    keys = (("what_i_did:", "what_i_did"), ("outcome:", "outcome"),
            ("why:", "why"), ("better:", "better"),
            ("next_time:", "next_time"), ("unknown:", "unknown"))
    for line in (text or "").splitlines():
        stripped = line.strip()
        low = stripped.lower()
        for prefix, field in keys:
            if low.startswith(prefix):
                out[field] = _clean(stripped[len(prefix):])
    return out


def reflect(kind="", goal="", did=(), expected="", actual="",
            ok=False, facts=(), generate_fn=None, base=None,
            switches=None):
    """One reflection, stored. Returns the reflection dict
    (with ``lesson_filed``), or None when the Master switch is
    OFF. Never raises."""
    try:
        if (switches or {}).get("master") is False:
            return None
        did = [_clean(d, 200) for d in (did or ()) if _clean(d)]
        facts = [_clean(f, 300) for f in (facts or ()) if _clean(f)]
        parsed = {"what_i_did": "", "outcome": "", "why": "",
                  "better": "", "next_time": "", "unknown": ""}
        brain_used = False
        if generate_fn is not None:
            try:
                text = generate_fn(_prompt(
                    kind, goal, did, expected, actual, ok, facts))
                if isinstance(text, dict):
                    text = text.get("text") or ""
                if str(text or "").strip():
                    parsed = _parse(str(text))
                    brain_used = bool(parsed["why"]
                                      or parsed["next_time"])
            except Exception:
                brain_used = False
        if not brain_used:
            # Factual reflection only: records, no invented why.
            parsed = {
                "what_i_did": "; ".join(did) or "nothing recorded",
                "outcome": "expected %s; actual %s"
                           % (expected or "not stated",
                              actual or "not stated"),
                "why": ("recorded facts: %s"
                        % ("; ".join(facts) if facts else
                           "none — the reason is unknown")),
                "better": "",
                "next_time": "",
                "unknown": ("why it turned out this way beyond "
                            "the recorded facts"),
            }
        row = {"at": time.time(), "kind": kind or "job",
               "goal": _clean(goal, 300), "did": did,
               "expected": _clean(expected, 300),
               "actual": _clean(actual, 300), "ok": bool(ok),
               "facts": facts, "brain_used": brain_used,
               "lesson_filed": False}
        row.update(parsed)
        # File the next-time rule as a lesson shown before the
        # next similar job — only when something went wrong or
        # changed (success reflections stay in the store; the
        # 3-lesson buffer is for not repeating mistakes), and
        # never a forbidden action.
        next_time = _clean(parsed.get("next_time"), 280)
        if next_time and not ok and not any(
                w in (" " + next_time.lower() + " ")
                for w in _FORBIDDEN):
            try:
                from tools import corrections as _corr
                filed, _msg = _corr.add_correction(
                    kind or "job",
                    "Next time: %s (goal: %s)"
                    % (next_time, _clean(goal, 80)),
                    base=base, lesson=True)
                row["lesson_filed"] = bool(filed)
            except Exception:
                row["lesson_filed"] = False
        data = load(base)
        data["reflections"].append(row)
        _save(base, data)
        return row
    except Exception:
        return None


def summary_line(row):
    """One plain line for announcements/reports. Never raises."""
    try:
        if not row:
            return ""
        bits = ["Looked back at it: %s" % (row.get("outcome")
                                           or row.get("actual")
                                           or "")]
        if row.get("why"):
            bits.append("Why: %s" % row["why"])
        if row.get("better"):
            bits.append("Better: %s" % row["better"])
        if row.get("next_time"):
            bits.append("Next time: %s" % row["next_time"])
        if row.get("unknown") and row["unknown"].lower() \
                not in ("nothing", "none"):
            bits.append("Still unknown: %s" % row["unknown"])
        return _clean(" ".join(bits), 600)
    except Exception:
        return ""
