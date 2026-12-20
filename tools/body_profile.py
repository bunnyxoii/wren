"""Body profiles (V40.11 — Robot Body, Wave A).

One JSON file per body, under ``self/body/<name>/profile.json``.
The profile is the body's manual AND its safety: what joints it
has, how to reach it, what it may never do. Wren reads the profile
and can move the body safely right away — no learning needed to
start. Learning (Wave D) only ever refines how well Wren moves
inside these limits; it never moves a limit.

Any shape: arms, legs, wheels, grippers, any count. A new kind of
sensor is just a new string in ``sensors`` — the profile format
is extensible, and ``profile_capabilities()`` never claims a sense
the profile does not list.

Remote bodies (Bunny, Dec 8): the same profile covers a robot
from toy to industrial. A remote body uses connection type
``"remote-tls"`` — encrypted (TLS) and authenticated, credentials
owner-only and NEVER stored plaintext in the profile: ``auth``
holds a reference (``token_ref``) or a file path (``cert_path``),
never the secret itself. A profile that embeds a plaintext
secret is invalid, and ``attach`` refuses an unencrypted or
unauthenticated remote link.

Profiles are versioned on change: the old file is kept under
``versions/`` (a real copy, never a hard link, never deleted) —
the same rule as Wren's backup.

Stdlib only. Never raises on read paths (load/list/validate);
``save_profile`` raises ``ValueError`` for an invalid profile,
because silently storing a bad safety file would be worse.
"""

import copy
import json
import math
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

from tools import safe_io

BASE = Path(__file__).resolve().parent.parent
BODY_DIR = BASE / "self" / "body"

FORMAT = "wren-body-profile"
FORMAT_VERSION = 1

# --- safety ceilings (report §7; ISO/TS 15066 guidance) -----------
# The hand moves at no more than 250 mm/s near a person; gentle
# tasks stay far slower (default 100 mm/s). Grip stays gentle
# (default 5 N). A profile asking for more than the ceiling is
# invalid — it is not a promise Wren can keep safely.
MAX_TOOL_SPEED_MM_S = 250
MAX_GRIP_FORCE_N = 50
MAX_JOINT_STEP_DEG = 90
MAX_JOINT_SPEED_DEG_S = 180

# --- defaults (report §2.3 / §4: slow and gentle) ------------------
DEFAULT_TOOL_SPEED_MM_S = 100
DEFAULT_GRIP_FORCE_N = 5
DEFAULT_JOINT_SPEED_DEG_S = 30
DEFAULT_JOINT_STEP_DEG = 15
DEFAULT_HEARTBEAT_HZ = 10
DEFAULT_WATCHDOG_MS = 300

# Connection types Wren knows how to attach over. A new transport
# is a new string here AND a ``_try_*`` in tools/body_link.py.
TRANSPORT_TYPES = frozenset({
    "wifi-mqtt", "bluetooth", "usb", "hotspot", "remote-tls",
    "opc-ua", "ros2",
})
# Local transports, in the order fallback tries them when the
# profile lists no fallback of its own. Remote is NEVER in this
# list: remote is explicit-only, never an automatic fallback
# (coordinator safety rule, Dec 8).
LOCAL_TRANSPORTS = ("wifi-mqtt", "bluetooth", "usb", "hotspot")

# Keys that must never hold a plaintext secret inside a profile.
# Credentials live in the secure store / a file the profile points
# at — never in the profile itself.
_SECRET_KEYS = frozenset({
    "token", "password", "secret", "private_key", "client_secret",
    "api_key", "access_token",
})

# Sensor types Wren knows by name. Extensible: a new type is just
# a new string — validation accepts any non-empty string.
KNOWN_SENSOR_TYPES = frozenset({
    "imu", "touch", "force", "proximity", "lidar", "depth",
    "temperature", "light", "battery", "humidity", "gas", "gps",
    "encoder", "bump", "cliff", "camera", "microphone",
})

_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _\-.]*$")


def _is_number(value):
    # Finite only (Round 2): NaN slips every comparison
    # (NaN <= 0 and NaN > ceiling are both False) and
    # infinity is not a limit — a profile carrying either
    # in a limit, a joint range, a home angle, or a
    # heartbeat/watchdog field is invalid, full stop.
    return (isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(value))


def _profile_dir(name):
    return BODY_DIR / name


def _check_name(name):
    """A profile name is one safe path segment — no traversal."""
    name = (name or "").strip()
    if not name or name in (".", ".."):
        return None
    if "/" in name or "\\" in name or not _NAME_RE.match(name):
        return None
    return name


def load_profile(name):
    """Read ``self/body/<name>/profile.json``. Raises
    FileNotFoundError when there is no such profile, ValueError
    when the file is not valid JSON."""
    safe = _check_name(name)
    if safe is None:
        raise ValueError("Not a valid body name: %r" % (name,))
    path = _profile_dir(safe) / "profile.json"
    if not path.is_file():
        raise FileNotFoundError("No body profile named %r" % (safe,))
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as e:
        raise ValueError("Profile %r is not valid JSON (%s)"
                         % (safe, e))
    if not isinstance(data, dict):
        raise ValueError("Profile %r is not a JSON object" % (safe,))
    return data


