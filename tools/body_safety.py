"""Body safety (V40.11 — Robot Body, Wave A).

The profile is safety; learning is finesse. Every command —
learned or not, local or remote — passes through
``enforce_limits`` before the body moves, and the body's own
firmware enforces the same envelope again. Learning never
raises a limit; only the owner changes one, deliberately, in
the profile.

Layers (report §7):
- motion envelope: speed, grip, single-step size, forbidden
  zones, joint ranges;
- software e-stop: latches stopped until a HUMAN clears it;
- heartbeat watchdog: no status for 300 ms means the link is
  dead and the body is assumed stopped (enforced in
  tools/body_link.py);
- the equipment's own safety: Wren NEVER overrides an e-stop,
  an interlock, a guard, or a watchdog — any command that
  tries is refused here, local or remote;
- human present: learning never runs while Bunny is asleep,
  away, or not watching;
- the log: every safety event goes to the action ledger AND a
  per-body ``safety.log``.

Stdlib only. Nothing here raises.
"""

import time
from datetime import datetime, timezone
from pathlib import Path

from tools import action_ledger as _ledger
from tools import body_profile as _profiles

# --- e-stop latch (module state: one body attached at a time) ------
_ESTOP_LATCHED = False
_ESTOP_AT = None

# --- human presence (v1: confirmed in the session, never assumed) -
_HUMAN_PRESENT = False

# Commands that would bypass the equipment's own safety systems.
# Wren never sends these, and refuses them if anything else does.
_OVERRIDE_KINDS = frozenset({
    "override_safety", "disable_estop", "disable_interlock",
    "bypass_guard", "disable_watchdog", "override_limits",
})
_OVERRIDE_FLAGS = frozenset({
    "override_safety", "ignore_limits", "bypass_interlock",
    "disable_estop", "disable_watchdog", "override_limits",
    "force", "force_move",
})


def is_estop_latched():
    """True while the software e-stop is latched."""
    return _ESTOP_LATCHED


def estop(link=None):
    """Software e-stop: stop NOW and latch stopped until a human
    clears it (``clear_estop``). Tells the link to stop first
    when one is attached. Returns {"ok", "reason"}. Never
    raises."""
    global _ESTOP_LATCHED, _ESTOP_AT
    try:
        _ESTOP_LATCHED = True
        _ESTOP_AT = time.time()
        stopped = False
        if link is not None:
            try:
                stop = getattr(link, "send_stop", None)
                if callable(stop):
                    stop()
                    stopped = True
            except Exception:
                stopped = False
        log_safety_event(
            "estop",
            "Software e-stop pressed — body stopped%s and latched "
            "until a human clears it."
            % (" (stop sent to the body)" if stopped
               else " (no live link to tell)"))
        return {"ok": True,
                "reason": "E-stop latched — the body is stopped "
                          "until a human clears it."}
    except Exception:
        return {"ok": False,
                "reason": "The e-stop could not be read — nothing "
                          "was done."}


def clear_estop():
    """Clear a latched e-stop. Only a HUMAN clears it — and
    only while a human is present and confirmed. Returns
    {"ok", "reason"}. Never raises."""
    global _ESTOP_LATCHED, _ESTOP_AT
    try:
        if not _ESTOP_LATCHED:
            return {"ok": True,
                    "reason": "The e-stop was not latched."}
        if not human_present_gate():
            return {"ok": False,
                    "reason": "A human must be present and "
                              "confirmed to clear the e-stop — "
                              "Wren never clears it on its own."}
        _ESTOP_LATCHED = False
        _ESTOP_AT = None
        log_safety_event("estop_cleared",
                         "E-stop cleared by a present human.")
        return {"ok": True,
                "reason": "E-stop cleared — the body can move "
                          "again."}
    except Exception:
        return {"ok": False,
                "reason": "The e-stop could not be read — nothing "
                          "was done."}


