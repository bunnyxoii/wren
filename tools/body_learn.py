"""Whole-body learning from the real body (V40.11, Wave D).

Dec 7 report section 5: calibration, a small learned dynamics model,
scorecards, plain-words notes, teach-me demonstrations, learned skills.
Setup first (the profile), learning on top; the profile is safety,
learning is finesse.

Everything learned about a body lives with that body's profile, under
``self/body/<name>/learned/`` (profile, calibration, dynamics, notes,
episodes, skills) so the backup carries it:

- ``learned/calibration.json`` — the corrections table.
- ``learned/dynamics.json`` — the small dynamics model (a few hundred
  numbers at most).
- ``learned/what-i-know.md`` — plain-words notes. Every learned thing
  gets a plain-words version; if Wren cannot explain it in plain
  words, the learning is not finished.
- ``learned/episodes/episodes.jsonl`` — the log of movements: what was
  commanded, what happened, whether it worked. This is the training
  data.
- ``learned/skills/<skill-name>/`` — a learned skill plus its
  scorecard.
- ``learned/demonstrations/<name>.json`` — teach-me recordings.

Safety (non-negotiable, Dec 7 report section 5.2):

- Learning-mode caps apply (half speed/force — ``body_safety.
  learning_caps``); learning never raises a profile limit. Calibration
  only changes where Wren *aims*, never a limit.
- Learning never runs while Bunny is asleep, away, or not watching:
  every learning write checks ``body_safety.human_present_gate`` and
  the ``body_learning`` switch. Episode *logging* (writing down what
  already happened) is always allowed — the log is the record, not
  the practice — but updating the calibration or the dynamics model
  from an episode needs the learning gate open.
- RL on the real body is NOT built here. Learning is calibration +
  a small dynamics model + demonstrations, nothing more.

Wave A owns ``tools/body_profile.py`` (``load_profile``, ``BODY_DIR``)
and ``tools/body_safety.py`` (``learning_caps``,
``human_present_gate``). This module imports them when they exist
and falls back to contract-identical local versions when they do
not yet (Wave A lands in parallel) — the fallbacks are the safe
defaults from the contract, not a parallel implementation: the
human-present gate defaults to False (nobody confirmed present),
learning caps are half the profile's caps.

Stdlib only. Never raises on bad input: a bad episode, a bad
correction, or a corrupt store returns an ``ok: False`` dict or an
empty result, never an exception.
"""

import json
import math
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent

# ------------------------------------------------------------------
# Wave A imports (contract) with safe fallbacks.
# ------------------------------------------------------------------

try:  # Wave A: tools/body_profile.py
    from tools.body_profile import BODY_DIR as _PROFILE_BODY_DIR
    from tools.body_profile import load_profile as _wave_a_load_profile
except Exception:  # Wave A not landed yet.
    _PROFILE_BODY_DIR = None
    _wave_a_load_profile = None

try:  # Wave A: tools/body_safety.py
    from tools.body_safety import human_present_gate as _wave_a_gate
    from tools.body_safety import learning_caps as _wave_a_caps
except Exception:  # Wave A not landed yet.
    _wave_a_gate = None
    _wave_a_caps = None


def _body_root(base=None):
    """``self/body/`` for this tree (``base`` is a test hook)."""
    root = Path(base) if base else BASE
    return root / "self" / "body"


def _body_dir(body, base=None):
    name = _body_name(body)
    return _body_root(base) / name


def _body_name(body):
    """A body is a name (str) or a profile dict (uses its name)."""
    if isinstance(body, dict):
        return str(body.get("name") or "unnamed").strip() or "unnamed"
    return str(body or "unnamed").strip() or "unnamed"


def _learned_dir(body, base=None):
    return _body_dir(body, base) / "learned"


def _load_json(path, default):
    try:
        if not Path(path).is_file():
            return default
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, type(default)) else default
    except Exception:
        return default


def _save_json(path, data):
    """Atomic write (tmp + replace). Returns True on success."""
    try:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(path)
        return True
    except Exception:
        return False