def list_profiles():
    """Names of the profiles on disk (dirs with a profile.json).
    Never raises — a missing dir reads as []."""
    try:
        if not BODY_DIR.is_dir():
            return []
        names = []
        for entry in sorted(BODY_DIR.iterdir()):
            if entry.is_dir() and (entry / "profile.json").is_file():
                names.append(entry.name)
        return names
    except Exception:
        return []


def save_profile(name, profile):
    """Write ``self/body/<name>/profile.json`` (creates dirs).
    The previous version, when one exists and differs, is kept
    as a real copy under ``versions/`` — never hard-deleted.
    Raises ValueError when the profile is invalid. Returns the
    path written."""
    safe = _check_name(name)
    if safe is None:
        raise ValueError("Not a valid body name: %r" % (name,))
    errors = validate_profile(profile)
    if errors:
        raise ValueError("Invalid body profile: " + "; ".join(errors))
    directory = _profile_dir(safe)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "profile.json"
    if path.is_file():
        try:
            old_text = path.read_text(encoding="utf-8")
            old_data = json.loads(old_text)
            # Compare as data, not bytes: the writer's formatting
            # is not the profile's content.
            if old_data != profile:
                versions = directory / "versions"
                versions.mkdir(parents=True, exist_ok=True)
                stamp = datetime.now(timezone.utc).strftime(
                    "%Y%m%d-%H%M%S")
                archived = versions / ("profile-%s.json" % stamp)
                # A real copy, not a link — the old version must
                # survive whatever happens to the live file.
                shutil.copy2(path, archived)
        except Exception:
            # Versioning is best-effort; a failed archive must
            # never block saving the new profile.
            pass
    safe_io.atomic_write_json(path, profile)
    return path


def _all_joints(profile):
    """Every joint in the profile, as (limb_or_leg_name, joint)
    pairs, from ``limbs`` and ``legs`` alike."""
    out = []
    for section in ("limbs", "legs"):
        for limb in profile.get(section) or []:
            if not isinstance(limb, dict):
                continue
            for joint in limb.get("joints") or []:
                if isinstance(joint, dict):
                    out.append((limb.get("name") or "?", joint))
    return out


def _validate_connection(connection, errors):
    if not isinstance(connection, dict):
        errors.append("connection must be an object")
        return
    ctype = connection.get("type")
    if not ctype or not isinstance(ctype, str):
        errors.append("connection.type is required")
        return
    if ctype not in TRANSPORT_TYPES:
        errors.append("connection.type %r is not a transport Wren "
                      "knows (wifi-mqtt, bluetooth, usb, hotspot, "
                      "remote-tls, opc-ua, ros2)" % (ctype,))
        return
    if ctype in ("wifi-mqtt", "remote-tls", "opc-ua") \
            and not connection.get("host"):
        errors.append("connection.host is required for %s" % ctype)
    port = connection.get("port")
    if port is not None and (not isinstance(port, int)
                             or isinstance(port, bool)
                             or port <= 0 or port > 65535):
        errors.append("connection.port must be a port number")
    hz = connection.get("heartbeat_hz")
    if hz is not None and (not _is_number(hz) or hz <= 0):
        errors.append("connection.heartbeat_hz must be above 0")
    watchdog = connection.get("watchdog_ms")
    if watchdog is not None and (not _is_number(watchdog)
                                 or watchdog <= 0):
        errors.append("connection.watchdog_ms must be above 0")
    fallback = connection.get("fallback")
    if fallback is not None:
        if not isinstance(fallback, list):
            errors.append("connection.fallback must be a list")
        else:
            for item in fallback:
                if item not in TRANSPORT_TYPES:
                    errors.append("connection.fallback has unknown "
                                  "transport %r" % (item,))
    if ctype == "remote-tls":
        ok, reason = check_remote_connection(connection)
        if not ok:
            errors.append(reason)
    if ctype == "opc-ua":
        ok, reason = check_opcua_connection(connection)
        if not ok:
            errors.append(reason)
        for key in ("nodes", "sensor_nodes"):
            mapping = connection.get(key)
            if mapping is not None:
                if not isinstance(mapping, dict):
                    errors.append("connection.%s must be an object "
                                  "mapping names to node IDs" % key)
                else:
                    for name, node_id in mapping.items():
                        if not isinstance(name, str) \
                                or not isinstance(node_id, str) \
                                or not node_id:
                            errors.append(
                                "connection.%s must map names to "
                                "node ID strings" % key)
                            break
    if ctype == "ros2":
        ok, reason = check_ros2_connection(connection)
        if not ok:
            errors.append(reason)
    # Latency fields, when present, must be sane numbers.
    for key in ("max_latency_ms", "confirm_timeout_ms"):
        value = connection.get(key)
        if value is not None and (not _is_number(value) or value <= 0):
            errors.append("connection.%s must be above 0" % key)


