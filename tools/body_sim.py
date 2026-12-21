"""NOT LIVE YET (V40.28): no live caller in main/gui/chat; scaffolding only.

Sim-to-real scaffolding (V40.11, Wave D) — Dec 8 report.

The layer training plugs into. NO actual RL training runs in this
build: training runs happen on the Kaggle GPU lane later (V40.12).
What is built here is the scaffolding — export the sim model,
register a sim-trained policy, deploy it probationary, keep the
sim honest with real data, and fall back to the profile when the
sim is wrong.

The loop (Dec 8 report section 2): sim trains -> real body tries
it carefully -> real data fixes the sim (domain randomization
centred on measured values, system identification, Real2Sim2Real)
-> sim trains better. The gap never reaches zero; real data is
what shrinks it.

- ``export_sim_model`` — profile -> MJCF (MuJoCo first) + URDF
  (PyBullet-loadable) under ``self/body/<name>/sim/``. If neither
  MuJoCo nor PyBullet is installed, the files are still exported
  and the sim is reported as "not installed" — never a crash.
- ``register_policy`` — a sim-trained policy file + training log,
  stored in ``learned/skills/<skill-name>/`` with its scorecard.
- ``deploy_policy`` — PROBATIONARY deployment: supervised, half
  speed/force, ten supervised real tries before normal caps. Sim
  never raises a limit. Requires ``body_control`` ON (to move at
  all), ``body_learning`` ON (to practise/learn), and a human
  present.
- ``sim_status`` — is sim set up, is it healthy, last training
  run, gap estimate.
- ``record_sim_correction`` — real data -> sim correction log:
  the measured truth becomes the centre of the randomization
  range.
- ``fallback_to_profile`` — sim unavailable/broken/wrong ->
  profile control only; a failing skill is switched off and the
  failure becomes data in the episode log.
- ``downtime_training_job`` — a background-job record: lowest
  priority, never blocks the body, never touches the live policy.
  A draft policy only becomes a skill when finished, tested in
  sim, and deliberately deployed.

Wren decides WHAT, the policy decides HOW (Dec 8 report section 7).
A sim-trained skill is called exactly like any other skill and is
gated by the same two switches. Every sim-trained move passes every
Dec 7 safety layer. RL on the real body is NOT built.

Stdlib only. Never raises: bad input returns an ``ok: False``
dict, a missing sim library is a status, not an error.
"""

import json
import math
import shutil
import time
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent

try:
    from tools import body_learn as _learn
except Exception:  # pragma: no cover - importable in the tree
    _learn = None

# How many supervised real tries a probationary skill needs before
# it may run at normal caps (Dec 8 report / brief).
PROBATION_TRIES = 10
# Minimum success rate across those ten tries to graduate.
PROBATION_MIN_SUCCESS = 0.7


def _body_name(body):
    if isinstance(body, dict):
        return str(body.get("name") or "unnamed").strip() or "unnamed"
    return str(body or "unnamed").strip() or "unnamed"


def _body_dir(body, base=None):
    root = Path(base) if base else BASE
    return root / "self" / "body" / _body_name(body)


def _sim_dir(body, base=None):
    return _body_dir(body, base) / "sim"


def _load_json(path, default):
    try:
        if not Path(path).is_file():
            return default
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, type(default)) else default
    except Exception:
        return default


def _save_json(path, data):
    try:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(path)
        return True
    except Exception:
        return False


def _append_jsonl(path, row):
    try:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row) + "\n")
        return True
    except Exception:
        return False


def _load_jsonl(path):
    out = []
    try:
        if not Path(path).is_file():
            return out
        for line in Path(path).read_text(
                encoding="utf-8").splitlines():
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


def _switches(base=None, switches=None):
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


def _human_present():
    """Human present gate — via body_learn (which defers to Wave
    A's body_safety when it exists). Safe default: False."""
    if _learn is not None:
        try:
            return bool(_learn.human_present_gate())
        except Exception:
            return False
    return False


