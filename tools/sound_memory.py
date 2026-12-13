"""Taught sound memory (V40.16, Bunny Dec 12): Wren remembers
sounds Bunny teaches it, and knows them next time.

Bunny: "we definitely want to build the ability to remember
sounds and what they are in there." Wren hears a sound, Bunny
tells Wren what the sound is, Wren remembers it and knows
what it is next time it hears it.

HOW: the same CLAP sound listener (tools/sound_listen.py)
turns a 10-second window into an audio embedding — a
fingerprint of what the sound is like. Teaching stores that
fingerprint with Bunny's label in ``self/taught_sounds.json``.
Later, when Wren listens ("what's that sound?"), the new
window's fingerprint is compared (cosine) against every
taught example; the best match and its score are facts for
the reply, hedged by score — door finds it, brain explains
it. Teaching the same label again adds another example and
strengthens it. No audio is stored, only fingerprints.

TEACHING (owner only, by voice or chat):
- "remember that sound, that's my kettle" — teaches from the
  last window Wren just heard (kept in RAM a few minutes),
  or listens now for ten seconds when there is no recent
  window (make/play the sound while it listens).
- "remember the sound on the PC, that's my alarm" — the PC's
  own sound (Windows loopback tap).
- "what sounds do you know?" — the list.
- "forget the sound called my kettle" — hides it (memories
  never fade: the row stays, it just stops matching; teach
  it again to bring it back).
- "rename the sound my kettle to the whistling kettle".

WREN'S OWN INITIATIVE (Bunny, Dec 12 ~03:24): "Well Wren
should be able to decide for itself what sounds to remember
also." When the initiative switch is ON, Wren also notices
sounds it keeps hearing: a novel sound (not matching anything
known) heard across several listening windows becomes a
candidate; the door gathers the facts (how often, how
novel, what it sounded like) and the BRAIN decides —
remember it or not, and what to call it in its own words
(stop, think, decide). Wren announces plainly what it
decided to remember and why, records it in the ledger, and
Bunny can list/rename/forget it exactly like a taught one.
Storage distinguishes taught-by-Bunny from
decided-by-Wren-itself, with when and why. Initiative OFF
means Wren never self-stores a sound (owner-taught still
works). Dedup: the same sound reinforces one entry instead
of being stored fifty times; no caps — Wren decides when
enough is enough. The biometric boundary applies doubly:
a plainly-speech window never even becomes a candidate.

BOUNDARIES (non-negotiable):
- Sounds and things only. A person's voice is NEVER stored
  as a fingerprint to recognize that person later — no voice
  prints, no identifying people by voice across sessions.
  When the label names a person's voice ("that's my voice",
  "that's Violet talking") or the window itself is plainly
  speech, Wren keeps only a plain note with NO fingerprint
  and says so. (Session-only voice separation in
  tools/voice_embedding.py is a different thing: RAM only,
  forgotten at session end, untouched by this module.)
- Owner-taught only: a guest command never teaches, renames,
  or forgets a sound (the learning law — owner + research,
  never strangers).
- Switch law: the master switch gates capture and matching,
  same as sound identification; OFF means cannot listen.
  Listing what Wren knows is memory, always available.
- Memories never fade, no caps: taught sounds persist in
  ``self/`` (portable backup carries them; updates never
  touch ``self/``), hide/supersede instead of hard-delete.
- Ambiguous or conflicting matches are asked about, never
  silently overwritten: teaching a sound that already
  matches a different taught label asks first (stop, think,
  decide — the facts are gathered here, the choice is
  Bunny's, and a low score is never stated as certain).

THRESHOLDS (measured Dec 12 on the real INT8 CLAP in this
tree, synthesized bell / arpeggio / noise-pattern sounds):
same-sound variants (quieter, shifted, light noise) scored
0.907-0.973 audio-to-audio cosine; different sounds scored
up to 0.895; a never-taught hum's best match was 0.814.
CLAP audio embeddings all live in one corner of the space,
so cosines run high — STRONG 0.90 / MAYBE 0.85 with a margin
over the runner-up, hedged in words, tuned when real-room
measurements exist. Synthetic sounds are stand-ins; real
mic proof on Bunny's PC is still owed.

Stdlib only. ``base`` param for tests so live ``self/`` is
never touched in tests. Load never raises.
"""

import json
import math
import re
import time
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
STORE_NAME = "taught_sounds.json"
SCHEMA_VERSION = 1

STATUSES = ("active", "hidden")
# A taught entry is a fingerprint ("sound") or a plain note
# with no fingerprint ("note" — a person's voice, by the
# biometric boundary; notes never match).
KINDS = ("sound", "note")

