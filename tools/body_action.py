"""Body action door — the brain can actually move the body.

Audit gap (Dec 18): capability lines told the brain "I can move
< body >" but no door existed — no do-channel action, no steps
tool, no voice/chat door reached ``send_command``; only GUI
buttons moved anything. This is that door, switch-gated and
owner-only:

- The GUI registers the attached link here on attach (and clears
  it on detach); the do-channel "body" action, a steps-engine
  ``body`` step, and explicit chat commands all come through
  ``execute``.
- Gates, in order: owner authority (a non-owner never moves the
  body), Master + body_control switches (OFF means cannot use),
  human presence when the profile requires it, then the link's
  own safety envelope (limits, e-stop, heartbeat, ledger in
  tools/body_link.py + tools/body_safety.py).
- Simulated vs real is said plainly in every result: a fake
  link's movement is pretend and is never reported as real.
- Commands are exact and small: home / stop / joint <name>
  <degrees> [speed] / grip open|closed|<newtons> / drive
  <m/s> <deg/s>. Anything else is refused plainly — the door
  never guesses a movement.
"""

import re

_ATTACHED = {"link": None, "profile": None, "simulated": False}


def set_attached(link, profile=None, simulated=False):
    _ATTACHED["link"] = link
    _ATTACHED["profile"] = profile
    _ATTACHED["simulated"] = bool(simulated)


def clear_attached():
    set_attached(None, None, False)


def attached():
    return dict(_ATTACHED)


def is_simulated(link=None, profile=None):
    if profile and profile.get("_simulated"):
        return True
    if link is not None and type(link).__name__ == "FakeBodyLink":
        return True
    return bool(_ATTACHED["simulated"] and link is _ATTACHED["link"])


def parse_command(text):
    """Plain command text -> command dict, or (None, reason)."""
    raw = " ".join(str(text or "").split()).strip().lower()
    raw = re.sub(r"^(body|move the body|move my body)[: ]+", "", raw)
    if raw in ("home", "go home", "rest"):
        return {"kind": "home"}, ""
    if raw in ("stop", "halt", "freeze"):
        return {"kind": "stop"}, ""
    m = re.match(r"^(?:joint|move joint)\s+([\w-]+)\s+"
                 r"(-?\d+(?:\.\d+)?)(?:\s*(?:deg|degrees))?"
                 r"(?:\s+at\s+(\d+(?:\.\d+)?))?$", raw)
    if m:
        cmd = {"kind": "joint", "joint": m.group(1),
               "target_deg": float(m.group(2))}
        if m.group(3):
            cmd["speed_deg_s"] = float(m.group(3))
        return cmd, ""
    m = re.match(r"^grip\s+(open|closed|close|-?\d+(?:\.\d+)?)$", raw)
    if m:
        value = m.group(1)
        if value in ("open", "closed", "close"):
            return {"kind": "grip",
                    "gripper": "open" if value == "open" else "closed"}, ""
        return {"kind": "grip", "force_n": float(value)}, ""
    m = re.match(r"^drive\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)$",
                 raw)
    if m:
        return {"kind": "drive",
                "speed_m_s": abs(float(m.group(1))),
                "linear_m_s": float(m.group(1)),
                "turn_deg_s": abs(float(m.group(2))),
                "angular_deg_s": float(m.group(2))}, ""
    return None, ("I do not know that body command. I can do: "
                  "home, stop, joint <name> <degrees>, grip "
                  "open/closed, drive <m/s> <deg/s>.")