def load_profile(body, base=None):
    """The profile dict for a body: Wave A's loader when it exists
    and no test ``base`` is given, else the profile file under
    ``base``/``self/body/<name>/profile.json``. ``{}`` when there
    is no profile — the callers then use safe defaults."""
    if isinstance(body, dict):
        return body
    name = _body_name(body)
    if base is None and _wave_a_load_profile is not None:
        try:
            prof = _wave_a_load_profile(name)
            if isinstance(prof, dict):
                return prof
        except Exception:
            pass
    path = _body_dir(name, base) / "profile.json"
    return _load_json(path, {})


def _switches(base=None, switches=None):
    """Switch states: an explicit dict wins, else
    ``self/switches.json`` merged over the V40.11 defaults
    (both body switches OFF). Never raises."""
    out = {"body_control": False, "body_learning": False}
    try:
        root = Path(base) if base else BASE
        path = root / "self" / "switches.json"
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for key in out:
                    if key in data:
                        out[key] = bool(data[key])
    except Exception:
        pass
    if isinstance(switches, dict):
        for key in out:
            if key in switches:
                out[key] = bool(switches[key])
    return out


def human_present_gate():
    """Is a human present, watching, with the e-stop in reach?
    Wave A's gate when it exists; otherwise False — nobody has
    confirmed presence, so learning does not run. Monkeypatchable
    in tests (``body_learn.human_present_gate = lambda: True``)."""
    if _wave_a_gate is not None:
        try:
            return bool(_wave_a_gate())
        except Exception:
            return False
    return False


def learning_caps(profile):
    """Half speed, half force, smaller steps (Dec 7 report 5.2).
    Wave A's caps when they exist; otherwise half the profile's
    own safety numbers. Never raises a limit — caps only shrink."""
    if _wave_a_caps is not None:
        try:
            caps = _wave_a_caps(profile)
            if isinstance(caps, dict) and caps:
                return caps
        except Exception:
            pass
    safety = (profile or {}).get("safety") or {}
    speed = safety.get("max_tool_speed_mm_s", 100)
    force = safety.get("max_grip_force_n", 5)
    step = safety.get("max_joint_step_deg", 15)
    try:
        speed = float(speed) / 2.0
    except Exception:
        speed = 50.0
    try:
        force = float(force) / 2.0
    except Exception:
        force = 2.5
    try:
        step = float(step) / 2.0
    except Exception:
        step = 7.5
    return {"max_tool_speed_mm_s": speed, "max_grip_force_n": force,
            "max_joint_step_deg": step}


def _learning_allowed(body, base=None, switches=None):
    """The gates for learning: ``body_learning`` ON, ``body_control``
    ON (the body must be attachable at all — learning never runs
    without control, V40.12 fix), and a human present and watching.
    Returns ``(allowed, reason)``."""
    sw = _switches(base, switches)
    if not sw.get("body_learning"):
        return False, "body_learning is OFF — learning is not allowed"
    if not sw.get("body_control"):
        return False, ("body_control is OFF — learning needs control; "
                       "the body cannot be attached or moved")
    if not human_present_gate():
        return False, ("no human present and watching — learning "
                       "never runs while Bunny is asleep, away, or "
                       "not watching")
    return True, ""


def _joints_of(command):
    """Joint angles out of a command dict, whatever its shape:
    ``{"joints": {...}}``, ``{"joint_deg": {...}}``, or a flat
    ``{joint_name: deg}`` mapping. Returns a dict of floats."""
    out = {}
    if not isinstance(command, dict):
        return out
    raw = command.get("joints") or command.get("joint_deg")
    if isinstance(raw, dict) and raw:
        items = raw.items()
    else:
        items = [(k, v) for k, v in command.items()
                 if k not in ("skill", "gripper", "speed", "force",
                              "at")]
    for key, value in items:
        try:
            out[str(key)] = float(value)
        except Exception:
            continue
    return out


# ------------------------------------------------------------------
# Plain-words notes — learned/what-i-know.md
# ------------------------------------------------------------------