# Audio-to-audio cosine hedges (see module docstring for the
# measurements these come from).
STRONG_COS = 0.90
MAYBE_COS = 0.85
MARGIN = 0.02
# Teaching a window that already matches a DIFFERENT label at
# or above this asks first instead of silently filing it.
CONFLICT_COS = 0.90

# The last heard window stays teachable for this long.
LAST_HEARD_SECONDS = 300
# A pending conflict question stays answerable this long.
PENDING_SECONDS = 300

# RAM only: the last window Wren heard (embedding + scores),
# and a pending teach that is waiting on Bunny's yes/no.
# Neither is ever written to disk as-is; only a taught
# fingerprint is stored, under Bunny's label.
_LAST_HEARD = {}
_PENDING = {}


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def store_path(base=None):
    """Path of the taught-sounds store."""
    try:
        root = Path(base) if base else BASE
    except Exception:
        root = BASE
    return root / "self" / STORE_NAME


def _blank():
    return {"schema_version": SCHEMA_VERSION, "sounds": [],
            "candidates": [], "next_id": 1}


def _max_id(sounds):
    top = 0
    for s in sounds or []:
        try:
            top = max(top, int(s.get("id") or 0))
        except Exception:
            pass
    return top


def load(base=None):
    """The whole store dict. Corrupt/missing reads as a blank
    store — never raises."""
    try:
        path = store_path(base)
        if not path.is_file():
            return _blank()
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return _blank()
        out = dict(data)
        out.setdefault("schema_version", SCHEMA_VERSION)
        sounds = data.get("sounds")
        if isinstance(sounds, list):
            out["sounds"] = [s for s in sounds
                             if isinstance(s, dict)
                             and s.get("id") is not None]
        else:
            out["sounds"] = []
        cands = data.get("candidates")
        out["candidates"] = [c for c in cands
                             if isinstance(c, dict)] \
            if isinstance(cands, list) else []
        try:
            out["next_id"] = int(data.get("next_id") or 0) or \
                (_max_id(out["sounds"]) + 1)
        except Exception:
            out["next_id"] = _max_id(out["sounds"]) + 1
        if out["next_id"] <= _max_id(out["sounds"]):
            out["next_id"] = _max_id(out["sounds"]) + 1
        return out
    except Exception:
        return _blank()


def _save(base, data):
    """Atomic write (tools/safe_io). Returns True on success."""
    try:
        from tools import safe_io
        path = store_path(base)
        path.parent.mkdir(parents=True, exist_ok=True)
        safe_io.atomic_write_json(path, data)
        return True
    except Exception:
        return False


def _norm_label(label):
    return " ".join(str(label or "").split()).strip().lower()


def _clean_label(label):
    text = " ".join(str(label or "").split()).strip()
    text = text.strip(" .!?\"'")
    # "my kettle" stays "my kettle"; a leading article is
    # dropped so "the kettle" and "kettle" are one sound.
    text = re.sub(r"^(?:the|a|an)\s+", "", text, flags=re.I)
    return text[:120].strip()


def list_sounds(base=None, include_hidden=False):
    """Taught sounds, oldest first. Hidden ones only when
    asked (they are kept, never deleted)."""
    out = []
    for s in load(base)["sounds"]:
        if not include_hidden and s.get("status") != "active":
            continue
        out.append(s)
    return out


def get(base, label_or_id):
    """One taught sound by id or label (exact, then
    case-insensitive), any status, or None."""
    sounds = load(base)["sounds"]
    try:
        wanted_id = int(label_or_id)
    except Exception:
        wanted_id = None
    if wanted_id is not None:
        for s in sounds:
            if s.get("id") == wanted_id:
                return s
    wanted = _norm_label(_clean_label(label_or_id))
    for s in sounds:
        if _norm_label(s.get("label")) == wanted:
            return s
    return None


# --- The biometric boundary: a person's voice is never a
# stored fingerprint ---

# Labels that name a person's voice. "my voice", "Violet's
# voice", "that's me talking", "Bunny singing"... A thing
# that makes a voice-like sound (a talking toy, a voice
# memo beep) can be taught under a thing label; the guard is
# on naming a PERSON's voice, plus the speech check below.
_PERSON_VOICE_RES = [
    re.compile(r"\b(?:my|your|his|her|their)\s+voice\b", re.I),
    re.compile(r"\b\w+'s\s+voice\b", re.I),
    re.compile(r"\bvoice\s+of\b", re.I),
    re.compile(r"\b(?:me|him|her|them)\s+"
               r"(?:talking|speaking|singing|laughing|crying)\b",
               re.I),
    re.compile(r"\b\w+\s+(?:talking|speaking)\b", re.I),
]

# Zero-shot labels that mean the window is plainly people
# making vocal sounds. When one of these dominates the
# window, no fingerprint is stored whatever the label says —
# a fingerprint of speech could be used to recognize a
# person later, and that line does not move.
_SPEECH_LABELS = ("talking", "crowd", "laughter", "coughing",
                  "sneezing", "snoring", "baby crying")