def _profile_for(body, base=None):
    """A profile dict: the dict itself, the file under ``base``,
    or Wave A's loader. ``{}`` when there is none."""
    if isinstance(body, dict):
        return body
    if _learn is not None:
        try:
            return _learn.load_profile(body, base) or {}
        except Exception:
            return {}
    path = _body_dir(body, base) / "profile.json"
    return _load_json(path, {})


def _all_joints(profile):
    """Every joint in the profile, whatever the body's shape:
    limbs, legs, and the head neck — any count, any shape
    (Bunny Dec 8: spider, wheels, arms, whatever). Returns a
    list of ``(group, joint_dict)``."""
    out = []
    for group_key in ("limbs", "legs"):
        for limb in profile.get(group_key) or []:
            group = limb.get("name") or group_key
            for joint in limb.get("joints") or []:
                out.append((group, joint))
    head = profile.get("head") or {}
    neck = head.get("neck") or {}
    for part, joint in neck.items():
        if isinstance(joint, dict) and joint.get("servo_id") is not None:
            entry = dict(joint)
            entry.setdefault("name", "neck_%s" % part)
            out.append(("head_neck", entry))
    return out


def _deg_range(joint):
    try:
        lo = float(joint.get("min_deg", -90))
    except Exception:
        lo = -90.0
    try:
        hi = float(joint.get("max_deg", 90))
    except Exception:
        hi = 90.0
    return lo, hi


# ------------------------------------------------------------------
# Sim availability — MuJoCo first, PyBullet as the first toy.
# ------------------------------------------------------------------

def sim_libraries():
    """Which sim libraries are installed in this Python.
    ``{"mujoco": bool, "pybullet": bool, "preferred": ...}``.
    MuJoCo is the recommended one; PyBullet is the first toy.
    Never raises."""
    mujoco = False
    pybullet = False
    try:
        import mujoco  # noqa: F401
        mujoco = True
    except Exception:
        mujoco = False
    try:
        import pybullet  # noqa: F401
        pybullet = True
    except Exception:
        pybullet = False
    if mujoco:
        preferred = "mujoco"
    elif pybullet:
        preferred = "pybullet"
    else:
        preferred = "not installed"
    return {"mujoco": mujoco, "pybullet": pybullet,
            "preferred": preferred}


# ------------------------------------------------------------------
# export_sim_model — profile -> MJCF + URDF
# ------------------------------------------------------------------

def _mjcf_text(profile):
    """MJCF (MuJoCo) model text built from the profile. One body
    per limb group, one joint per profile joint, limits straight
    from the profile — the profile is the source of truth, the
    sim file is a translation of it."""
    name = _body_name(profile)
    lines = ['<mujoco model="%s">' % name,
             '  <option timestep="0.002" gravity="0 0 -9.81"/>',
             '  <worldbody>',
             '    <geom name="floor" type="plane" size="5 5 0.1" '
             'material="floor"/>',
             '    <body name="base" pos="0 0 0.3">',
             '      <joint name="base_x" type="slide" axis="1 0 0" '
             'range="-5 5"/>',
             '      <joint name="base_y" type="slide" axis="0 1 0" '
             'range="-5 5"/>',
             '      <geom name="base_body" type="box" '
             'size="0.15 0.15 0.1" mass="2.0"/>']
    for group, joint in _all_joints(profile):
        jname = str(joint.get("name") or "joint")
        lo, hi = _deg_range(joint)
        lo_r = math.radians(lo)
        hi_r = math.radians(hi)
        lines.append(
            '      <body name="%s_%s" pos="0 0 0.1">'
            % (group, jname))
        lines.append(
            '        <joint name="%s" type="hinge" axis="0 0 1" '
            'range="%.4f %.4f"/>' % (jname, lo_r, hi_r))
        lines.append(
            '        <geom name="%s_link" type="capsule" '
            'size="0.03 0.12" mass="0.3"/>' % jname)
        lines.append('      </body>')
    lines.append('    </body>')
    lines.append('  </worldbody>')
    lines.append('  <actuator>')
    for _group, joint in _all_joints(profile):
        jname = str(joint.get("name") or "joint")
        lines.append('    <motor joint="%s" gear="1"/>' % jname)
    lines.append('  </actuator>')
    lines.append('</mujoco>')
    return "\n".join(lines) + "\n"