def check_remote_connection(connection):
    """Is this remote connection encrypted AND authenticated?
    Returns (True, "") or (False, plain reason). A remote link
    must be TLS with client auth by token reference or
    certificate — never plaintext, never anonymous. The auth
    block holds a REFERENCE (``token_ref`` / ``cert_path``),
    never the secret itself."""
    try:
        connection = connection or {}
        if connection.get("type") != "remote-tls":
            return True, ""
        if connection.get("tls") is not True:
            return False, ("Remote link must be encrypted (TLS) — "
                           "connection.tls must be true; Wren never "
                           "attaches to a remote body over an "
                           "unencrypted link.")
        auth = connection.get("auth")
        if not isinstance(auth, dict):
            return False, ("Remote link must be authenticated — "
                           "connection.auth is required (token or "
                           "certificate); Wren never attaches to a "
                           "remote body without auth.")
        for key in auth:
            if key.lower() in _SECRET_KEYS:
                return False, ("Credentials are never stored "
                               "plaintext in the profile — %r holds "
                               "a secret; use token_ref or cert_path "
                               "instead." % (key,))
        method = auth.get("method")
        if method == "token":
            if not auth.get("token_ref"):
                return False, ("Remote token auth needs "
                               "auth.token_ref — a reference to the "
                               "secure store, not the token itself.")
        elif method == "certificate":
            if not auth.get("cert_path"):
                return False, ("Remote certificate auth needs "
                               "auth.cert_path — the path to the "
                               "client certificate.")
        else:
            return False, ("Remote auth.method must be \"token\" or "
                           "\"certificate\", not %r." % (method,))
        return True, ""
    except Exception:
        return False, ("Remote connection could not be checked — "
                       "refusing to attach.")


def check_opcua_connection(connection):
    """Is this OPC UA connection encrypted AND authenticated?
    Returns (True, "") or (False, plain reason). Same rules as
    remote-tls: TLS with client auth by username (reference) or
    certificate — never plaintext, never anonymous. The auth
    block holds REFERENCES (``username_ref`` / ``password_ref``)
    or certificate PATHS, never the secrets themselves."""
    try:
        connection = connection or {}
        if connection.get("type") != "opc-ua":
            return True, ""
        if connection.get("tls") is not True:
            return False, ("OPC UA link must be encrypted (TLS) — "
                           "connection.tls must be true; Wren never "
                           "attaches to a remote body over an "
                           "unencrypted link.")
        auth = connection.get("auth")
        if not isinstance(auth, dict):
            return False, ("OPC UA link must be authenticated — "
                           "connection.auth is required (username or "
                           "certificate); Wren never attaches to a "
                           "remote body without auth.")
        for key in auth:
            if key.lower() in _SECRET_KEYS:
                return False, ("Credentials are never stored "
                               "plaintext in the profile — %r holds "
                               "a secret; use username_ref / "
                               "password_ref or cert_path instead."
                               % (key,))
        method = auth.get("method")
        if method == "username":
            if not auth.get("username_ref"):
                return False, ("OPC UA username auth needs "
                               "auth.username_ref — a reference to "
                               "the secure store, not the username "
                               "itself.")
            if not auth.get("password_ref"):
                return False, ("OPC UA username auth needs "
                               "auth.password_ref — a reference to "
                               "the secure store, not the password "
                               "itself.")
        elif method == "certificate":
            if not auth.get("cert_path"):
                return False, ("OPC UA certificate auth needs "
                               "auth.cert_path — the path to the "
                               "client certificate.")
            if not auth.get("key_path"):
                return False, ("OPC UA certificate auth needs "
                               "auth.key_path — the path to the "
                               "client key.")
        else:
            return False, ("OPC UA auth.method must be \"username\" "
                           "or \"certificate\", not %r." % (method,))
        return True, ""
    except Exception:
        return False, ("OPC UA connection could not be checked — "
                       "refusing to attach.")


def check_ros2_connection(connection):
    """Is this ROS2 connection sane? Returns (True, "") or
    (False, plain reason). ROS2 uses DDS discovery (no host or
    port, no TLS in the profile) — the checks are the domain ID
    and the topic namespace, plus the no-secrets rule. Security
    (SROS2 / DDS-Security) is a deployment choice: the ROS2
    environment enforces it, and the transport refuses to run
    when its environment cannot be loaded."""
    try:
        connection = connection or {}
        if connection.get("type") != "ros2":
            return True, ""
        domain = connection.get("ros_domain_id")
        if domain is not None and (not isinstance(domain, int)
                                   or isinstance(domain, bool)
                                   or domain < 0 or domain > 232):
            return False, ("ROS2 ros_domain_id must be an integer "
                           "from 0 to 232.")
        namespace = connection.get("namespace")
        if namespace is not None and (not isinstance(namespace, str)
                                      or not namespace.startswith("/")):
            return False, ("ROS2 namespace must be an absolute path "
                           "(starting with '/').")
        for key in ("nodes", "topics"):
            mapping = connection.get(key)
            if mapping is not None and not isinstance(mapping, dict):
                return False, ("ROS2 connection.%s must be an object "
                               "mapping names to topics." % key)
        return True, ""
    except Exception:
        return False, ("ROS2 connection could not be checked — "
                       "refusing to attach.")