def set_human_present(present=True):
    """Confirm (or un-confirm) that a human is present, watching
    the body, with the e-stop in reach. v1: the session sets
    this — presence is never assumed from a switch alone.
    Returns the new state."""
    global _HUMAN_PRESENT
    _HUMAN_PRESENT = bool(present)
    return _HUMAN_PRESENT


def human_present_gate():
    """v1: True only when a human is present AND confirmed.
    Learning never runs while Bunny is asleep, away, or not
    watching — the default is closed, not open."""
    return bool(_HUMAN_PRESENT)


def learning_caps(profile):
    """Learning-mode caps: HALF the normal speed, HALF the
    force, HALF the single-step size (report §5.2). The caps
    come from the profile, and learning can never raise them.
    Never raises — a bad profile reads as the safe defaults."""
    try:
        safety = (profile or {}).get("safety") or {}
        tool_speed = safety.get("max_tool_speed_mm_s")
        grip = safety.get("max_grip_force_n")
        step = safety.get("max_joint_step_deg")
        return {
            "max_tool_speed_mm_s": (
                float(tool_speed) / 2
                if isinstance(tool_speed, (int, float))
                else _profiles.DEFAULT_TOOL_SPEED_MM_S / 2),
            "max_grip_force_n": (
                float(grip) / 2
                if isinstance(grip, (int, float))
                else _profiles.DEFAULT_GRIP_FORCE_N / 2),
            "max_joint_step_deg": (
                float(step) / 2
                if isinstance(step, (int, float))
                else _profiles.DEFAULT_JOINT_STEP_DEG / 2),
            "human_must_be_present": True,
        }
    except Exception:
        return {
            "max_tool_speed_mm_s":
                _profiles.DEFAULT_TOOL_SPEED_MM_S / 2,
            "max_grip_force_n": _profiles.DEFAULT_GRIP_FORCE_N / 2,
            "max_joint_step_deg":
                _profiles.DEFAULT_JOINT_STEP_DEG / 2,
            "human_must_be_present": True,
        }


def _find_joint(profile, joint_name):
    """(limb_name, joint) for a joint by name, or (None, None)."""
    for limb_name, joint in _profiles._all_joints(profile):
        if joint.get("name") == joint_name:
            return limb_name, joint
    return None, None


def _forbidden_zone_hit(profile, command):
    """The plain reason a command enters a forbidden zone, or
    None. Two shapes: a command naming a zone, and a structured
    zone (joint + degree range) the target falls inside.
    Plain-words ``rule`` zones are NOT machine-enforceable —
    they are the human's note, and the equipment's own
    interlocks enforce what words cannot."""
    try:
        safety = (profile or {}).get("safety") or {}
        zones = safety.get("forbidden_zones") or []
        zone_name = (command or {}).get("zone")
        for zone in zones:
            if not isinstance(zone, dict):
                continue
            if zone_name and zone.get("name") == zone_name:
                return ("forbidden zone %r — the body must never "
                        "go there" % (zone_name,))
            joint_name = zone.get("joint")
            if (joint_name and command.get("kind") == "joint"
                    and command.get("joint") == joint_name
                    and isinstance(zone.get("min_deg"), (int, float))
                    and isinstance(zone.get("max_deg"), (int, float))
                    and isinstance(command.get("target_deg"),
                                   (int, float))):
                if (zone["min_deg"] <= command["target_deg"]
                        <= zone["max_deg"]):
                    return ("target %s° for joint %r is inside "
                            "forbidden zone %r"
                            % (command["target_deg"], joint_name,
                               zone.get("name")))
        return None
    except Exception:
        return None