def _urdf_text(profile):
    """URDF model text built from the same profile (PyBullet
    loads URDF out of the box; MuJoCo reads URDF too). Same
    joints, same limits, same source of truth."""
    name = _body_name(profile)
    lines = ['<?xml version="1.0"?>',
             '<robot name="%s">' % name,
             '  <link name="base_link">',
             '    <inertial><mass value="2.0"/>'
             '<inertia ixx="0.01" ixy="0" ixz="0" iyy="0.01" '
             'iyz="0" izz="0.01"/></inertial>',
             '    <visual><geometry><box size="0.3 0.3 0.2"/>'
             '</geometry></visual>',
             '  </link>']
    parent = "base_link"
    for group, joint in _all_joints(profile):
        jname = str(joint.get("name") or "joint")
        lo, hi = _deg_range(joint)
        link = "%s_%s_link" % (group, jname)
        lines.append('  <link name="%s">' % link)
        lines.append('    <inertial><mass value="0.3"/>'
                     '<inertia ixx="0.001" ixy="0" ixz="0" '
                     'iyy="0.001" iyz="0" izz="0.001"/></inertial>')
        lines.append('    <visual><geometry><capsule radius="0.03" '
                     'length="0.12"/></geometry></visual>')
        lines.append('  </link>')
        lines.append('  <joint name="%s" type="revolute">' % jname)
        lines.append('    <parent link="%s"/>' % parent)
        lines.append('    <child link="%s"/>' % link)
        lines.append('    <origin xyz="0 0 0.1" rpy="0 0 0"/>')
        lines.append('    <axis xyz="0 0 1"/>')
        lines.append('    <limit lower="%.4f" upper="%.4f" '
                     'effort="5" velocity="1"/>'
                     % (math.radians(lo), math.radians(hi)))
        lines.append('  </joint>')
        parent = link
    lines.append('</robot>')
    return "\n".join(lines) + "\n"


def export_sim_model(profile, base=None):
    """Export the profile as sim model files under
    ``self/body/<name>/sim/``: MJCF (MuJoCo first) and URDF
    (PyBullet-loadable). Both are validated as well-formed XML
    before they are written. The export works whether or not a
    sim library is installed — the files are just text; the
    *status* says whether a simulator is actually here to run
    them. Returns the MJCF path. Never raises."""
    try:
        prof = _profile_for(profile, base)
        name = _body_name(prof)
        folder = _sim_dir(name, base)
        folder.mkdir(parents=True, exist_ok=True)
        mjcf = _mjcf_text(prof)
        urdf = _urdf_text(prof)
        # Validate before writing: malformed XML is a bug, not a
        # model.
        ET.fromstring(mjcf)
        ET.fromstring(urdf)
        mjcf_path = folder / ("%s.xml" % name)
        urdf_path = folder / ("%s.urdf" % name)
        mjcf_path.write_text(mjcf, encoding="utf-8")
        urdf_path.write_text(urdf, encoding="utf-8")
        libs = sim_libraries()
        manifest = {
            "body": name,
            "format": "mjcf+urdf",
            "mjcf_file": mjcf_path.name,
            "urdf_file": urdf_path.name,
            "simulator": libs["preferred"],
            "sim_installed": libs["preferred"] != "not installed",
            "mujoco_installed": libs["mujoco"],
            "pybullet_installed": libs["pybullet"],
            "joints": len(_all_joints(prof)),
            "generated_at": time.time(),
            "source": "profile",
        }
        _save_json(folder / "model.json", manifest)
        return mjcf_path
    except Exception as exc:
        # Never crash the caller: report the failure as a path
        # that does not exist plus a marker file.
        try:
            folder = _sim_dir(_body_name(profile), base)
            folder.mkdir(parents=True, exist_ok=True)
            _save_json(folder / "export_error.json",
                       {"ok": False, "error": str(exc),
                        "at": time.time()})
        except Exception:
            pass
        return _sim_dir(_body_name(profile), base) / (
            "%s.xml" % _body_name(profile))