def label_names_person_voice(label):
    """True when the label names a person's voice."""
    text = str(label or "")
    return any(p.search(text) for p in _PERSON_VOICE_RES)


def window_is_speech(scores):
    """True when a scored window (sound_listen result dict)
    is plainly speech/vocal: a speech label is the strongest
    thing heard and clears the listener's sure hedge."""
    try:
        from tools import sound_listen as slmod
        rows = []
        for kind in ("room", "outside"):
            rows.extend(scores.get(kind) or [])
        if not rows:
            return False
        rows = sorted(rows, key=lambda r: r[1], reverse=True)
        top_key, top_cos = rows[0][0], rows[0][1]
        return top_key in _SPEECH_LABELS \
            and top_cos >= slmod.SURE_COS
    except Exception:
        return False


# --- Matching ---

def _cosine(a, b):
    try:
        if not a or not b or len(a) != len(b):
            return 0.0
        dot = sum(float(x) * float(y) for x, y in zip(a, b))
        na = math.sqrt(sum(float(x) ** 2 for x in a)) or 1.0
        nb = math.sqrt(sum(float(y) ** 2 for y in b)) or 1.0
        return dot / (na * nb)
    except Exception:
        return 0.0


def match_embedding(embedding, base=None):
    """Match one window embedding against taught sounds.
    Returns a facts dict or None when nothing is close:

        {"label", "cosine", "runner_up": (label, cosine)|None,
         "examples", "taught_at", "strength":
         "strong"|"maybe"|"weak"}

    A label's score is its best example's cosine — teaching
    again adds examples and strengthens it. Hidden sounds and
    note-only entries never match. Never raises."""
    try:
        if not embedding:
            return None
        scored = []
        for s in list_sounds(base):
            if s.get("kind") != "sound":
                continue
            best = None
            for ex in s.get("examples") or []:
                cos = _cosine(embedding, ex.get("embedding"))
                if best is None or cos > best:
                    best = cos
            if best is not None:
                scored.append((best, s))
        if not scored:
            return None
        scored.sort(key=lambda row: row[0], reverse=True)
        cos, sound = scored[0]
        runner = None
        if len(scored) > 1:
            runner = (scored[1][1].get("label"), scored[1][0])
        if cos >= STRONG_COS and (
                runner is None or cos - runner[1] >= MARGIN):
            strength = "strong"
        elif cos >= MAYBE_COS:
            strength = "maybe"
        else:
            strength = "weak"
        return {"label": sound.get("label"), "cosine": cos,
                "runner_up": runner,
                "examples": len(sound.get("examples") or []),
                "taught_at": sound.get("created"),
                "origin": sound.get("origin") or "owner",
                "strength": strength}
    except Exception:
        return None


def render_match(match):
    """A taught-sound match as one plain-words line, hedged
    by score, or "" when there is nothing worth saying. The
    facts (label, score, when taught) are the door's; the
    wording stays plain so the brain's own voice carries the
    conversation around it."""
    if not match:
        return ""
    label = match.get("label") or "a sound you taught me"
    cos = match.get("cosine") or 0.0
    whose = ("a sound I decided to remember myself"
             if match.get("origin") == "wren"
             else "a sound you taught me")
    if match.get("strength") == "strong":
        return ("That is %s — %s "
                "(match %.2f)." % (label, whose, cos))
    if match.get("strength") == "maybe":
        runner = match.get("runner_up")
        extra = ""
        if runner and runner[1] >= MAYBE_COS:
            extra = (" It could also be %s (%.2f) — I am not "
                     "sure which." % (runner[0], runner[1]))
        return ("That sounds like %s, %s, "
                "but I am not certain (match %.2f).%s"
                % (label, whose, cos, extra))
    return ""


# --- The last heard window (RAM only) ---

def note_last_heard(result, source="mic", base=None,
                    _clock=None):
    """Keep the last scored window's embedding in RAM so a
    teach right after ("remember that sound, that's X") can
    use the sound Wren just heard instead of listening again.
    RAM only, expires in minutes, never written to disk."""
    try:
        emb = (result or {}).get("audio_embedding")
        if not emb:
            return
        _LAST_HEARD.clear()
        _LAST_HEARD.update({
            "embedding": list(emb), "scores": result,
            "source": source,
            "at": (_clock or time.monotonic)(),
            "base": str(base) if base else None,
        })
    except Exception:
        pass


def _last_heard(base=None, _clock=None):
    try:
        if not _LAST_HEARD:
            return None
        age = (_clock or time.monotonic)() - _LAST_HEARD["at"]
        if age > LAST_HEARD_SECONDS:
            return None
        return dict(_LAST_HEARD)
    except Exception:
        return None