def enforce_limits(profile, command, current=None):
    """Clamp / refuse a command against the profile's motion
    envelope. Returns (command_or_None, refused_reason_or_None):
    the (possibly clamped) command when it may run, else None
    and the plain reason it was refused.

    - A command that would bypass the equipment's own safety
      (override, disable e-stop/interlock/guard/watchdog) is
      ALWAYS refused — local or remote, no exceptions.
    - A latched e-stop refuses everything except "stop".
    - Joint targets clamp into the joint's range; a speed above
      the joint's max, a single step above the max step, a grip
      above the max force, or a tool/drive speed above the max
      is REFUSED (not silently slowed — the caller must ask
      for a safe move).
    - ``current`` (optional dict of joint name -> degrees) is
      where the step is measured from; else the command's
      ``from_deg``, else the joint's home position.

    Never raises.
    """
    try:
        command = command or {}
        if not isinstance(command, dict) or not command.get("kind"):
            return None, "A body command needs a kind."
        kind = command.get("kind")
        # The equipment's own safety is never overridden. Ever.
        if kind in _OVERRIDE_KINDS:
            return None, ("Wren never overrides the body's own "
                          "safety systems — %r is refused." % kind)
        for flag in _OVERRIDE_FLAGS:
            if command.get(flag):
                return None, ("Wren never overrides the body's own "
                              "safety systems — %r is refused."
                              % flag)
        if _ESTOP_LATCHED and kind != "stop":
            return None, ("The e-stop is latched — the body stays "
                          "stopped until a human clears it.")
        zone_hit = _forbidden_zone_hit(profile, command)
        if zone_hit:
            return None, zone_hit
        safety = (profile or {}).get("safety") or {}
        # Negative/zero speeds and forces are never a safe move
        # in disguise — a negative speed once slipped every
        # "above max" check below.
        for _field in ("speed_deg_s", "speed_mm_s", "speed_m_s",
                       "turn_deg_s", "force_n"):
            _value = command.get(_field)
            if isinstance(_value, (int, float)) and _value < 0:
                return None, ("%s must not be negative (%s was "
                              "asked for)." % (_field, _value))
        if kind == "stop":
            return dict(command), None
        if kind == "home":
            # Home is a movement, not a bypass: home angles must
            # sit in range, and when current positions are known
            # no joint may jump more than one safe step home.
            home = (profile or {}).get("home") or {}
            max_step = safety.get("max_joint_step_deg")
            for section in ("limbs", "legs"):
                for limb in (profile or {}).get(section) or []:
                    if not isinstance(limb, dict):
                        continue
                    angles = home.get("%s_deg" % limb.get("name")) \
                        or []
                    for joint, angle in zip(
                            limb.get("joints") or [], angles):
                        lo, hi = joint.get("min_deg"), \
                            joint.get("max_deg")
                        if not isinstance(angle, (int, float)) or (
                                isinstance(lo, (int, float))
                                and isinstance(hi, (int, float))
                                and (angle < lo or angle > hi)):
                            return None, (
                                "Home angle %r for joint %r sits "
                                "outside its range — refusing to "
                                "go home." % (angle,
                                              joint.get("name")))
                        if isinstance(current, dict) and \
                                joint.get("name") in current and \
                                isinstance(max_step, (int, float)) \
                                and abs(angle - current[
                                    joint["name"]]) > max_step:
                            return None, (
                                "Joint %r is %s° from home — more "
                                "than one safe step (%s°). Move "
                                "toward home in steps."
                                % (joint.get("name"),
                                   abs(angle - current[
                                       joint["name"]]),
                                   max_step))
            return dict(command), None
        if kind == "joint":
            joint_name = command.get("joint")
            _, joint = _find_joint(profile, joint_name)
            if joint is None:
                return None, ("The profile has no joint %r — Wren "
                              "never moves a joint it does not know."
                              % (joint_name,))
            target = command.get("target_deg")
            if not isinstance(target, (int, float)):
                return None, ("A joint move needs target_deg.")
            speed = command.get("speed_deg_s")
            max_speed = joint.get("max_speed_deg_s")
            if (isinstance(speed, (int, float))
                    and isinstance(max_speed, (int, float))
                    and speed > max_speed):
                return None, ("Joint %r may turn at most %s°/s — "
                              "%s°/s was asked for."
                              % (joint_name, max_speed, speed))
            if isinstance(current, dict) and joint_name in current:
                where_from = current[joint_name]
            elif isinstance(command.get("from_deg"), (int, float)):
                where_from = command["from_deg"]
            else:
                where_from = joint.get("home_deg", 0)
            out = dict(command)
            lo = joint.get("min_deg")
            hi = joint.get("max_deg")
            if isinstance(lo, (int, float)) and target < lo:
                out["target_deg"] = lo
            if isinstance(hi, (int, float)) and target > hi:
                out["target_deg"] = hi
            # The step is measured on the clamped target — the
            # move that would actually happen.
            max_step = safety.get("max_joint_step_deg")
            if (isinstance(where_from, (int, float))
                    and isinstance(max_step, (int, float))
                    and abs(out["target_deg"] - where_from) > max_step):
                return None, ("Joint %r may move at most %s° in "
                              "one step — %s° was asked for (from "
                              "%s° to %s°)."
                              % (joint_name, max_step,
                                 abs(out["target_deg"] - where_from),
                                 where_from, out["target_deg"]))
            return out, None
        if kind == "grip":
            force = command.get("force_n")
            max_force = safety.get("max_grip_force_n")
            if (isinstance(force, (int, float))
                    and isinstance(max_force, (int, float))
                    and force > max_force):
                return None, ("The grip may squeeze at most %s N "
                              "— %s N was asked for."
                              % (max_force, force))
            return dict(command), None
        if kind == "move":
            speed = command.get("speed_mm_s")
            max_speed = safety.get("max_tool_speed_mm_s")
            if (isinstance(speed, (int, float))
                    and isinstance(max_speed, (int, float))
                    and speed > max_speed):
                return None, ("The hand may move at most %s mm/s "
                              "— %s mm/s was asked for."
                              % (max_speed, speed))
            return dict(command), None
        if kind == "drive":
            loco = (profile or {}).get("locomotion") or {}
            if not loco.get("can_move"):
                return None, ("This body cannot drive — its profile "
                              "says the base stays put.")
            speed = command.get("speed_m_s")
            max_speed = loco.get("max_speed_m_s")
            if (isinstance(speed, (int, float))
                    and isinstance(max_speed, (int, float))
                    and speed > max_speed):
                return None, ("The base may drive at most %s m/s "
                              "— %s m/s was asked for."
                              % (max_speed, speed))
            turn = command.get("turn_deg_s")
            max_turn = loco.get("max_turn_deg_s")
            if (isinstance(turn, (int, float))
                    and isinstance(max_turn, (int, float))
                    and turn > max_turn):
                return None, ("The base may turn at most %s°/s — "
                              "%s°/s was asked for."
                              % (max_turn, turn))
            return dict(command), None
        if kind in ("speak", "look", "signal"):
            return dict(command), None
        return None, "Unknown body command kind %r." % (kind,)
    except Exception:
        return None, ("The command could not be checked against "
                      "the safety limits — nothing was done.")


def log_safety_event(event, detail, body=None):
    """One safety event, in two places: the action ledger (so
    Wren itself can be asked about it) and the per-body
    ``safety.log`` under ``self/body/<name>/`` — or the shared
    ``self/body/safety.log`` when no body is named. Never
    raises; returns the ledger entry or None."""
    try:
        stamp = datetime.now(timezone.utc).isoformat()
        event = str(event or "safety")
        detail = str(detail or "")
        # The ledger lives under the same tree root as BODY_DIR,
        # so tests that redirect BODY_DIR redirect the ledger
        # too — one monkeypatch, no pollution of the real tree.
        root = _profiles.BODY_DIR.parent.parent
        entry = _ledger.record(
            base=root,
            action="body_safety",
            canonical="body safety: %s" % event,
            did="%s — %s" % (event, detail),
            context=("body %s" % body) if body else "body",
            outcome="ok")
        try:
            if body:
                log_path = (_profiles.BODY_DIR / body
                            / "safety.log")
            else:
                log_path = _profiles.BODY_DIR / "safety.log"
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with open(log_path, "a", encoding="utf-8") as handle:
                handle.write("%s [%s] %s\n" % (stamp, event, detail))
        except Exception:
            pass
        return entry
    except Exception:
        return None