def validate_profile(profile):
    """Error strings for everything wrong with a profile; []
    means valid. Never raises — a non-dict reads as errors."""
    errors = []
    if not isinstance(profile, dict):
        return ["profile must be a JSON object"]
    if profile.get("format") != FORMAT:
        errors.append("format must be %r" % FORMAT)
    version = profile.get("version")
    if (not isinstance(version, int) or isinstance(version, bool)
            or version < 1):
        errors.append("version must be an integer of 1 or more")
    name = profile.get("name")
    if not name or not isinstance(name, str):
        errors.append("name is required")
    elif not _check_name(name):
        errors.append("name %r is not a safe profile name" % (name,))
    kind = profile.get("kind")
    if not kind or not isinstance(kind, str):
        errors.append("kind is required (e.g. single-arm, "
                      "wheeled-dual-arm, custom)")
    _validate_connection(profile.get("connection"), errors)
    # --- joints: at least one, every one sane --------------------
    joints = _all_joints(profile)
    if not joints:
        errors.append("the body needs at least one joint (in limbs "
                      "or legs) — Wren cannot move a body it does "
                      "not know the joints of")
    seen_servos = {}
    for limb_name, joint in joints:
        jname = joint.get("name")
        if not jname or not isinstance(jname, str):
            errors.append("every joint needs a name")
            continue
        servo = joint.get("servo_id")
        if (not isinstance(servo, int) or isinstance(servo, bool)):
            errors.append("joint %r needs an integer servo_id"
                          % (jname,))
        elif servo in seen_servos:
            errors.append("servo_id %d is used by both %r and %r"
                          % (servo, seen_servos[servo], jname))
        else:
            seen_servos[servo] = jname
        lo = joint.get("min_deg")
        hi = joint.get("max_deg")
        if not _is_number(lo) or not _is_number(hi):
            errors.append("joint %r needs min_deg and max_deg"
                          % (jname,))
        elif lo >= hi:
            errors.append("joint %r: min_deg must be below max_deg"
                          % (jname,))
        else:
            home = joint.get("home_deg", 0)
            if not _is_number(home) or home < lo or home > hi:
                errors.append("joint %r: home_deg must sit inside "
                              "its range" % (jname,))
        speed = joint.get("max_speed_deg_s")
        if speed is not None and (not _is_number(speed) or speed <= 0
                                  or speed > MAX_JOINT_SPEED_DEG_S):
            errors.append("joint %r: max_speed_deg_s must be above "
                          "0 and no more than %d"
                          % (jname, MAX_JOINT_SPEED_DEG_S))
    # --- grippers --------------------------------------------------
    for section in ("limbs", "legs"):
        for limb in profile.get(section) or []:
            if not isinstance(limb, dict):
                continue
            gripper = limb.get("gripper")
            if gripper is None:
                continue
            if not isinstance(gripper, dict):
                errors.append("gripper on %r must be an object"
                              % (limb.get("name"),))
                continue
            force = gripper.get("max_force_n")
            if force is not None and (not _is_number(force)
                                      or force <= 0
                                      or force > MAX_GRIP_FORCE_N):
                errors.append("gripper on %r: max_force_n must be "
                              "above 0 and no more than %d N"
                              % (limb.get("name"), MAX_GRIP_FORCE_N))
    # --- safety: required, and inside the ceilings ----------------
    safety = profile.get("safety")
    if not isinstance(safety, dict):
        errors.append("safety is required (limits are never "
                      "optional)")
    else:
        tool_speed = safety.get("max_tool_speed_mm_s")
        if not _is_number(tool_speed) or tool_speed <= 0:
            errors.append("safety.max_tool_speed_mm_s is required "
                          "and must be above 0")
        elif tool_speed > MAX_TOOL_SPEED_MM_S:
            errors.append("safety.max_tool_speed_mm_s must be no "
                          "more than %d mm/s near a person"
                          % MAX_TOOL_SPEED_MM_S)
        grip = safety.get("max_grip_force_n")
        if not _is_number(grip) or grip <= 0:
            errors.append("safety.max_grip_force_n is required and "
                          "must be above 0")
        elif grip > MAX_GRIP_FORCE_N:
            errors.append("safety.max_grip_force_n must be no more "
                          "than %d N" % MAX_GRIP_FORCE_N)
        step = safety.get("max_joint_step_deg")
        if not _is_number(step) or step <= 0:
            errors.append("safety.max_joint_step_deg is required "
                          "and must be above 0")
        elif step > MAX_JOINT_STEP_DEG:
            errors.append("safety.max_joint_step_deg must be no "
                          "more than %d" % MAX_JOINT_STEP_DEG)
        zones = safety.get("forbidden_zones")
        if zones is not None:
            if not isinstance(zones, list):
                errors.append("safety.forbidden_zones must be a list")
            else:
                for zone in zones:
                    if not isinstance(zone, dict) or not zone.get("name"):
                        errors.append("every forbidden zone needs a "
                                      "name")
        tilt = safety.get("max_tilt_deg")
        if tilt is not None and (not _is_number(tilt)
                                 or tilt <= 0 or tilt > 90):
            errors.append("safety.max_tilt_deg must be above 0 "
                          "and no more than 90")
        for zone in zones if isinstance(zones, list) else []:
            if isinstance(zone, dict) and zone.get("name"):
                zlo, zhi = zone.get("min_deg"), zone.get("max_deg")
                if (zlo is not None or zhi is not None) and (
                        not _is_number(zlo) or not _is_number(zhi)
                        or zlo >= zhi):
                    errors.append(
                        "forbidden zone %r needs min_deg below "
                        "max_deg" % zone.get("name"))
        present = safety.get("human_must_be_present")
        if present is not None and not isinstance(present, bool):
            errors.append("safety.human_must_be_present must be "
                          "true or false")
    # --- home: required --------------------------------------------
    home = profile.get("home")
    if not isinstance(home, dict):
        errors.append("home is required (where everything rests)")
    else:
        for section in ("limbs", "legs"):
            for limb in profile.get(section) or []:
                if not isinstance(limb, dict):
                    continue
                key = "%s_deg" % (limb.get("name"),)
                if key in home:
                    want = len(limb.get("joints") or [])
                    got = home.get(key)
                    if not isinstance(got, list) or len(got) != want:
                        errors.append("home.%s must list one angle "
                                      "per joint (%d)" % (key, want))
                    else:
                        for joint, angle in zip(
                                limb.get("joints") or [], got):
                            lo = joint.get("min_deg")
                            hi = joint.get("max_deg")
                            if not _is_number(angle) or (
                                    _is_number(lo)
                                    and _is_number(hi)
                                    and (angle < lo or angle > hi)):
                                errors.append(
                                    "home.%s angle %r for joint "
                                    "%r sits outside its range"
                                    % (key, angle,
                                       joint.get("name")))
    # --- locomotion --------------------------------------------------
    loco = profile.get("locomotion")
    if loco is not None:
        if not isinstance(loco, dict):
            errors.append("locomotion must be an object")
        else:
            speed = loco.get("max_speed_m_s")
            if speed is not None and (not _is_number(speed)
                                      or speed <= 0):
                errors.append("locomotion.max_speed_m_s must be "
                              "above 0")
            turn = loco.get("max_turn_deg_s")
            if turn is not None and (not _is_number(turn)
                                     or turn <= 0):
                errors.append("locomotion.max_turn_deg_s must be "
                              "above 0")
            can_move = loco.get("can_move")
            if can_move is not None and not isinstance(can_move, bool):
                errors.append("locomotion.can_move must be true or "
                              "false")
    # --- sensors / head ----------------------------------------------
    sensors = profile.get("sensors")
    if sensors is not None:
        if not isinstance(sensors, list):
            errors.append("sensors must be a list")
        else:
            for sensor in sensors:
                if not isinstance(sensor, dict) or not sensor.get("type"):
                    errors.append("every sensor needs a type")
    head = profile.get("head")
    if head is not None:
        if not isinstance(head, dict):
            errors.append("head must be an object")
        else:
            for key in ("cameras", "microphones", "speakers"):
                items = head.get(key)
                if items is not None and not isinstance(items, list):
                    errors.append("head.%s must be a list" % key)
    return errors