def plain_words_notes(body, base=None):
    """The plain-words notes for a body (``learned/what-i-know.md``).
    When the file does not exist yet but calibration does, the notes
    are generated from the calibration table — the calibration report
    is plain words by nature ("the left elbow sits 3 degrees low").
    Returns "" when there is nothing learned yet. Never raises."""
    try:
        path = _learned_dir(body, base) / "what-i-know.md"
        if path.is_file():
            return path.read_text(encoding="utf-8")
        cal = calibration_for(body, base)
        if cal:
            lines = ["# What I know about my body",
                     "",
                     "Things I have measured about this body, in plain "
                     "words:"]
            for joint, offset in sorted(cal.items()):
                lines.append(_calibration_sentence(joint, offset))
            return "\n".join(lines) + "\n"
        return ""
    except Exception:
        return ""


def _calibration_sentence(joint, offset):
    """One plain-words line for one calibration offset."""
    try:
        off = float(offset)
    except Exception:
        return "- %s: correction %s." % (joint, offset)
    if abs(off) < 0.5:
        return "- %s sits true — no correction needed." % joint
    direction = "low" if off < 0 else "high"
    return ("- %s sits %.1f degrees %s, so I aim %.1f degrees the "
            "other way." % (joint, abs(off), direction, abs(off)))


def _append_note(body, line, base=None):
    """Append one plain-words line to ``what-i-know.md``, creating
    the file (with a heading) when it does not exist yet."""
    try:
        path = _learned_dir(body, base) / "what-i-know.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.is_file():
            path.write_text("# What I know about my body\n\n",
                            encoding="utf-8")
        with path.open("a", encoding="utf-8") as handle:
            handle.write("- %s\n" % line)
        return True
    except Exception:
        return False


def add_plain_words_note(body, line, base=None):
    """Add one plain-words note about what Wren learned. Returns
    True when it was written. (The learning write itself is the
    caller's job — this is the notebook, not the lesson.)"""
    if not (line or "").strip():
        return False
    return _append_note(body, str(line).strip(), base)


# ------------------------------------------------------------------
# Episodes — learned/episodes/episodes.jsonl
# ------------------------------------------------------------------

def _episodes_path(body, base=None):
    return _learned_dir(body, base) / "episodes" / "episodes.jsonl"


def _read_episodes(body, base=None):
    """All episodes for a body, oldest first. Corrupt lines are
    skipped, never fatal."""
    out = []
    try:
        path = _episodes_path(body, base)
        if not path.is_file():
            return out
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except Exception:
                continue
            if isinstance(row, dict):
                out.append(row)
    except Exception:
        return out
    return out


def record_episode(body, episode, base=None, switches=None):
    """Append one episode to ``learned/episodes/episodes.jsonl`` —
    what was commanded, what happened, whether it worked. Logging
    is always allowed (it is the record of what already happened);
    *learning from* the episode — updating the dynamics model —
    needs the learning gate open, and only happens then.

    Episode shape (extra fields are kept as-is)::

        {"skill": "hand over a cup",
         "command": {"joints": {"elbow": 90}},
         "observed": {"joints": {"elbow": 87}},
         "success": True, "miss_mm": 8, "time_s": 4.2,
         "smoothness": 0.9, "source": "asked"}

    Returns the stored entry (with ``id`` and ``at``), or
    ``{"ok": False, "reason": ...}`` when the episode is empty.
    Never raises."""
    try:
        if not isinstance(episode, dict) or not episode:
            return {"ok": False, "reason": "empty episode — nothing "
                    "to record"}
        path = _episodes_path(body, base)
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = _read_episodes(body, base)
        entry = dict(episode)
        entry["id"] = len(rows) + 1
        entry.setdefault("at", time.time())
        entry.setdefault("body", _body_name(body))
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry) + "\n")
        allowed, _reason = _learning_allowed(body, base, switches)
        if allowed:
            _update_dynamics_from_episode(body, entry, base)
        return entry
    except Exception as exc:  # logging must never break the move
        return {"ok": False, "reason": "could not record episode: %s"
                % exc}


def episodes(body, skill=None, base=None, limit=None):
    """Episodes for a body, newest first; filtered to one skill
    when ``skill`` is given. ``limit`` caps how many come back."""
    rows = _read_episodes(body, base)
    rows = list(reversed(rows))
    if skill:
        rows = [r for r in rows if r.get("skill") == skill]
    if limit is not None:
        try:
            rows = rows[:max(0, int(limit))]
        except Exception:
            pass
    return rows