# --- Teaching / forgetting / renaming ---

def _ledger(base, action, canonical, did):
    try:
        from tools import action_ledger as _ledger
        _ledger.record(base=base, action=action,
                       canonical=canonical, did=did,
                       for_whom="owner", source="asked",
                       outcome="ok")
    except Exception:
        pass


def teach(label, embedding=None, scores=None, source="mic",
          base=None, taught_by="owner", force=False,
          origin="owner", why=""):
    """Teach one sound. Returns (ok, reply_or_reason, sound).

    - Person's voice (label or plainly-speech window): a
      note-only entry, NO fingerprint, said plainly.
    - Same label again: another example, strengthened; a
      hidden sound comes back.
    - Matches a different label strongly and not ``force``:
      (False, question, None) and the teach is parked as
      pending for a yes/no — never silently filed.
    Never raises."""
    try:
        label = _clean_label(label)
        if not label:
            return False, ("Tell me what to call the sound — "
                           "like 'remember that sound, that's "
                           "my kettle'."), None
        data = load(base)
        existing = None
        for s in data["sounds"]:
            if _norm_label(s.get("label")) == _norm_label(label):
                existing = s
                break
        person_voice = label_names_person_voice(label) \
            or window_is_speech(scores or {})
        if person_voice or not embedding:
            # Note only: no fingerprint is stored. (No
            # embedding at all lands here too — a note is the
            # honest record when there is nothing to match.)
            if existing is None:
                existing = {
                    "id": data["next_id"], "label": label,
                    "kind": "note", "status": "active",
                    "created": _now(), "examples": [],
                    "renames": [], "origin": origin, "why": why,
                }
                data["next_id"] += 1
                data["sounds"].append(existing)
            existing["status"] = "active"
            if not _save(base, data):
                return False, ("I could not save that — it is "
                               "not stored."), None
            if person_voice:
                reply = ("I will remember the note '%s', but I "
                         "will not store a fingerprint of a "
                         "person's voice — I do not keep voice "
                         "prints or recognize people by voice "
                         "later. Sounds and things, yes; a "
                         "person's voice, no." % label)
            else:
                reply = ("I kept a note called '%s', but I had "
                         "no sound fingerprint to store, so I "
                         "cannot recognize it by ear yet. Teach "
                         "it while it is making the sound and "
                         "I will learn it properly." % label)
            _ledger(base, "sound_note_kept",
                    "keep sound note: %s" % label, reply)
            return True, reply, existing
        if not force:
            match = match_embedding(embedding, base=base)
            if match and match["cosine"] >= CONFLICT_COS \
                    and _norm_label(match["label"]) \
                    != _norm_label(label):
                _PENDING.clear()
                _PENDING.update({
                    "label": label, "embedding": list(embedding),
                    "scores": scores, "source": source,
                    "base": str(base) if base else None,
                    "at": time.monotonic(),
                    "conflicts_with": match["label"],
                })
                return False, (
                    "That sounds a lot like %s, which you "
                    "already taught me (match %.2f). Teach it "
                    "as '%s' anyway? Say yes, or say no and I "
                    "will leave it as %s."
                    % (match["label"], match["cosine"], label,
                       match["label"])), None
        example = {
            "embedding": [round(float(v), 6) for v in embedding],
            "taught_at": _now(), "taught_by": taught_by,
            "source": source,
        }
        if existing is None:
            existing = {
                "id": data["next_id"], "label": label,
                "kind": "sound", "status": "active",
                "created": _now(), "examples": [],
                "renames": [], "origin": origin, "why": why,
                "heard_count": 0,
            }
            data["next_id"] += 1
            data["sounds"].append(existing)
        was_hidden = existing.get("status") != "active"
        existing["kind"] = "sound"
        existing["status"] = "active"
        existing.setdefault("examples", []).append(example)
        if not _save(base, data):
            return False, ("I could not save that — it is not "
                           "stored."), None
        count = len(existing["examples"])
        if was_hidden:
            reply = ("Got it — '%s' is back, and I have "
                     "learned it again (%d example%s now). I "
                     "will know it next time I hear it."
                     % (label, count, "" if count == 1 else "s"))
        elif count > 1:
            reply = ("Got it — that is another example of "
                     "'%s' (%d now), so I know it better. I "
                     "will know it next time I hear it."
                     % (label, count))
        else:
            reply = ("Got it — I will remember that sound as "
                     "'%s'. Next time I hear it, I will know "
                     "what it is. Teach it to me again any "
                     "time and I will know it better." % label)
        _ledger(base, "sound_taught", "teach sound: %s" % label,
                reply)
        return True, reply, existing
    except Exception as exc:
        return False, ("Teaching that sound failed (%s) — "
                       "nothing was stored."
                       % exc.__class__.__name__), None