def minimal_profile(name, connection, limbs,
                    max_tool_speed_mm_s=DEFAULT_TOOL_SPEED_MM_S,
                    max_grip_force_n=DEFAULT_GRIP_FORCE_N,
                    home=None):
    """The six-field minimum (report §2.3): name, connection,
    joints, top hand speed, hardest grip, home position. Safe
    defaults for everything else — slow, gentle, human present,
    base does not move. ``limbs`` is the list of limb dicts
    (each with ``name`` and ``joints``); ``connection`` is a
    dict, or a transport-type string like ``"wifi-mqtt"``."""
    safe = _check_name(name)
    if safe is None:
        raise ValueError("Not a valid body name: %r" % (name,))
    if isinstance(connection, str):
        connection = {"type": connection}
    connection = copy.deepcopy(connection or {})
    connection.setdefault("heartbeat_hz", DEFAULT_HEARTBEAT_HZ)
    connection.setdefault("watchdog_ms", DEFAULT_WATCHDOG_MS)
    limbs = copy.deepcopy(limbs or [])
    norm_limbs = []
    for limb in limbs:
        limb = copy.deepcopy(limb) if isinstance(limb, dict) else {}
        joints = []
        for joint in limb.get("joints") or []:
            if not isinstance(joint, dict):
                continue
            joint = dict(joint)
            joint.setdefault("max_speed_deg_s",
                             DEFAULT_JOINT_SPEED_DEG_S)
            joint.setdefault("home_deg", 0)
            joints.append(joint)
        limb["joints"] = joints
        norm_limbs.append(limb)
    if home is None:
        home = {}
        for limb in norm_limbs:
            key = "%s_deg" % (limb.get("name"),)
            home[key] = [j.get("home_deg", 0)
                         for j in limb.get("joints") or []]
        if any("gripper" in limb for limb in norm_limbs):
            home["gripper"] = "open"
        home["base"] = "stopped"
    count = len(norm_limbs)
    kind = ("single-arm" if count == 1 else
            "dual-arm" if count == 2 else "custom")
    return {
        "format": FORMAT, "version": FORMAT_VERSION,
        "name": safe, "kind": kind,
        "notes": "Minimal profile — safe defaults; fill in more "
                 "as the body is learned.",
        "connection": connection,
        "limbs": norm_limbs,
        "sensors": [],
        "safety": {
            "max_tool_speed_mm_s": max_tool_speed_mm_s,
            "max_grip_force_n": max_grip_force_n,
            "max_joint_step_deg": DEFAULT_JOINT_STEP_DEG,
            "forbidden_zones": [],
            "human_must_be_present": True,
            "estop": "hardware-button",
        },
        "home": home,
        "learned": {
            "calibration_file": "learned/calibration.json",
            "dynamics_file": "learned/dynamics.json",
            "skills_dir": "learned/skills/",
            "notes_file": "learned/what-i-know.md",
        },
    }