# ------------------------------------------------------------------
# Calibration — learned/calibration.json
# ------------------------------------------------------------------

# A calibration correction is a small aim adjustment, never a limit
# change. One update may move a joint's offset by at most this much,
# so a bad measurement can never swing the aim wildly.
MAX_CALIBRATION_OFFSET_DEG = 10.0


def calibration_for(body, base=None):
    """The corrections table: ``{joint_name: offset_deg}`` — "the
    left elbow sits 3 degrees low" is ``{"elbow": -3.0}``. ``{}``
    when nothing has been measured yet. Never raises."""
    path = _learned_dir(body, base) / "calibration.json"
    data = _load_json(path, {})
    out = {}
    if isinstance(data, dict):
        for key, value in data.items():
            try:
                out[str(key)] = float(value)
            except Exception:
                continue
    return out


def update_calibration(body, corrections, base=None, switches=None):
    """Merge corrections into the calibration table. Gated: needs
    ``body_learning`` ON and a human present — a correction is
    learning, and learning never runs unwatched. Each offset is
    clamped to +/-10 degrees; a correction changes where Wren aims,
    never a profile limit.

    Returns ``{"ok": True, "calibration": {...}}`` or
    ``{"ok": False, "reason": ...}``. Every accepted correction
    also gets a plain-words line in ``what-i-know.md``."""
    try:
        if not isinstance(corrections, dict) or not corrections:
            return {"ok": False,
                    "reason": "no corrections given"}
        allowed, reason = _learning_allowed(body, base, switches)
        if not allowed:
            return {"ok": False, "reason": reason}
        current = calibration_for(body, base)
        changed = []
        for joint, value in corrections.items():
            try:
                offset = float(value)
            except Exception:
                continue
            offset = max(-MAX_CALIBRATION_OFFSET_DEG,
                         min(MAX_CALIBRATION_OFFSET_DEG, offset))
            current[str(joint)] = offset
            changed.append(str(joint))
        if not changed:
            return {"ok": False,
                    "reason": "no usable corrections given"}
        path = _learned_dir(body, base) / "calibration.json"
        if not _save_json(path, current):
            return {"ok": False,
                    "reason": "could not save calibration"}
        for joint in changed:
            _append_note(body, _calibration_sentence(
                joint, current[joint]), base)
        return {"ok": True, "calibration": current}
    except Exception as exc:
        return {"ok": False, "reason": "could not update "
                "calibration: %s" % exc}


# ------------------------------------------------------------------
# Dynamics model — learned/dynamics.json
# ------------------------------------------------------------------

def _dynamics_path(body, base=None):
    return _learned_dir(body, base) / "dynamics.json"


def _load_dynamics(body, base=None):
    data = _load_json(_dynamics_path(body, base), {})
    if not isinstance(data, dict):
        return {}
    joints = data.get("joints")
    if not isinstance(joints, dict):
        joints = {}
    return {"joints": joints, "episodes_used": int(
        data.get("episodes_used") or 0)}


def _update_dynamics_from_episode(body, episode, base=None):
    """Fold one episode into the dynamics model: per joint, the
    running mean of (observed - commanded) becomes the bias, and
    the observed/commanded ratio (clamped 0.8..1.2) becomes the
    gain. Small model — a few numbers per joint, trained in
    seconds. Only called when the learning gate is open."""
    try:
        commanded = _joints_of(episode.get("command"))
        observed = _joints_of(episode.get("observed"))
        if not commanded or not observed:
            return
        model = _load_dynamics(body, base)
        joints = model["joints"]
        for name, cmd in commanded.items():
            if name not in observed:
                continue
            obs = observed[name]
            entry = joints.get(name) or {"bias_deg": 0.0,
                                         "gain": 1.0, "n": 0}
            n = int(entry.get("n") or 0)
            bias = float(entry.get("bias_deg") or 0.0)
            gain = float(entry.get("gain") or 1.0)
            if cmd:
                ratio = obs / cmd
                ratio = max(0.8, min(1.2, ratio))
                new_gain = (gain * n + ratio) / (n + 1)
            else:
                new_gain = gain
            # Bias is the residual AFTER the gain: what the body
            # still does beyond the scale. Gain and bias together
            # must predict the observation, never double-count it.
            resid = obs - cmd * new_gain
            new_bias = (bias * n + resid) / (n + 1)
            joints[name] = {"bias_deg": round(new_bias, 3),
                            "gain": round(new_gain, 4), "n": n + 1}
        model["episodes_used"] = int(model.get("episodes_used") or 0) + 1
        _save_json(_dynamics_path(body, base), model)
    except Exception:
        pass