def forget(label, base=None):
    """Hide a taught sound (never hard-delete). Returns
    (ok, reply)."""
    try:
        data = load(base)
        wanted = _norm_label(_clean_label(label))
        for s in data["sounds"]:
            if _norm_label(s.get("label")) == wanted:
                if s.get("status") != "active":
                    return True, ("'%s' is already forgotten — "
                                  "I do not match it. It stays "
                                  "in my memory, hidden, and "
                                  "teaching it again brings it "
                                  "back." % s.get("label"))
                s["status"] = "hidden"
                s["hidden_at"] = _now()
                if not _save(base, data):
                    return False, ("I could not save that — "
                                   "nothing changed.")
                reply = ("Forgotten — I will not match '%s' "
                         "any more. It is hidden, not deleted: "
                         "memories never fade here, and "
                         "teaching it again brings it back."
                         % s.get("label"))
                _ledger(base, "sound_forgotten",
                        "forget sound: %s" % s.get("label"), reply)
                return True, reply
        return False, ("I do not know a taught sound called "
                       "'%s' — say 'what sounds do you know?' "
                       "and I will list them." % _clean_label(label))
    except Exception:
        return False, "Forgetting that sound failed — nothing changed."


def rename(old_label, new_label, base=None):
    """Rename a taught sound; the old name stays in its
    history. Returns (ok, reply)."""
    try:
        new_label = _clean_label(new_label)
        if not new_label:
            return False, "Tell me the new name for the sound."
        data = load(base)
        wanted = _norm_label(_clean_label(old_label))
        clash = None
        target = None
        for s in data["sounds"]:
            if _norm_label(s.get("label")) == wanted:
                target = s
            elif _norm_label(s.get("label")) \
                    == _norm_label(new_label):
                clash = s
        if target is None:
            return False, ("I do not know a taught sound "
                           "called '%s'." % _clean_label(old_label))
        if clash is not None:
            return False, ("There is already a taught sound "
                           "called '%s' — teach that one again "
                           "to add an example, or pick another "
                           "name." % new_label)
        if label_names_person_voice(new_label) \
                and target.get("kind") == "sound" \
                and target.get("examples"):
            # Renaming must not launder a stored fingerprint
            # into a person's-voice label (deep test Dec 13):
            # the teach door refuses voice fingerprints, and
            # the rename door must not create one by relabel.
            return False, ("I will not rename a sound I know "
                           "by ear to '%s' — I do not keep a "
                           "fingerprint under a person's-voice "
                           "name or recognize people by voice "
                           "later. Pick a name for the sound "
                           "itself, like 'my doorbell'."
                           % new_label)
        old = target.get("label")
        target.setdefault("renames", []).append(
            {"from": old, "to": new_label, "at": _now()})
        target["label"] = new_label
        if not _save(base, data):
            return False, "I could not save that — nothing changed."
        reply = ("Renamed — '%s' is now '%s'. I still know "
                 "the sound itself." % (old, new_label))
        _ledger(base, "sound_renamed",
                "rename sound: %s to %s" % (old, new_label), reply)
        return True, reply
    except Exception:
        return False, "Renaming that sound failed — nothing changed."


def summary(base=None):
    """Plain-words list of taught sounds, or "" when none."""
    sounds = list_sounds(base, include_hidden=True)
    if not sounds:
        return ""
    lines = []
    for s in sounds:
        if s.get("kind") == "note":
            detail = "note only, no fingerprint"
        else:
            n = len(s.get("examples") or [])
            detail = "%d example%s" % (n, "" if n == 1 else "s")
        state = "" if s.get("status") == "active" \
            else ", forgotten (hidden)"
        if s.get("origin") == "wren":
            who = "Wren decided to remember this itself"
            if s.get("why"):
                who += " — %s" % s["why"]
        else:
            who = "taught by Bunny"
        lines.append("- %s (%s, %s, %s%s)"
                     % (s.get("label"), detail, who,
                        s.get("created") or "?", state))
    return "\n".join(lines)


def sounds_block(base=None):
    """Prompt block for the brain: what sounds Wren knows, so
    it can talk about them in its own words. "" when none.
    Labels and counts only — never fingerprints."""
    try:
        active = [s for s in list_sounds(base)
                  if s.get("kind") == "sound"]
        if not active:
            return ""
        names = ", ".join(
            "'%s'" % s.get("label") for s in active)
        return ("Sounds you know by ear (taught sound "
                "memory — some taught by Bunny, some you "
                "decided to remember yourself): %s. When you "
                "listen and one of "
                "these matches, the match and its score are "
                "given to you as facts — say what it is in "
                "your own words, hedged when the score is "
                "low, never certain on a weak match. Bunny "
                "can teach more ('remember that sound, "
                "that's ...'), ask what sounds you know, "
                "rename one, or tell you to forget one. You "
                "never store a fingerprint of a person's "
                "voice." % names)
    except Exception:
        return ""


