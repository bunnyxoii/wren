"""Body senses — Wren sees, hears, speaks and feels through the body.

Wave B, V40.11 Robot Body (brief: "Body senses", Dec 8, 2026).

The profile is the source of truth: whatever sense the profile lists,
Wren knows about and can use; whatever is not listed, Wren does not
know it has. Senses merge two places in the profile:

- ``profile["sensors"]`` — the flat sensor list (imu, touch, battery, ...)
- ``profile["head"]`` — cameras, microphones and speakers mounted on
  the head / torso.

Sense types covered (brief §"Body senses", extensible — a new kind of
sensor is just a new profile entry): cameras (rgb / depth / stereo /
ir / night), lidar, microphones (incl. arrays), speakers, touch,
force / torque, IMU / orientation, joint / wheel encoders, proximity /
ultrasonic / IR / time-of-flight, bump, cliff, temperature, light,
battery / power, humidity, gas / smoke, GPS.

Gates: body senses run under ``body_control`` (owner-only, default
OFF) plus the existing camera / mic / voice switches — OFF means the
sense is simply not available, never an error and never a guess.

Stdlib only. No hardware is touched here — readings come from the
link (the fake link in tests, the real link when attached).
"""

from __future__ import annotations

# Sense types whose readings are vision: gated by the "camera" switch.
VISION_TYPES = frozenset({"camera", "lidar", "depth"})
# Sense types that listen: gated by the "voice" switch.
HEARING_TYPES = frozenset({"microphone"})
# Sense types that speak: gated by the "voice" switch.
SPEAKING_TYPES = frozenset({"speaker"})

# Every sense type the brief names. Unknown types still pass through
# (the profile format is extensible) — this set is documentation of
# what V40.11 knows, not a closed list.
KNOWN_SENSE_TYPES = frozenset({
    "camera", "lidar", "depth", "microphone", "speaker", "touch",
    "force", "torque", "imu", "orientation", "encoder", "proximity",
    "ultrasonic", "infrared", "time-of-flight", "bump", "cliff",
    "temperature", "light", "battery", "power", "humidity", "gas",
    "smoke", "gps",
})


def _clean(entry: dict, source: str) -> dict:
    """One normalised sense dict; the caller's extra fields are kept."""
    out = dict(entry)
    out.setdefault("source", source)
    return out


def _head_senses(profile: dict) -> list[dict]:
    """Cameras / microphones / speakers listed under ``profile["head"]``."""
    head = profile.get("head") or {}
    if not isinstance(head, dict):
        return []
    senses: list[dict] = []
    for cam in head.get("cameras") or []:
        if not isinstance(cam, dict):
            continue
        entry = dict(cam)
        entry["type"] = "camera"
        # The camera kind (rgb / depth / stereo / ir / night) is the
        # subtype; the sense type stays "camera".
        entry["subtype"] = cam.get("type") or cam.get("kind") or "rgb"
        entry.setdefault("where", "head")
        senses.append(_clean(entry, "head"))
    for mic in head.get("microphones") or []:
        if not isinstance(mic, dict):
            continue
        entry = dict(mic)
        entry["type"] = "microphone"
        entry["subtype"] = mic.get("type") or mic.get("kind") or "microphone"
        entry.setdefault("where", "head")
        senses.append(_clean(entry, "head"))
    for spk in head.get("speakers") or []:
        if not isinstance(spk, dict):
            continue
        entry = dict(spk)
        entry["type"] = "speaker"
        entry["subtype"] = spk.get("type") or spk.get("kind") or "speaker"
        entry.setdefault("where", "torso")
        senses.append(_clean(entry, "head"))
    return senses


def _flat_senses(profile: dict) -> list[dict]:
    """Sensors listed under ``profile["sensors"]``."""
    senses: list[dict] = []
    for entry in profile.get("sensors") or []:
        if not isinstance(entry, dict):
            continue
        kind = entry.get("type") or entry.get("kind")
        if not kind:
            continue
        out = dict(entry)
        out["type"] = kind
        senses.append(_clean(out, "sensors"))
    return senses