def dynamics_predict(body, command, base=None):
    """Predict what will actually happen for a command: the small
    learned model on top of the profile. Starts as identity +
    profile (commanded angles, plus the calibration offsets), and
    improves as episodes are recorded — the per-joint bias and
    gain learned from real moves.

    Returns ``{"predicted_joints": {...}, "confidence": 0..1,
    "episodes_used": n, "model": "identity+profile" | "learned"}``.
    Never raises."""
    try:
        commanded = _joints_of(command)
        cal = calibration_for(body, base)
        model = _load_dynamics(body, base)
        joints = model.get("joints") or {}
        predicted = {}
        for name, cmd in commanded.items():
            entry = joints.get(name) or {}
            bias = float(entry.get("bias_deg") or 0.0)
            gain = float(entry.get("gain") or 1.0)
            # Aim already corrected by calibration; the dynamics
            # bias is what the body really does beyond that.
            predicted[name] = round(cmd * gain + bias
                                    + cal.get(name, 0.0), 3)
        n = int(model.get("episodes_used") or 0)
        # Confidence grows with evidence, capped — a handful of
        # episodes is a hint, not a proof.
        confidence = round(min(0.9, n / 20.0), 2) if n else 0.0
        return {"predicted_joints": predicted,
                "confidence": confidence,
                "episodes_used": n,
                "model": "learned" if n else "identity+profile"}
    except Exception:
        return {"predicted_joints": _joints_of(command),
                "confidence": 0.0, "episodes_used": 0,
                "model": "identity+profile"}


# ------------------------------------------------------------------
# Scorecard — Dec 7 report section 5.3
# ------------------------------------------------------------------

def scorecard(body, skill, base=None):
    """The scorecard for one skill, from its episodes:

    - accuracy: average miss in mm (smaller is better).
    - smoothness: average smoothness 0..1 when episodes report it.
    - success rate: out of the last ten tries.
    - time: average seconds per try.

    ``{"skill": ..., "tries": n, "last_10": n, "success_rate": ...,
    "avg_miss_mm": ..., "avg_time_s": ..., "smoothness": ...}``.
    Empty when the skill has never been tried. Never raises."""
    try:
        rows = _read_episodes(body, base)
        rows = [r for r in rows if r.get("skill") == skill]
        if not rows:
            return {"skill": skill, "tries": 0, "last_10": 0,
                    "success_rate": None, "avg_miss_mm": None,
                    "avg_time_s": None, "smoothness": None}
        last10 = rows[-10:]
        successes = sum(1 for r in last10 if r.get("success"))
        misses = [float(r["miss_mm"]) for r in last10
                  if isinstance(r.get("miss_mm"), (int, float))]
        times = [float(r["time_s"]) for r in rows
                 if isinstance(r.get("time_s"), (int, float))]
        smooth = [float(r["smoothness"]) for r in rows
                  if isinstance(r.get("smoothness"), (int, float))]
        return {
            "skill": skill,
            "tries": len(rows),
            "last_10": len(last10),
            "success_rate": round(successes / len(last10), 2),
            "avg_miss_mm": (round(sum(misses) / len(misses), 1)
                            if misses else None),
            "avg_time_s": (round(sum(times) / len(times), 2)
                           if times else None),
            "smoothness": (round(sum(smooth) / len(smooth), 2)
                           if smooth else None),
        }
    except Exception:
        return {"skill": skill, "tries": 0, "last_10": 0,
                "success_rate": None, "avg_miss_mm": None,
                "avg_time_s": None, "smoothness": None}