# --- Wren's own initiative: deciding for itself what sounds
# to remember (Bunny, Dec 12 ~03:24) ---

# A novel sound heard this many separate windows becomes a
# decision for the brain. Without a brain to decide, Wren
# waits until it has heard it this many times, then keeps it
# under an honest placeholder it can ask Bunny about.
INITIATIVE_HEARINGS = 3
INITIATIVE_NO_BRAIN_HEARINGS = 5
# Same-sound grouping for candidates (audio-to-audio cosine).
CANDIDATE_COS = 0.90
# Near-identical examples are not stored again — the hearing
# is counted instead (dedup, no caps).
DEDUP_COS = 0.98


def initiative_allowed(switches=None):
    """Master + initiative switches gate self-storing sounds.
    OFF means Wren does not decide to remember sounds on its
    own; owner-taught sounds still work."""
    try:
        from tools import sound_listen as slmod
        if slmod.gate_status(switches):
            return False
        s = switches if isinstance(switches, dict) else {}
        if not isinstance(switches, dict):
            from tools import system_audio as sysaudio
            s = sysaudio.read_switches()
        return bool(s.get("initiative", False))
    except Exception:
        return False


def _top_label(scores):
    try:
        rows = []
        for kind in ("room", "outside"):
            rows.extend((scores or {}).get(kind) or [])
        if not rows:
            return None, 0.0
        rows.sort(key=lambda r: r[1], reverse=True)
        return rows[0][0], rows[0][1]
    except Exception:
        return None, 0.0


def _brain_decide(facts, generate_fn=None):
    """The brain decides: remember this recurring sound or
    not, and what to call it in its own words. Returns
    (remember_bool, label_or_None, decided_bool) —
    decided_bool False when no brain could answer, so the
    door waits instead of deciding in the brain's place."""
    prompt = (
        "You keep hearing a sound you do not know. Facts: %s. "
        "Decide for yourself: is this sound worth remembering "
        "so you know it next time? Answer with exactly one "
        "line: 'REMEMBER: <what you would call this sound, "
        "in your own words>' or 'SKIP'. Never name it after a "
        "person or a person's voice." % facts)
    try:
        if generate_fn is not None:
            text = generate_fn(prompt) or ""
        else:
            from tools import brain as brainmod
            out = brainmod.generate("chat", prompt,
                                    max_tokens=60)
            text = out.get("text", "") if isinstance(out, dict) \
                else ""
    except Exception:
        return False, None, False
    text = " ".join(str(text or "").split()).strip()
    if not text:
        return False, None, False
    m = re.search(r"REMEMBER\s*:\s*(.+)$", text, re.I)
    if m:
        label = _clean_label(m.group(1))
        if label and not label_names_person_voice(label):
            return True, label, True
        return False, None, True
    if re.search(r"\bSKIP\b", text, re.I):
        return False, None, True
    return False, None, False