# --- known bodies (report §2.4 / §8) -------------------------------

def _so101_arm(side, first_servo):
    """One SO-101 arm: 5 joints + a 1-DoF gripper, Feetech
    STS3215 bus servos (report §9)."""
    names = ["shoulder_pan", "shoulder_lift", "elbow",
             "wrist_flex", "wrist_roll"]
    ranges = [(-90, 90), (-90, 90), (0, 120), (-90, 90),
              (-180, 180)]
    homes = [0, 0, 90, 0, 0]
    speeds = [30, 30, 30, 45, 45]
    joints = []
    for i, (joint_name, (lo, hi), home_deg, speed) in enumerate(
            zip(names, ranges, homes, speeds)):
        joints.append({
            "name": joint_name, "servo_id": first_servo + i,
            "min_deg": lo, "max_deg": hi,
            "max_speed_deg_s": speed, "home_deg": home_deg,
        })
    return {
        "name": "%s_arm" % side, "kind": "arm", "joints": joints,
        "gripper": {"servo_id": first_servo + 5, "type": "1-dof",
                    "open_deg": 0, "closed_deg": 90,
                    "max_force_n": 5},
    }


def _safety(tool_speed=DEFAULT_TOOL_SPEED_MM_S,
            grip=DEFAULT_GRIP_FORCE_N):
    return {
        "max_tool_speed_mm_s": tool_speed,
        "max_grip_force_n": grip,
        "max_joint_step_deg": DEFAULT_JOINT_STEP_DEG,
        "forbidden_zones": [],
        "max_tilt_deg": 20,
        "human_must_be_present": True,
        "estop": "hardware-button",
    }


def _learned():
    return {
        "calibration_file": "learned/calibration.json",
        "dynamics_file": "learned/dynamics.json",
        "skills_dir": "learned/skills/",
        "notes_file": "learned/what-i-know.md",
    }


def _so101_profile():
    arm = _so101_arm("left", 1)
    return {
        "format": FORMAT, "version": FORMAT_VERSION,
        "name": "SO-101", "kind": "single-arm",
        "notes": "One SO-101 follower arm on a desk — six "
                 "Feetech STS3215 bus servos, five joints plus a "
                 "gripper. The prove-the-chain body (report §9).",
        "connection": {
            "type": "wifi-mqtt", "host": "192.168.1.50",
            "port": 1883,
            "command_topic": "wren/body/so-101/command",
            "status_topic": "wren/body/so-101/status",
            "heartbeat_hz": 10, "watchdog_ms": 300,
            "fallback": ["bluetooth", "usb"],
        },
        "limbs": [arm],
        "sensors": [
            {"type": "encoder", "where": "joints",
             "reports": "position"},
            {"type": "temperature", "where": "servos",
             "reports": "motor_temperature"},
        ],
        "safety": _safety(),
        "home": {"left_arm_deg": [0, 0, 90, 0, 0],
                 "gripper": "open", "base": "stopped"},
        "power": {"battery_wh": 0, "servo_voltage": 12,
                  "low_battery_percent": 20},
        "learned": _learned(),
    }


def _lekiwi_profile():
    arm = _so101_arm("left", 1)
    return {
        "format": FORMAT, "version": FORMAT_VERSION,
        "name": "LeKiwi", "kind": "wheeled-single-arm",
        "notes": "One SO-101 arm on a three-wheel omni base, Pi 5, "
                 "two cameras. The middle step between the desk "
                 "arm and XLeRobot (report §9).",
        "connection": {
            "type": "wifi-mqtt", "host": "192.168.1.51",
            "port": 1883,
            "command_topic": "wren/body/lekiwi/command",
            "status_topic": "wren/body/lekiwi/status",
            "heartbeat_hz": 10, "watchdog_ms": 300,
            "fallback": ["bluetooth", "usb"],
        },
        "locomotion": {"type": "wheels", "max_speed_m_s": 0.2,
                       "max_turn_deg_s": 30, "can_move": True},
        "limbs": [arm],
        "head": {
            "cameras": [
                {"type": "rgb", "where": "head",
                 "resolution": "640x480"},
                {"type": "rgb", "where": "base-front",
                 "resolution": "640x480"},
            ],
            "microphones": [{"type": "array", "where": "head"}],
            "speakers": [{"type": "speaker", "where": "torso"}],
        },
        "sensors": [
            {"type": "imu", "where": "torso", "reports": "tilt"},
            {"type": "encoder", "where": "joints",
             "reports": "position"},
            {"type": "encoder", "where": "wheels",
             "reports": "rotation"},
            {"type": "battery", "reports": "voltage_percent"},
            {"type": "bump", "where": "base",
             "reports": "contact"},
            {"type": "cliff", "where": "base",
             "reports": "drop"},
        ],
        "safety": _safety(),
        "home": {"left_arm_deg": [0, 0, 90, 0, 0],
                 "gripper": "open", "base": "stopped"},
        "power": {"battery_wh": 100, "servo_voltage": 12,
                  "low_battery_percent": 20},
        "learned": _learned(),
    }


