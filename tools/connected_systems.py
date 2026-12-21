"""NOT LIVE YET (V40.28): only caller is body_task_learn, itself not live.

Connected systems — learning whatever Wren connects to
(Bunny Dec 18: imagine a future self-aware AI that learns and
controls everything it connects to, very human-like, within the
personhood/switch laws).

Research-informed, own implementation (no outside code): the
useful ideas are a living model of the connected thing (what it
can do, its limits, its current state), noticing when that state
changes, learning from every control attempt's outcome, and
knowing plainly what is still unknown about it — the way a
person learns a new tool, vehicle, or body.

What existed: each connection was its own silo (body profile,
app allowlist, browser, hardware record) with no shared model,
no shared change noticing, and no shared learning from control
outcomes. This is that shared layer, small on purpose:

- ``learn_connection``: register/update what a connected thing
  is, what it claims it can do, its limits, and which switch
  gates it. Owner-only switches: OFF means cannot use, and
  ``model_block`` says so instead of offering the capability.
- ``observe``: a state snapshot in, change signals out (via
  tools/change_watch), model updated.
- ``record_control``: every control attempt and its outcome;
  reliability and unknowns are derived from real attempts,
  never assumed.
- ``model_block``: the brain-facing summary — capabilities,
  limits, last state, what worked/failed, what is unknown.

Boundaries: never stores biometric prints/templates (face/voice
keys are refused), never edits Wren's own code, never moves
money/sends/shares/logs in/deletes — this module only learns
and reports; acting stays with the gated doors. Store:
``self/connected_systems.json``, never deleted. Stdlib only,
never raises.
"""

import json
import re
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
STORE_NAME = "connected_systems.json"
_BIOMETRIC_RE = re.compile(
    r"(face|voice|fingerprint|biometric).*(print|template|"
    r"embedding|vector)", re.I)


def _clean(text, limit=200):
    return " ".join(str(text or "").split())[:limit]


def store_path(base=None):
    return (Path(base) if base else BASE) / "self" / STORE_NAME


def load(base=None):
    try:
        data = json.loads(store_path(base).read_text(
            encoding="utf-8"))
        if isinstance(data, dict) and isinstance(
                data.get("systems"), dict):
            return data
    except Exception:
        pass
    return {"schema_version": 1, "systems": {}}


def _save(base, data):
    try:
        from tools import safe_io
        safe_io.atomic_write_json(store_path(base), data)
        return True
    except Exception:
        return False


def _scrub(mapping):
    """Drop biometric print/template material, always."""
    out = {}
    for key, value in (mapping or {}).items():
        if _BIOMETRIC_RE.search(str(key)):
            continue
        out[str(key)] = value
    return out


def learn_connection(name, kind="", capabilities=(), limits=None,
                     switch="", base=None):
    """Register or update a connected thing's model. Returns
    the model dict, or None for a nameless thing. Never raises."""
    try:
        name = _clean(name, 80)
        if not name:
            return None
        data = load(base)
        model = data["systems"].get(name) or {
            "name": name, "kind": "", "capabilities": [],
            "limits": {}, "switch": "", "state": {},
            "attempts": [], "first_seen": time.time()}
        if kind:
            model["kind"] = _clean(kind, 80)
        caps = [_clean(c, 80) for c in (capabilities or ())
                if _clean(c)]
        for cap in caps:
            if cap not in model["capabilities"]:
                model["capabilities"].append(cap)
        if isinstance(limits, dict):
            model["limits"].update(_scrub(limits))
        if switch:
            model["switch"] = _clean(switch, 60)
        model["last_seen"] = time.time()
        data["systems"][name] = model
        _save(base, data)
        return model
    except Exception:
        return None


def get(name, base=None):
    return load(base)["systems"].get(_clean(name, 80))


def observe(name, snapshot, base=None):
    """State snapshot in, change signals out; model state
    updated. First observation is learning, not a change."""
    try:
        from tools import change_watch as _cw
        name = _clean(name, 80)
        snap = _scrub(snapshot if isinstance(snapshot, dict)
                      else {})
        model = get(name, base) or learn_connection(name, base=base)
        if model is None:
            return []
        signals = []
        if model.get("state"):
            signals = _cw.diff_snapshots(model["state"], snap)
        data = load(base)
        row = data["systems"].get(name) or model
        row["state"] = snap
        row["last_seen"] = time.time()
        data["systems"][name] = row
        _save(base, data)
        return signals
    except Exception:
        return []


def record_control(name, action, ok, detail="", base=None):
    """One control attempt and its real outcome — the learning
    signal. Returns the model, or None. Never raises."""
    try:
        name = _clean(name, 80)
        if not name:
            return None
        if get(name, base) is None:
            learn_connection(name, base=base)
        data = load(base)
        model = data["systems"][name]
        model.setdefault("attempts", []).append({
            "at": time.time(), "action": _clean(action, 160),
            "ok": bool(ok), "detail": _clean(detail, 300)})
        model["last_seen"] = time.time()
        _save(base, data)
        return model
    except Exception:
        return None


def unknowns(model):
    """What Wren honestly does not know about this thing yet:
    capabilities never tried, limits never stated, state never
    observed. Plain unknowns, never filled in by guessing."""
    out = []
    try:
        model = model or {}
        tried = " ".join(a.get("action") or ""
                         for a in model.get("attempts") or [])
        for cap in model.get("capabilities") or []:
            if cap.lower() not in tried.lower():
                out.append("never tried: %s" % cap)
        if not model.get("limits"):
            out.append("its limits are not known")
        if not model.get("state"):
            out.append("its current state has not been observed")
        if not model.get("attempts"):
            out.append("no control attempt has been made yet")
    except Exception:
        pass
    return out


def model_block(name, switches=None, base=None):
    """Brain-facing model summary. Switch OFF means cannot use:
    the block says that plainly and offers nothing. "" when the
    thing is unknown. Never raises."""
    try:
        model = get(name, base)
        if not model:
            return ""
        switch = model.get("switch") or ""
        if switch and not (switches or {}).get(switch, False):
            return ("Connected thing %r: the %s switch is OFF — "
                    "I cannot use it until Bunny turns it on."
                    % (model["name"], switch))
        attempts = model.get("attempts") or []
        worked = sum(1 for a in attempts if a.get("ok"))
        lines = ["Connected thing %r (%s): can %s."
                 % (model["name"], model.get("kind") or "thing",
                    ", ".join(model.get("capabilities") or [])
                    or "unknown yet")]
        if model.get("limits"):
            lines.append("Limits: %s." % "; ".join(
                "%s=%s" % kv for kv in
                sorted(model["limits"].items())))
        if model.get("state"):
            lines.append("Last state: %s." % "; ".join(
                "%s=%s" % kv for kv in
                sorted(model["state"].items())[:8]))
        if attempts:
            lines.append("Control attempts: %d, %d worked. Last: "
                         "%s (%s)." % (
                             len(attempts), worked,
                             attempts[-1].get("action"),
                             "worked" if attempts[-1].get("ok")
                             else "did not work: %s"
                             % attempts[-1].get("detail")))
        unknown = unknowns(model)
        if unknown:
            lines.append("Still unknown: %s."
                         % "; ".join(unknown))
        return " ".join(lines)
    except Exception:
        return ""