def note_heard_for_initiative(result, switches=None, base=None,
                              source="mic", generate_fn=None):
    """One heard window, considered for Wren's own sound
    memory. Door gathers facts (recurrence, novelty, what it
    sounded like); at the threshold the brain decides.
    Returns an announcement string when Wren decided to
    remember a sound itself, else "". Never raises.

    Gates: master + initiative switches. A plainly-speech
    window never becomes a candidate (biometric boundary).
    A sound Wren already knows just counts as heard again."""
    try:
        if not initiative_allowed(switches):
            return ""
        embedding = (result or {}).get("audio_embedding")
        if not embedding:
            return ""
        if window_is_speech(result or {}):
            return ""
        match = match_embedding(embedding, base=base)
        if match and match["cosine"] >= STRONG_COS:
            # Already known — count the hearing, store nothing
            # new (dedup: one entry, reinforced).
            data = load(base)
            for s in data["sounds"]:
                if _norm_label(s.get("label")) \
                        == _norm_label(match["label"]):
                    s["heard_count"] = int(
                        s.get("heard_count") or 0) + 1
                    s["last_heard"] = _now()
                    _save(base, data)
                    break
            return ""
        data = load(base)
        candidates = data.setdefault("candidates", [])
        cand = None
        for c in candidates:
            if c.get("status") not in ("candidate", "declined"):
                continue
            best = max((_cosine(embedding, e.get("embedding"))
                        for e in c.get("examples") or []),
                       default=0.0)
            if best >= CANDIDATE_COS:
                cand = c
                break
        top_label, top_cos = _top_label(result)
        if cand is None:
            cand = {"status": "candidate", "count": 0,
                    "first_heard": _now(), "examples": [],
                    "source": source}
            candidates.append(cand)
        cand["count"] = int(cand.get("count") or 0) + 1
        cand["last_heard"] = _now()
        if top_label:
            cand["sounded_like"] = top_label
            cand["sounded_like_cos"] = round(float(top_cos), 3)
        # Keep an example unless near-identical to one kept.
        if all(_cosine(embedding, e.get("embedding")) < DEDUP_COS
               for e in cand.get("examples") or []):
            cand.setdefault("examples", []).append({
                "embedding": [round(float(v), 6)
                              for v in embedding],
                "taught_at": _now(), "taught_by": "wren",
                "source": source})
        _save(base, data)
        count = cand["count"]
        ask_at = int(cand.get("next_ask_at")
                     or INITIATIVE_HEARINGS)
        if count < ask_at:
            return ""
        facts = ("heard %d separate times since %s, most "
                 "recently just now; it does not match any "
                 "sound you know; closest everyday sound it "
                 "resembles: %s (score %.2f, a guess)"
                 % (count, cand.get("first_heard") or "?",
                    cand.get("sounded_like") or "nothing clear",
                    cand.get("sounded_like_cos") or 0.0))
        remember, label, decided = _brain_decide(
            facts, generate_fn=generate_fn)
        if not decided:
            if count < INITIATIVE_NO_BRAIN_HEARINGS:
                return ""
            remember = True
            label = "unknown sound I keep hearing"
            facts += ("; no brain was available to name it, "
                      "so it is kept under a placeholder to "
                      "ask Bunny about")
        data = load(base)
        for c in data.get("candidates", []):
            if c.get("first_heard") == cand.get("first_heard") \
                    and c.get("count") == count:
                cand = c
                break
        if not remember:
            cand["status"] = "declined"
            cand["next_ask_at"] = count * 2
            _save(base, data)
            return ""
        cand["status"] = "remembered"
        cand["remembered_as"] = label
        _save(base, data)
        # Store it as Wren's own sound, with its examples.
        ok, _reply, sound = teach(
            label, embedding=cand["examples"][0]["embedding"],
            source=source, base=base, taught_by="wren",
            force=True, origin="wren",
            why="heard it %d times and decided it was worth "
                "remembering" % count)
        if not ok or sound is None:
            return ""
        # Carry the other distinct examples over (deduped).
        data = load(base)
        for s in data["sounds"]:
            if s.get("id") == sound.get("id"):
                have = s.setdefault("examples", [])
                for ex in cand.get("examples") or []:
                    if all(_cosine(ex.get("embedding"),
                                   h.get("embedding"))
                           < DEDUP_COS for h in have):
                        have.append(ex)
                s["heard_count"] = count
                _save(base, data)
                break
        announcement = (
            "I decided to remember that sound myself — I "
            "have heard it %d times now and it does not match "
            "anything I know, so I am keeping it as '%s'. "
            "Tell me if it has a real name, or say 'forget "
            "the sound called %s' and I will let it go."
            % (count, label, label))
        _ledger(base, "sound_self_remembered",
                "Wren decided to remember a sound: %s" % label,
                announcement)
        return announcement
    except Exception:
        return ""


# --- Chat door ---

_TEACH_RES = [
    # "remember that sound, that's my kettle"
    re.compile(r"\bremember (?:that|this|the) sound\b.*?"
               r"\b(?:that'?s|it'?s|it is|that is)\s+(.+)$", re.I),
    # "remember this sound: my kettle"
    re.compile(r"\bremember (?:that|this|the) sound\s*[:\-]\s*(.+)$",
               re.I),
    # "that sound is my kettle, remember it"
    re.compile(r"\bthat sound is\s+(.+?)[,.]?\s*remember\b", re.I),
    # "learn that sound, it's my kettle" / "teach you a sound: X"
    re.compile(r"\blearn (?:that|this|the) sound\b.*?"
               r"\b(?:that'?s|it'?s|it is|that is)\s+(.+)$", re.I),
    re.compile(r"\bteach you (?:a|that|this) sound\s*[:\-]\s*(.+)$",
               re.I),
    # "remember the sound on the PC, that's my alarm"
    re.compile(r"\bremember (?:that|this|the) sound on the "
               r"(?:pc|computer)\b.*?"
               r"\b(?:that'?s|it'?s|it is|that is)\s+(.+)$", re.I),
]
_LIST_RES = [
    re.compile(r"\bwhat sounds do you (?:know|remember)\b", re.I),
    re.compile(r"\blist (?:the |your |taught )?sounds\b", re.I),
    re.compile(r"\bwhat (?:taught )?sounds have i taught\b", re.I),
]
_FORGET_RE = re.compile(
    r"\bforget (?:the |that )?sound (?:called\s+)?(.+)$", re.I)