# ------------------------------------------------------------------
# Policies — register, deploy (probationary), supervised tries
# ------------------------------------------------------------------

def _skill_dir(body, skill_name, base=None):
    safe = "".join(c for c in str(skill_name).strip()
                   if c.isalnum() or c in ("-", "_", " "))
    safe = safe.strip().replace(" ", "_") or "skill"
    return (_body_dir(body, base) / "learned" / "skills" / safe)


def _skill_meta(body, skill_name, base=None):
    return _load_json(_skill_dir(body, skill_name, base)
                      / "skill.json", {})


def register_policy(body, skill_name, policy_path, trained_in,
                    base=None, training_log=None):
    """Register a sim-trained policy as a named skill. The policy
    file (a few MB at most) is copied into
    ``learned/skills/<skill-name>/`` with its training log and a
    ``skill.json`` record — so the backup carries the skill, the
    log, and (via the episode log) the data it can be re-trained
    from. Status starts as ``registered`` — registration is not
    deployment. Returns ``{"ok": True, ...}`` or
    ``{"ok": False, "reason": ...}``. Never raises."""
    try:
        if not (skill_name or "").strip():
            return {"ok": False,
                    "reason": "a skill needs a name"}
        src = Path(policy_path) if policy_path else None
        if src is None or not src.is_file():
            return {"ok": False, "reason":
                    "policy file not found: %s" % policy_path}
        folder = _skill_dir(body, skill_name, base)
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / ("policy%s" % src.suffix)
        shutil.copyfile(src, dest)
        if training_log is not None:
            log_path = folder / "training_log.json"
            if isinstance(training_log, dict):
                _save_json(log_path, training_log)
            else:
                log_path.with_suffix(".md").write_text(
                    str(training_log), encoding="utf-8")
        meta = {"name": str(skill_name).strip(),
                "body": _body_name(body),
                "source": "sim",
                "trained_in": trained_in,
                "status": "registered",
                "policy_file": dest.name,
                "registered_at": time.time(),
                "training_log": (training_log if isinstance(
                    training_log, dict) else None)}
        _save_json(folder / "skill.json", meta)
        return {"ok": True, "skill": str(skill_name).strip(),
                "status": "registered", "policy_file": str(dest),
                "trained_in": trained_in}
    except Exception as exc:
        return {"ok": False,
                "reason": "could not register policy: %s" % exc}


def deploy_policy(body, skill_name, base=None, switches=None):
    """Deploy a registered sim-trained policy — PROBATIONARY.
    Gates, all of which must pass:

    - ``body_control`` ON (the body must be allowed to move at
      all), ``body_learning`` ON (practising/learning), a human
      present and watching.
    - The skill must exist and be registered.

    A probationary skill runs supervised, at learning-mode caps
    (half speed/force — the sim never raises a limit), and needs
    ten supervised real tries before normal caps. Returns
    ``{"ok": True, "status": "probationary", "caps": {...},
    "supervised_tries_required": 10, ...}`` or
    ``{"ok": False, "reason": ...}``. Never raises."""
    try:
        sw = _switches(base, switches)
        if not sw.get("body_control"):
            return {"ok": False, "reason":
                    "body_control is OFF — the body cannot move "
                    "at all"}
        if not sw.get("body_learning"):
            return {"ok": False, "reason":
                    "body_learning is OFF — a sim-trained skill "
                    "cannot be deployed or practised"}
        if not _human_present():
            return {"ok": False, "reason":
                    "no human present and watching — deployment "
                    "needs supervision"}
        meta = _skill_meta(body, skill_name, base)
        if not meta:
            return {"ok": False, "reason":
                    "no such skill registered: %s" % skill_name}
        if meta.get("status") == "disabled":
            return {"ok": False, "reason":
                    "skill %s is disabled (failed before — see "
                    "the episode log); fix the sim first"
                    % skill_name}
        profile = _profile_for(body, base)
        caps = None
        if _learn is not None:
            try:
                caps = _learn.learning_caps(profile)
            except Exception:
                caps = None
        if not caps:
            safety = (profile or {}).get("safety") or {}
            caps = {"max_tool_speed_mm_s":
                    float(safety.get("max_tool_speed_mm_s", 100)) / 2,
                    "max_grip_force_n":
                    float(safety.get("max_grip_force_n", 5)) / 2,
                    "max_joint_step_deg":
                    float(safety.get("max_joint_step_deg", 15)) / 2}
        meta["status"] = "probationary"
        meta["deployed_at"] = time.time()
        meta["caps"] = caps
        meta["supervised_tries_required"] = PROBATION_TRIES
        meta["supervised_tries_done"] = 0
        meta["supervised_successes"] = 0
        folder = _skill_dir(body, skill_name, base)
        _save_json(folder / "skill.json", meta)
        _save_json(folder / "deploy.json", {
            "status": "probationary", "caps": caps,
            "supervised_tries_required": PROBATION_TRIES,
            "supervised_tries_done": 0,
            "deployed_at": time.time()})
        return {"ok": True, "skill": str(skill_name),
                "status": "probationary", "caps": caps,
                "supervised_tries_required": PROBATION_TRIES,
                "supervised_tries_done": 0,
                "note": "supervised, half speed/force — ten "
                "supervised real tries before normal caps"}
    except Exception as exc:
        return {"ok": False,
                "reason": "could not deploy policy: %s" % exc}


