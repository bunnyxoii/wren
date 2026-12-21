"""Shared switch predicates (Stage 2 S0).

One place for the derived switch states both the CLI (main.py)
and the GUI (gui/app.py) need, so the two cannot drift apart.
These are pure functions of a switches dict — they import
nothing from gui or main, so either side can use them.

Switch defaults note (V40.28): there is still no single
registry home for the defaults themselves — main.py
(_DEFAULT_SWITCHES) and gui/switches_info.py (_DEFAULTS) each
hold a copy, and moving both onto one import needs main.py,
which was another worker's file this tier. Until then
tests/test_v4028_layout.py guards the copies against drift
(they must match exactly, except gui-only "multimodel").
This module remains the one home for derived predicates.

eyes_free_active(switches): Eyes-free mode is EFFECTIVE only
when the eyes_free switch is on. eyes_free ORs into the
voice, screen-watch and look-and-talk gates, adding the
eyes-free leg on top of the plain switches (voice, screen,
look_and_talk), which keep their own behaviour.
"""

__all__ = ["eyes_free_active", "blind_modes_active",
           "vision_mode", "realtime_active", "vision_halves",
           "write_guard_reason", "switch_on"]

import json
from pathlib import Path

_TRUE_WORDS = frozenset({"true", "on", "yes", "1"})
_FALSE_WORDS = frozenset({"false", "off", "no", "0", ""})


def switch_on(value, default=False):
    """One stored switch value as a bool, parsed — never
    ``bool(value)``. A hand-edited ``"false"`` / ``"off"`` /
    ``"no"`` / ``"0"`` string is OFF (``bool("false")`` is
    True, which resurrected switches the owner turned off);
    ``"true"`` / ``"on"`` / ``"yes"`` / ``"1"`` is ON. Real
    bools pass through, numbers are on only when non-zero,
    and anything unrecognised (None, a list, a typo) reads
    as ``default`` — callers gating on safety pass the
    closed default. Never raises."""
    try:
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return value != 0 and value == value  # NaN is off
        if isinstance(value, str):
            word = value.strip().lower()
            if word in _TRUE_WORDS:
                return True
            if word in _FALSE_WORDS:
                return False
        return bool(default)
    except Exception:
        return bool(default)


def write_guard_reason(switches_path, data):
    """The plain reason writing ``data`` to the switches file must
    NOT happen, or None when it may go ahead.

    The rule (Bunny, Nov 21 ~22:40 CST — audit decision 1): the
    switches file is never overwritten from empty. A damaged file
    still reads fail-open — the defaults — but
    no flip may destroy it, so one flip can never wipe the
    settings stored there.

    - The file is missing, empty, or a blank object: there is
      nothing stored to lose, so the write goes ahead.
    - The file parses as an object: the write goes ahead only
      when it keeps every key already stored there. A write that
      would silently drop a stored switch is refused.
    - The file has content but does not parse as an object
      (corrupt, or some other JSON shape): refused. The stored
      settings are unreadable, not absent, and overwriting would
      destroy the owner's only copy of them.

    A refusal names the way out: delete the file to start fresh,
    or fix it by hand. Never silent — every caller says the
    reason out loud in its own way (a returned message, a print,
    or a raised error carrying it). Never raises.
    """
    path = Path(switches_path)
    try:
        raw = path.read_bytes()
    except OSError:
        return None  # No file to protect: a fresh write is fine.
    if not raw.strip():
        return None  # Empty file: nothing stored to lose.
    try:
        stored = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return ("The switches file looks damaged, so I did not "
                "save that change — nothing changed. Delete "
                "self/switches.json to start fresh, or fix it by "
                "hand.")
    if not isinstance(stored, dict):
        return ("The switches file looks damaged, so I did not "
                "save that change — nothing changed. Delete "
                "self/switches.json to start fresh, or fix it by "
                "hand.")
    if not stored:
        return None  # Blank object: nothing stored to lose.
    data = data if isinstance(data, dict) else {}
    if any(k not in data for k in stored):
        return ("That change would lose settings already saved in "
                "the switches file, so I did not save it — nothing "
                "changed. Delete self/switches.json to start "
                "fresh, or fix it by hand.")
    return None


def eyes_free_active(switches):
    """True when eyes-free mode is on."""
    s = switches or {}
    return switch_on(s.get("eyes_free"))


def blind_modes_active(switches):
    """True when blind modes are on.

    Stage 2 S5: the same shape as eyes_free_active — blind
    modes read pictures for the owner. A mode that cannot run
    says so plainly instead of reading anything."""
    s = switches or {}
    return switch_on(s.get("blind_modes"))


def vision_mode(switches):
    """The vision mode: "pictures" or "realtime".

    A stored setting, not a switch (Nov 28, V40.2 — the
    real-time vision build): it holds two values, and a switch
    is on or off. Anything else stored — an old value, a
    typo — reads as "pictures", the safe default. Never
    raises."""
    try:
        mode = (switches or {}).get("vision_mode", "pictures")
    except Exception:
        return "pictures"
    return mode if mode in ("pictures", "realtime") else "pictures"


def realtime_active(switches):
    """True when real-time vision is EFFECTIVELY running.

    The mode says "realtime" AND the master is on AND at
    least one vision engine is on. No engine means the mode
    falls back to pictures, plainly — there is nothing to
    describe with. There is NO capability or RAM gate here
    (Nov 28 — Q5): if a PC is not powerful enough it simply
    will not be able to use real-time, and no guard decides
    that for the owner. Never raises."""
    try:
        s = switches or {}
        if vision_mode(s) != "realtime":
            return False
        if not switch_on(s.get("master", True), default=True):
            return False
        return switch_on(s.get("vision_builtin")) or switch_on(s.get("vision_vlm"))
    except Exception:
        return False


def vision_halves(switches):
    """Which real-time halves can run: {"camera": bool,
    "screen": bool}.

    The camera half needs the camera on (look-and-talk, or
    eyes-free, is the consent gate for looking — see the
    looker driver); the screen half needs Screen watch on
    (or eyes-free). One half off drops only that half: the
    mode stays "realtime" for the half still running. Never
    raises."""
    try:
        s = switches or {}
        eyes = eyes_free_active(s)
        return {
            "camera": switch_on(s.get("camera")) and (
                switch_on(s.get("look_and_talk")) or eyes),
            "screen": switch_on(s.get("screen")) or eyes,
        }
    except Exception:
        return {"camera": False, "screen": False}