# ------------------------------------------------------------------
# Demonstrations (teach-me) and learned skills
# ------------------------------------------------------------------

def record_demonstration(body, name, frames, base=None,
                         switches=None):
    """Record a teach-me demonstration: a list of joint frames with
    timestamps, from Bunny moving the arm by hand (or a leader arm)
    while Wren records. Gated like all learning: ``body_learning``
    ON and a human present. Frames outside the profile's joint
    ranges are refused — a demonstration must stay inside the
    limits, like every other movement.

    Stored at ``learned/demonstrations/<name>.json``. Returns
    ``{"ok": True, "name": ..., "frames": n, "path": ...}`` or
    ``{"ok": False, "reason": ...}``. Never raises."""
    try:
        if not (name or "").strip():
            return {"ok": False, "reason": "a demonstration needs "
                    "a name"}
        if not isinstance(frames, list) or not frames:
            return {"ok": False,
                    "reason": "a demonstration needs at least one "
                    "frame"}
        allowed, reason = _learning_allowed(body, base, switches)
        if not allowed:
            return {"ok": False, "reason": reason}
        profile = load_profile(body, base)
        limits = {}
        for limb in (profile.get("limbs") or []) \
                + (profile.get("legs") or []):
            for joint in limb.get("joints") or []:
                limits[joint.get("name")] = (
                    joint.get("min_deg"), joint.get("max_deg"))
        clean = []
        for frame in frames:
            if not isinstance(frame, dict):
                return {"ok": False,
                        "reason": "every frame must be a dict with "
                        "joint angles"}
            joints = _joints_of(frame.get("joints", frame))
            for joint_name, deg in joints.items():
                if joint_name in limits:
                    lo, hi = limits[joint_name]
                    try:
                        if lo is not None and deg < float(lo):
                            return {"ok": False, "reason":
                                    "%s at %s is below its limit "
                                    "%s" % (joint_name, deg, lo)}
                        if hi is not None and deg > float(hi):
                            return {"ok": False, "reason":
                                    "%s at %s is above its limit "
                                    "%s" % (joint_name, deg, hi)}
                    except Exception:
                        pass
            clean.append({"at": frame.get("at", time.time()),
                          "joints": joints})
        safe_name = "".join(c for c in str(name).strip()
                            if c.isalnum() or c in ("-", "_", " "))
        safe_name = safe_name.strip().replace(" ", "_") or "demo"
        path = (_learned_dir(body, base) / "demonstrations"
                / ("%s.json" % safe_name))
        data = {"name": str(name).strip(), "body": _body_name(body),
                "recorded_at": time.time(), "frames": clean,
                "frame_count": len(clean)}
        if not _save_json(path, data):
            return {"ok": False,
                    "reason": "could not save demonstration"}
        return {"ok": True, "name": str(name).strip(),
                "frames": len(clean), "path": str(path)}
    except Exception as exc:
        return {"ok": False, "reason": "could not record "
                "demonstration: %s" % exc}


def skills(body, base=None):
    """Learned skills for a body: every skill directory under
    ``learned/skills/``, each with its scorecard (Dec 7 report
    section 5.3) and its status. A skill is a named thing Wren can
    do — from demonstrations, or sim-trained (see
    ``tools/body_sim.py``). Returns a list of dicts, newest first.
    Never raises."""
    out = []
    try:
        root = _learned_dir(body, base) / "skills"
        if not root.is_dir():
            return out
        for folder in sorted(root.iterdir(), reverse=True):
            if not folder.is_dir():
                continue
            meta = _load_json(folder / "skill.json", {})
            if not isinstance(meta, dict):
                meta = {}
            name = meta.get("name") or folder.name
            card = scorecard(body, name, base)
            out.append({
                "name": name,
                "source": meta.get("source") or meta.get("trained_in")
                          or "unknown",
                "status": meta.get("status") or "registered",
                "trained_in": meta.get("trained_in"),
                "scorecard": card,
                "path": str(folder),
            })
    except Exception:
        return out
    return out