def record_supervised_try(body, skill_name, success, base=None,
                          miss_mm=None, switches=None):
    """Record one supervised real try of a probationary skill.
    The try is also an episode in the learning log (the failure
    becomes data either way). After ten tries, a skill with at
    least 70% success graduates to ``active`` (normal caps); a
    skill below that stays probationary and is flagged for
    review — it does not graduate on a bad record. Returns the
    updated deployment record, or ``{"ok": False, ...}``.
    Never raises."""
    try:
        meta = _skill_meta(body, skill_name, base)
        if not meta:
            return {"ok": False, "reason":
                    "no such skill registered: %s" % skill_name}
        if meta.get("status") not in ("probationary", "active"):
            return {"ok": False, "reason":
                    "skill %s is %s — it cannot take supervised "
                    "tries" % (skill_name, meta.get("status"))}
        done = int(meta.get("supervised_tries_done") or 0) + 1
        wins = int(meta.get("supervised_successes") or 0) \
            + (1 if success else 0)
        meta["supervised_tries_done"] = done
        meta["supervised_successes"] = wins
        episode = {"skill": str(skill_name), "success": bool(success),
                   "source": "sim-probation",
                   "supervised_try": done}
        if miss_mm is not None:
            try:
                episode["miss_mm"] = float(miss_mm)
            except Exception:
                pass
        if _learn is not None:
            try:
                _learn.record_episode(body, episode, base=base,
                                      switches=switches)
            except Exception:
                pass
        if done >= PROBATION_TRIES:
            rate = wins / done
            if rate >= PROBATION_MIN_SUCCESS:
                meta["status"] = "active"
                meta["graduated_at"] = time.time()
            else:
                meta["review_needed"] = True
        folder = _skill_dir(body, skill_name, base)
        _save_json(folder / "skill.json", meta)
        _save_json(folder / "deploy.json", {
            "status": meta.get("status"),
            "caps": meta.get("caps"),
            "supervised_tries_required": PROBATION_TRIES,
            "supervised_tries_done": done,
            "supervised_successes": wins,
            "success_rate": round(wins / done, 2) if done else 0.0,
            "review_needed": bool(meta.get("review_needed"))})
        return {"ok": True, "skill": str(skill_name),
                "status": meta.get("status"),
                "supervised_tries_done": done,
                "supervised_successes": wins,
                "success_rate": round(wins / done, 2) if done else 0.0,
                "review_needed": bool(meta.get("review_needed"))}
    except Exception as exc:
        return {"ok": False, "reason": "could not record "
                "supervised try: %s" % exc}


# ------------------------------------------------------------------
# Sim status, corrections, fallback
# ------------------------------------------------------------------