def _xlerobot_profile():
    left = _so101_arm("left", 1)
    right = _so101_arm("right", 7)
    return {
        "format": FORMAT, "version": FORMAT_VERSION,
        "name": "XLeRobot", "kind": "wheeled-dual-arm",
        "notes": "Two SO-101 arms on a wheeled IKEA-cart base, "
                 "head camera, 300 Wh battery, Pi on the body. "
                 "17 STS3215 servos: arms 1-12, wheels 13-15, "
                 "neck 16-17 (report §9).",
        "connection": {
            "type": "wifi-mqtt", "host": "192.168.1.50",
            "port": 1883,
            "command_topic": "wren/body/xlerobot/command",
            "status_topic": "wren/body/xlerobot/status",
            "heartbeat_hz": 10, "watchdog_ms": 300,
            "fallback": ["bluetooth", "usb"],
        },
        "locomotion": {"type": "wheels", "max_speed_m_s": 0.2,
                       "max_turn_deg_s": 30, "can_move": True},
        "limbs": [left, right],
        "head": {
            "cameras": [{"type": "rgb", "where": "head",
                         "resolution": "640x480"}],
            "neck": {
                "pan": {"servo_id": 16, "min_deg": -90,
                        "max_deg": 90},
                "tilt": {"servo_id": 17, "min_deg": -30,
                         "max_deg": 30},
            },
            "microphones": [{"type": "array", "where": "head"}],
            "speakers": [{"type": "speaker", "where": "torso"}],
        },
        "sensors": [
            {"type": "imu", "where": "torso", "reports": "tilt"},
            {"type": "touch", "where": "left_palm",
             "reports": "contact"},
            {"type": "touch", "where": "right_palm",
             "reports": "contact"},
            {"type": "encoder", "where": "joints",
             "reports": "position"},
            {"type": "battery", "reports": "voltage_percent"},
        ],
        "actuators": [
            {"type": "light", "where": "torso"},
            {"type": "display", "where": "head"},
        ],
        "safety": _safety(),
        "home": {"left_arm_deg": [0, 0, 90, 0, 0],
                 "right_arm_deg": [0, 0, 90, 0, 0],
                 "gripper": "open", "base": "stopped"},
        "power": {"battery_wh": 300, "servo_voltage": 12,
                  "low_battery_percent": 20},
        "urdf_file": "xlerobot.urdf",
        "learned": _learned(),
    }


def _remote_arm_profile():
    """A generic industrial arm over a secure remote link
    (Bunny, Dec 8 — remote control, toy to industrial). Six
    joints + gripper, slow and gentle defaults: the same
    profile system covers it, and the equipment enforces its
    own limits locally. The host below is a documentation
    address (TEST-NET-1) — replace it with the real endpoint.
    Credentials live in the secure store, referenced by
    ``token_ref`` — never in this profile."""
    joints = []
    names = ["base", "shoulder", "elbow", "wrist_1", "wrist_2",
             "wrist_3"]
    ranges = [(-170, 170), (-120, 120), (-150, 150),
              (-180, 180), (-120, 120), (-180, 180)]
    for i, (joint_name, (lo, hi)) in enumerate(zip(names, ranges)):
        joints.append({
            "name": joint_name, "servo_id": i + 1,
            "min_deg": lo, "max_deg": hi,
            "max_speed_deg_s": 30, "home_deg": 0,
        })
    return {
        "format": FORMAT, "version": FORMAT_VERSION,
        "name": "Remote-Arm", "kind": "remote-industrial-arm",
        "notes": "Generic industrial arm over a secure remote "
                 "link (TLS + token auth). The arm's own "
                 "controller enforces its limits and stops itself "
                 "if the link drops; Wren sends skill commands "
                 "and waits for confirmation. Edit host/topics "
                 "for the real cell; the token stays in the "
                 "secure store.",
        "connection": {
            "type": "remote-tls", "host": "192.0.2.10",
            "port": 8883,
            "command_topic": "wren/body/remote-arm/command",
            "status_topic": "wren/body/remote-arm/status",
            "heartbeat_hz": 10, "watchdog_ms": 300,
            "max_latency_ms": 500, "confirm_timeout_ms": 2000,
            "tls": True,
            "auth": {"method": "token",
                     "token_ref": "secure-store:body/remote-arm/token"},
            "fallback": [],
        },
        "limbs": [{
            "name": "arm", "kind": "arm", "joints": joints,
            "gripper": {"servo_id": 7, "type": "2-dof",
                        "open_deg": 0, "closed_deg": 90,
                        "max_force_n": 5},
        }],
        "head": {
            "cameras": [{"type": "rgb", "where": "cell",
                         "resolution": "640x480"}],
        },
        "sensors": [
            {"type": "encoder", "where": "joints",
             "reports": "position"},
            {"type": "temperature", "where": "joints",
             "reports": "motor_temperature"},
            {"type": "force", "where": "wrist_3",
             "reports": "force_torque"},
            {"type": "proximity", "where": "cell",
             "reports": "distance"},
        ],
        "safety": {
            "max_tool_speed_mm_s": DEFAULT_TOOL_SPEED_MM_S,
            "max_grip_force_n": DEFAULT_GRIP_FORCE_N,
            "max_joint_step_deg": DEFAULT_JOINT_STEP_DEG,
            "forbidden_zones": [
                {"name": "guarded cell",
                 "rule": "never move while the cell gate is open "
                         "— the interlock stops the arm"},
            ],
            "human_must_be_present": True,
            "estop": "hardware-button",
        },
        "home": {"arm_deg": [0, 0, 0, 0, 0, 0],
                 "gripper": "open", "base": "stopped"},
        "power": {"battery_wh": 0, "servo_voltage": 24,
                  "low_battery_percent": 20},
        "learned": _learned(),
    }