def execute(command_text, switches=None, base=None, link=None,
            profile=None, speaker_is_owner=True):
    """Run one body command through every gate. Returns
    {ok, observation, error, simulated, command}. Never raises."""
    switches = switches or {}
    simulated = is_simulated(link, profile)
    try:
        cmd, reason = parse_command(command_text)
        if cmd is None:
            return {"ok": False, "observation": "", "simulated":
                    simulated, "command": None, "error": reason}
        if link is None:
            link = _ATTACHED["link"]
            profile = profile or _ATTACHED["profile"]
            simulated = is_simulated(link, profile)
        # Stop is ALWAYS allowed (Round 2): owner or not,
        # Master/body_control on or off, e-stop latched,
        # heartbeat dead, human present or not — anyone may
        # stop the body, any time. Every gate below guards
        # MOVEMENT, never stopping.
        if cmd["kind"] == "stop":
            if link is None:
                return {"ok": True, "simulated": False,
                        "command": cmd, "error": None,
                        "observation": "No body is attached — "
                                       "nothing to stop."}
            result = link.send_command(cmd) or {}
            where = "simulated body" if simulated else "body"
            return {"ok": True, "simulated": simulated,
                    "command": result.get("command") or cmd,
                    "error": None,
                    "observation": "Stopped the %s. %s"
                    % (where, result.get("reason") or "")}
        if not speaker_is_owner:
            return {"ok": False, "observation": "", "simulated":
                    simulated, "command": None,
                    "error": "Only the owner can tell me to move "
                             "the body."}
        from tools.switches import switch_on
        if not switch_on(switches.get("master", True),
                         default=True):
            return {"ok": False, "observation": "", "simulated":
                    simulated, "command": None,
                    "error": "The Master switch is OFF — I cannot "
                             "move the body."}
        if not switch_on(switches.get("body_control", False)):
            return {"ok": False, "observation": "", "simulated":
                    simulated, "command": None,
                    "error": "Body control is OFF — turn it on in "
                             "the Switches tab (owner only) and "
                             "I can move the body."}
        if link is None:
            return {"ok": False, "observation": "", "simulated":
                    False, "command": None,
                    "error": "No body is attached — attach one in "
                             "the Body tab first."}
        # Human presence: brain-initiated movement only. The GUI
        # buttons are a human at the PC; this door is not.
        safety = (profile or {}).get("safety") or {}
        if cmd["kind"] != "stop" and \
                safety.get("human_must_be_present", True):
            try:
                from tools import body_safety as _safe
                present = _safe.human_present_gate()
            except Exception:
                present = False
            if not present:
                return {"ok": False, "observation": "",
                        "simulated": simulated, "command": cmd,
                        "needs_you": True,
                        "error": "This body needs a human present "
                                 "and watching before I move it "
                                 "on my own — confirm you are "
                                 "there in the Body tab."}
        result = link.send_command(cmd) or {}
        name = (profile or {}).get("name") or "the body"
        where = "simulated body (pretend movement)" if simulated \
            else "real body %s" % name
        if result.get("ok"):
            return {"ok": True, "simulated": simulated,
                    "command": result.get("command") or cmd,
                    "error": None,
                    "observation": "Moved the %s: %s. %s"
                    % (where, command_text,
                       result.get("reason") or "")}
        return {"ok": False, "observation": "", "simulated":
                simulated, "command": cmd,
                "error": "The %s refused: %s"
                         % (where, result.get("reason")
                            or "no reason given")}
    except Exception as exc:
        return {"ok": False, "observation": "", "simulated":
                simulated, "command": None,
                "error": "The body command could not run (%s)."
                         % exc.__class__.__name__}


_CHAT_RE = re.compile(
    r"^(?:body:|move the body|move my body)\s+(.+)$", re.I)


def handle_chat_turn(text, switches=None, base=None,
                     speaker_is_owner=True):
    """Explicit chat/voice door: "body: home", "move the body
    joint elbow 40". Returns reply text or None (not a body
    command — the brain handles it)."""
    m = _CHAT_RE.match(" ".join(str(text or "").split()))
    if not m:
        return None
    result = execute(m.group(1), switches=switches, base=base,
                     speaker_is_owner=speaker_is_owner)
    return result["observation"] if result["ok"] else result["error"]