def sim_status(body, base=None):
    """Is sim set up, is it healthy, last training run, gap
    estimate. ``{"sim": "mujoco"|"pybullet"|"not installed",
    "model_exported": bool, "healthy": bool,
    "last_training_run": {...}|None, "gap_estimate_mm": ...,
    "fallback_active": bool}``. Never raises."""
    try:
        libs = sim_libraries()
        folder = _sim_dir(body, base)
        manifest = _load_json(folder / "model.json", {})
        model_exported = bool(manifest) and (
            folder / manifest.get("mjcf_file", "")).is_file()
        fallback = _load_json(folder / "fallback.json", {})
        corrections = _load_jsonl(folder / "corrections.jsonl")
        gap = None
        if corrections:
            diffs = []
            for row in corrections:
                val = row.get("mean_abs_diff_mm")
                if isinstance(val, (int, float)):
                    diffs.append(float(val))
            if diffs:
                gap = round(sum(diffs) / len(diffs), 1)
        # Last training run: newest training log among skills.
        last_run = None
        if _learn is not None:
            try:
                for skill in _learn.skills(body, base):
                    meta = _skill_meta(body, skill["name"], base)
                    log = meta.get("training_log")
                    if isinstance(log, dict) and log:
                        stamp = log.get("finished_at") or log.get(
                            "at") or 0
                        if last_run is None or stamp > (
                                last_run.get("finished_at") or 0):
                            last_run = dict(log)
                            last_run.setdefault(
                                "skill", skill["name"])
            except Exception:
                last_run = None
        healthy = bool(model_exported) and not bool(
            fallback.get("active"))
        return {"sim": libs["preferred"],
                "mujoco_installed": libs["mujoco"],
                "pybullet_installed": libs["pybullet"],
                "model_exported": model_exported,
                "model_path": (str(folder / manifest.get(
                    "mjcf_file", "")) if model_exported else None),
                "healthy": healthy,
                "last_training_run": last_run,
                "gap_estimate_mm": gap,
                "corrections_logged": len(corrections),
                "fallback_active": bool(fallback.get("active"))}
    except Exception:
        return {"sim": "not installed", "mujoco_installed": False,
                "pybullet_installed": False, "model_exported": False,
                "model_path": None, "healthy": False,
                "last_training_run": None, "gap_estimate_mm": None,
                "corrections_logged": 0, "fallback_active": False}


def record_sim_correction(body, real_episode, sim_prediction,
                          base=None):
    """Real data -> sim correction log (system identification /
    Real2Sim2Real). Compares what the real body did with what
    the sim predicted, logs the difference, and updates the
    randomization ranges so the measured truth becomes the
    centre of the range — the next training round varies around
    what the body really does, not around a datasheet guess.
    Returns the correction entry. Never raises."""
    try:
        real = {}
        pred = {}
        if isinstance(real_episode, dict):
            raw = real_episode.get("observed") or {}
            real = raw.get("joints") if isinstance(raw, dict) \
                else raw if isinstance(raw, dict) else {}
            if not isinstance(real, dict):
                real = {}
        if isinstance(sim_prediction, dict):
            pred = sim_prediction.get("predicted_joints") or \
                sim_prediction.get("joints") or {}
            if not isinstance(pred, dict):
                pred = {}
        diffs = {}
        for name, real_val in real.items():
            try:
                r = float(real_val)
                p = float(pred.get(name, r))
                diffs[str(name)] = round(r - p, 3)
            except Exception:
                continue
        mean_abs = (round(sum(abs(v) for v in diffs.values())
                          / len(diffs), 3) if diffs else 0.0)
        entry = {"at": time.time(), "body": _body_name(body),
                 "skill": (real_episode or {}).get("skill"),
                 "diff_deg": diffs, "mean_abs_diff_mm": mean_abs,
                 "note": "measured truth becomes the centre of "
                 "the randomization range"}
        _append_jsonl(_sim_dir(body, base) / "corrections.jsonl",
                      entry)
        # System identification: measured values centre the range.
        sysid = _load_json(_sim_dir(body, base)
                           / "system_id.json", {})
        measured = sysid.get("measured") or {}
        for name, real_val in real.items():
            try:
                measured[str(name)] = float(real_val)
            except Exception:
                continue
        sysid["measured"] = measured
        sysid["updated_at"] = time.time()
        sysid["corrections"] = sysid.get("corrections", 0) + 1
        _save_json(_sim_dir(body, base) / "system_id.json", sysid)
        # Randomization ranges centred on the measured truth.
        ranges = {}
        for name, val in measured.items():
            ranges[name] = {"centre": val, "spread_deg": 5.0}
        _save_json(_sim_dir(body, base) / "randomization.json",
                   {"ranges": ranges, "updated_at": time.time()})
        return {"ok": True, "correction": entry,
                "mean_abs_diff_mm": mean_abs}
    except Exception as exc:
        return {"ok": False,
                "reason": "could not record sim correction: %s"
                % exc}