_RENAME_RE = re.compile(
    r"\brename (?:the )?sound (.+?) to (.+)$", re.I)
_YES_RE = re.compile(
    r"^\s*(?:yes|yeah|yep|teach it anyway|do it|go ahead)\b", re.I)
_NO_RE = re.compile(
    r"^\s*(?:no|nope|don'?t|leave it)\b", re.I)


def _pending_fresh():
    try:
        if not _PENDING:
            return None
        if time.monotonic() - _PENDING["at"] > PENDING_SECONDS:
            _PENDING.clear()
            return None
        return dict(_PENDING)
    except Exception:
        return None


def handle_chat_turn(text, switches=None, base=None,
                     speaker="owner", _tap=None, _mic=None,
                     _sessions=None, _tokenizer=None,
                     _audio=None, tier=None):
    """The taught-sound chat door. Owner only: a guest
    command never teaches, renames, or forgets (returns None,
    the turn falls through to ordinary chat).

    - teach patterns -> teach from the last heard window, or
      listen now (ten seconds) when there is none recent.
    - list / forget / rename patterns.
    - a yes/no answering a pending conflict question.

    Returns the reply string, or None when the turn is not a
    taught-sound command. Capture is master-switch gated,
    same as sound identification. Never raises."""
    try:
        if (speaker or "owner") != "owner":
            return None
        stripped = " ".join(str(text or "").split()).strip()
        if not stripped:
            return None
        # A pending conflict question gets its answer first.
        pending = _pending_fresh()
        if pending is not None:
            if _YES_RE.match(stripped):
                # Master OFF means no teaching from a heard
                # window either (deep test Dec 13): the yes is
                # kept pending, nothing is stored.
                from tools import sound_listen as _slgate
                _gate = _slgate.gate_status(switches)
                if _gate:
                    return _gate
                _PENDING.clear()
                _ok, reply, _s = teach(
                    pending["label"],
                    embedding=pending["embedding"],
                    scores=pending.get("scores"),
                    source=pending.get("source") or "mic",
                    base=base, force=True)
                return reply
            if _NO_RE.match(stripped):
                _PENDING.clear()
                return ("Left as %s — nothing new taught."
                        % pending.get("conflicts_with"))
        for pattern in _LIST_RES:
            if pattern.search(stripped):
                listing = summary(base)
                if not listing:
                    return ("No taught sounds yet. When a sound "
                            "is happening, say 'remember that "
                            "sound, that's my kettle' and I "
                            "will learn it and know it next "
                            "time.")
                return "Sounds you taught me:\n" + listing
        m = _RENAME_RE.search(stripped)
        if m:
            _ok, reply = rename(m.group(1), m.group(2), base=base)
            return reply
        m = _FORGET_RE.search(stripped)
        if m:
            _ok, reply = forget(m.group(1), base=base)
            return reply
        label = None
        for pattern in _TEACH_RES:
            m = pattern.search(stripped)
            if m:
                label = m.group(1)
                break
        if label is None:
            return None
        label = _clean_label(label)
        if not label:
            return None
        source = "tap" if re.search(
            r"\bon the (?:pc|computer)\b", stripped, re.I) \
            else "mic"
        # Person's-voice label: note only, no listening needed
        # and no fingerprint ever stored.
        if label_names_person_voice(label):
            _ok, reply, _s = teach(label, base=base)
            return reply
        # Master OFF gates teaching from the last heard
        # window too, not just fresh capture (deep test
        # Dec 13): OFF means cannot capture or recognize.
        from tools import sound_listen as _slgate
        _gate = _slgate.gate_status(switches)
        if _gate:
            return _gate
        # Teach from the sound Wren just heard when it is
        # recent; otherwise listen now.
        last = _last_heard(base)
        if last is not None and _audio is None \
                and _mic is None and _tap is None:
            _ok, reply, _s = teach(
                label, embedding=last["embedding"],
                scores=last.get("scores"),
                source=last.get("source") or source, base=base)
            return reply
        from tools import sound_listen as slmod
        ok, result, reason = slmod.listen_once(
            switches=switches, base=base, source=source,
            _tap=_tap, _mic=_mic, _sessions=_sessions,
            _tokenizer=_tokenizer, _audio=_audio, tier=tier)
        if not ok:
            if reason:
                return reason
            return ("I listened for ten seconds and heard "
                    "nothing, so there was no sound to learn. "
                    "Make the sound while I listen and ask "
                    "again.")
        note_last_heard(result, source=source, base=base)
        _ok, reply, _s = teach(
            label, embedding=result.get("audio_embedding"),
            scores=result, source=source, base=base)
        return reply
    except Exception:
        return None