KNOWN_BODIES = {
    "so-101": _so101_profile(),
    "lekiwi": _lekiwi_profile(),
    "xlerobot": _xlerobot_profile(),
    "remote-arm": _remote_arm_profile(),
}


def known_body_template(name):
    """A fresh deep copy of a known-body template, ready to
    edit and save. Raises KeyError for an unknown name."""
    return copy.deepcopy(KNOWN_BODIES[name])


# --- capabilities: the live CAN list for THIS body ------------------

def profile_capabilities(profile):
    """``{"senses": [...], "actions": [...]}`` — what THIS body
    can sense and do, from the profile alone. Never claims a
    sense the profile does not list: sensors come from
    ``sensors`` plus the head's cameras/microphones, merged.
    Never raises — a bad profile reads as empty lists."""
    senses = []
    actions = []
    try:
        profile = profile or {}
        for sensor in profile.get("sensors") or []:
            if isinstance(sensor, dict) and sensor.get("type"):
                if sensor["type"] not in senses:
                    senses.append(sensor["type"])
        head = profile.get("head") or {}
        if isinstance(head, dict):
            for camera in head.get("cameras") or []:
                if isinstance(camera, dict) and "camera" not in senses:
                    senses.append("camera")
            for mic in head.get("microphones") or []:
                if isinstance(mic, dict) and "microphone" not in senses:
                    senses.append("microphone")
        actions.append("go_home")
        actions.append("stop")
        for section in ("limbs", "legs"):
            for limb in profile.get(section) or []:
                if not isinstance(limb, dict):
                    continue
                name = limb.get("name") or "limb"
                kind = limb.get("kind") or ""
                if kind == "arm":
                    actions.append("move_%s" % name)
                    actions.append("move_arm")
                elif kind == "leg":
                    actions.append("move_%s" % name)
                    actions.append("walk")
                else:
                    actions.append("move_%s" % name)
                if isinstance(limb.get("gripper"), dict):
                    actions.append("grip_%s" % name)
                    actions.append("grip")
        loco = profile.get("locomotion") or {}
        if isinstance(loco, dict) and loco.get("can_move"):
            actions.append("drive")
            actions.append("turn")
        head = profile.get("head") or {}
        if isinstance(head, dict):
            if isinstance(head.get("neck"), dict):
                actions.append("look_around")
            if head.get("speakers"):
                actions.append("speak")
        for actuator in profile.get("actuators") or []:
            if not isinstance(actuator, dict):
                continue
            if actuator.get("type") == "light":
                actions.append("signal_with_light")
            elif actuator.get("type") == "display":
                actions.append("show_on_display")
        # Dedupe, keeping first-seen order.
        seen = set()
        uniq = []
        for action in actions:
            if action not in seen:
                seen.add(action)
                uniq.append(action)
        return {"senses": senses, "actions": uniq}
    except Exception:
        return {"senses": senses, "actions": actions}


def _live_switches(switches=None):
    """The switch dict to read: the one given, else the live
    file. A missing/unreadable file reads as all-off — the safe
    side. Never raises."""
    if isinstance(switches, dict):
        return switches
    try:
        from gui import switches_info
        states = switches_info.read_switches()
        return states if isinstance(states, dict) else {}
    except Exception:
        return {}


def capability_lines(profile, switches=None, simulated=None):
    """Plain CAN lines for the brain's prompt, for THIS body —
    only when the body_control switch is ON. OFF means the
    brain lists no body actions at all. Never raises."""
    try:
        states = _live_switches(switches)
        if not states.get("body_control"):
            return []
        caps = profile_capabilities(profile)
        name = (profile or {}).get("name") or "the body"
        lines = []
        if caps["senses"]:
            lines.append("I can sense through %s: %s."
                         % (name, ", ".join(caps["senses"])))
        if caps["actions"]:
            lines.append("I can move %s: %s."
                         % (name, ", ".join(caps["actions"])))
        # Simulated vs real, plainly: a fake link's movement is
        # pretend and must never be claimed as a real body.
        if simulated is None:
            simulated = bool((profile or {}).get("_simulated"))
        if simulated:
            lines.append("This is the SIMULATED body — movements "
                         "are pretend, no real body moves.")
        elif caps["actions"] or caps["senses"]:
            lines.append("This is a real attached body.")
        return lines
    except Exception:
        return []