def _sense_gate(sense: dict, switches: dict) -> bool:
    """True when this sense may be used under the given switch states."""
    kind = sense.get("type")
    if kind in VISION_TYPES:
        return bool(switches.get("camera", False))
    if kind in HEARING_TYPES or kind in SPEAKING_TYPES:
        return bool(switches.get("voice", False))
    return True


def senses_for(profile: dict, switches: dict | None = None) -> list[dict]:
    """Every sensor this body has, merged from ``sensors`` + ``head``.

    Each entry is a dict with at least ``type`` (e.g. ``"imu"``),
    ``where`` (when the profile says), ``reports`` (when the profile
    says) and ``source`` (``"sensors"`` or ``"head"``). Head cameras
    also carry ``subtype`` (``rgb`` / ``depth`` / ``stereo`` / ``ir`` /
    ``night``); head microphones carry ``subtype`` (``array`` / ...).

    ``switches`` is the live switches dict. When given, gating
    applies: ``body_control`` OFF means no body sense at all; the
    ``camera`` switch gates vision senses (camera / lidar / depth);
    the ``voice`` switch gates microphones and speakers. A gated-off
    sense is simply left out. When ``switches`` is None no gating is
    applied — the caller is responsible for gating (the GUI passes
    the live switches).
    """
    if not isinstance(profile, dict):
        return []
    merged: list[dict] = []
    seen: set[tuple] = set()
    for sense in _flat_senses(profile) + _head_senses(profile):
        key = (sense.get("type"), sense.get("subtype"),
               sense.get("where"))
        if key in seen:
            continue
        seen.add(key)
        merged.append(sense)
    if switches is None:
        return merged
    if not switches.get("body_control", False):
        return []
    return [s for s in merged if _sense_gate(s, switches)]


def sense_key(sense: dict) -> str:
    """Stable key for one sense in a readings dict."""
    kind = sense.get("type") or "unknown"
    where = sense.get("where")
    return f"{kind}@{where}" if where else kind


def _link_readings(link) -> dict:
    """Whatever readings the link can offer, as a plain dict.

    The link is duck-typed so the fake link (tests) and the real
    link (attached body) both work: ``sensor_readings()`` first,
    then ``read_sensors()``, then a ``sensor_values`` attribute,
    then ``status()`` (which at least carries ``battery_percent``).
    A link that offers nothing, or raises, simply yields no
    readings — never a crash, never an invented value.
    """
    if link is None:
        return {}
    for method in ("sensor_readings", "read_sensors"):
        fn = getattr(link, method, None)
        if callable(fn):
            try:
                readings = fn()
            except Exception:
                return {}
            if isinstance(readings, dict):
                return dict(readings)
            return {}
    values = getattr(link, "sensor_values", None)
    if isinstance(values, dict):
        return dict(values)
    status = getattr(link, "status", None)
    if callable(status):
        try:
            st = status()
        except Exception:
            return {}
        if isinstance(st, dict) and st.get("battery_percent") is not None:
            return {"battery": st["battery_percent"]}
    return {}


def read_sensors(link, profile: dict, switches: dict | None = None) -> dict:
    """Current readings for every sense this body has and may use.

    Returns ``{sense_key: {"type", "where", "value", "available"}}``.
    A sense that is switched off, or not in the profile, is simply
    not in the result. A sense with no reading right now reports
    ``value: None`` — no reading is not the same as no sense.
    """
    readings = _link_readings(link)
    out: dict = {}
    for sense in senses_for(profile, switches):
        key = sense_key(sense)
        value = readings.get(key)
        if value is None:
            value = readings.get(sense.get("type"))
        out[key] = {
            "type": sense.get("type"),
            "where": sense.get("where"),
            "value": value,
            "available": True,
        }
    return out


def capability_list(profile: dict) -> list[str]:
    """The sense capabilities of this body, as a list of strings.

    Re-export of ``profile_capabilities()`` from Wave A's
    ``tools/body_profile.py`` — the live CAN list for this body.
    The logic lives there, not here, so the two can never drift
    apart. (Lazy import: this module must import before Wave A's
    file lands.)
    """
    from tools.body_profile import profile_capabilities

    caps = profile_capabilities(profile)
    if isinstance(caps, dict):
        return list(caps.get("senses") or [])
    return list(caps)