def fallback_to_profile(body, skill_name=None, base=None,
                        reason=""):
    """Sim unavailable, broken, or wrong -> profile control only.
    A failing skill is switched off (status ``disabled``) and the
    failure becomes data in the episode log — the sim is fixed
    from it, and the skill tries again only after re-training
    and a deliberate re-deployment. Returns
    ``{"ok": True, "fallback": "profile", ...}``. Never raises."""
    try:
        detail = reason or ("sim unavailable, broken, or wrong — "
                            "using profile control only")
        folder = _sim_dir(body, base)
        _save_json(folder / "fallback.json", {
            "active": True, "at": time.time(),
            "skill": skill_name, "reason": detail})
        result = {"ok": True, "fallback": "profile",
                  "skill": skill_name, "reason": detail}
        if skill_name:
            meta = _skill_meta(body, skill_name, base)
            if meta:
                meta["status"] = "disabled"
                meta["disabled_at"] = time.time()
                meta["disabled_reason"] = detail
                _save_json(_skill_dir(body, skill_name, base)
                           / "skill.json", meta)
                result["skill_disabled"] = True
            if _learn is not None:
                try:
                    _learn.record_episode(
                        body, {"skill": str(skill_name),
                               "success": False,
                               "source": "sim-fallback",
                               "note": detail}, base=base)
                except Exception:
                    pass
        return result
    except Exception as exc:
        return {"ok": False, "fallback": "profile",
                "reason": "fallback failed: %s" % exc}


def clear_fallback(body, base=None):
    """The sim is fixed and verified — clear the fallback flag so
    sim skills can be deployed again (deliberately, one at a
    time). Returns ``{"ok": True}``. Never raises."""
    try:
        _save_json(_sim_dir(body, base) / "fallback.json",
                   {"active": False, "cleared_at": time.time()})
        return {"ok": True}
    except Exception as exc:
        return {"ok": False, "reason": str(exc)}


# ------------------------------------------------------------------
# Downtime training — a job record, not a training run.
# ------------------------------------------------------------------

def downtime_training_job(body, skill_name=None, base=None,
                          notes=None):
    """Create a downtime training job record (lowest priority).
    Training never blocks the body, never touches the live
    policy: the job trains a *draft* policy, and the draft only
    becomes a skill when it is finished, tested in sim, and
    deliberately deployed (``register_policy`` +
    ``deploy_policy``). No training runs in this build — this is
    the record the Kaggle GPU lane (V40.12) picks up. Returns
    the job record. Never raises."""
    try:
        job_id = "downtime-%s" % uuid.uuid4().hex[:8]
        record = {"id": job_id, "body": _body_name(body),
                  "skill": skill_name,
                  "status": "queued", "priority": "lowest",
                  "created_at": time.time(),
                  "notes": notes or ("downtime training: runs only "
                  "while the body rests; never blocks the body; "
                  "never touches the live policy — a draft policy "
                  "only becomes a skill when finished, tested in "
                  "sim, and deliberately deployed"),
                  "machine": "kaggle-gpu-lane",
                  "draft_policy": None}
        folder = _sim_dir(body, base) / "downtime_jobs"
        _save_json(folder / ("%s.json" % job_id), record)
        return {"ok": True, "job": record}
    except Exception as exc:
        return {"ok": False, "reason": "could not create "
                "downtime job: %s" % exc}
