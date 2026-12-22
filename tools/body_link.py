"""Body link (V40.11 — Robot Body, Wave A): attach + transports.

Attach is a four-step handshake (report §3.2), all of it in the
open: find, introduce, check, home. Wren never moves a body it
is not sure about — a body that does not match its profile is
refused plainly.

Transports, in fallback order: the profile's connection type
first, then its ``connection.fallback`` list (wifi-mqtt,
bluetooth, usb, hotspot). MQTT is the Wi-Fi default.

REMOTE (Bunny, Dec 8): the same attach over a wider network,
connection type ``"remote-tls"``. Three hard rules:
- remote is NEVER an automatic fallback — it is tried only when
  the profile explicitly names it as its connection type.
  Falling back to a remote industrial arm by accident would be
  dangerous.
- the link MUST be encrypted (TLS) and authenticated (token
  reference or certificate) — an unencrypted or unauthenticated
  remote link is refused before anything is attempted.
- credentials are owner-only and NEVER stored in the profile:
  they travel in memory only (``credentials=``), resolved from
  the secure store by the caller.

V40.12 long-range remote (Bunny Dec 9): two more remote
transports, same three rules — ``"opc-ua"`` (the industrial
standard, tools/body_opcua.py) and ``"ros2"`` (tools/body_ros2.py,
real rclpy). ``_REMOTE_TRANSPORTS`` is the set they share: never
an automatic fallback, confirmation wait on every command, and
the equipment's own safety never overridden.

Heartbeat: Wren sends "I am still here" 10 times a second; no
status for 300 ms (the profile's ``watchdog_ms``) marks the
link dead and the body is assumed stopped. On a remote link
Wren also WAITS for confirmation of each command; if latency
is too high or the confirmation never comes, the command
fails safely and the link is marked dead.

Real transports attempt ONLY when the profile asks AND the
library is installed; a missing library or missing hardware
means the transport is reported unavailable — never a crash.
ALL tests use ``FakeBodyLink``; no real hardware, no real
network. Stdlib only, plus optional paho-mqtt / bleak /
pyserial when installed.
"""

import math
import socket
import ssl
import time

from tools import action_ledger as _ledger
from tools import body_profile as _profiles
from tools import body_safety as _safety

# A broker / body that never answers is not a hang: short waits.
_HELLO_WAIT_S = 2.0
_TLS_CONNECT_TIMEOUT_S = 3.0

# Remote transports (V40.11 remote-tls + V40.12 opc-ua + ros2):
# never an automatic fallback, confirmation wait on every command.
_REMOTE_TRANSPORTS = ("remote-tls", "opc-ua", "ros2")


def _live_switches(switches=None):
    """The switch dict: the one given, else the live file.
    Unreadable reads as all-off — the safe side. Never raises."""
    if isinstance(switches, dict):
        return switches
    try:
        from gui import switches_info
        states = switches_info.read_switches()
        return states if isinstance(states, dict) else {}
    except Exception:
        return {}


def _joint_count(profile):
    return len(_profiles._all_joints(profile))


def _joint_names(profile):
    return {joint.get("name")
            for _, joint in _profiles._all_joints(profile)}


def resolve_credentials(profile, environ=None):
    """Credentials for an attach, resolved in memory only from
    environment variables the owner set (WREN_BODY_USERNAME /
    WREN_BODY_PASSWORD / WREN_BODY_TOKEN) when the profile's
    auth block references them. Values are never stored in the
    profile, never logged, never returned anywhere else.
    Returns {} when the profile needs none or none are set."""
    import os as _os
    env = environ if environ is not None else _os.environ
    auth = ((profile or {}).get("connection") or {}).get("auth") or {}
    out = {}
    if auth.get("username_ref") and env.get("WREN_BODY_USERNAME"):
        out["username"] = env["WREN_BODY_USERNAME"]
    if auth.get("password_ref") and env.get("WREN_BODY_PASSWORD"):
        out["password"] = env["WREN_BODY_PASSWORD"]
    if auth.get("token_ref") and env.get("WREN_BODY_TOKEN"):
        out["token"] = env["WREN_BODY_TOKEN"]
    return out


class BodyLink:
    """Attach to a body over its profile's transports."""

    def __init__(self, switches=None, base=None):
        self._switches_override = switches
        self._base = base
        self._attached = False
        self._profile = None
        self._transport = None
        self._battery_percent = None
        self._last_seen_mono = None
        self._link_dead = False
        self._last_latency_ms = None
        self._opcua = None
        self._ros2 = None
        self._last_command = None

    # --- switches ----------------------------------------------------
    def _switches(self):
        return _live_switches(self._switches_override)

    def positions(self):
        """Current joint positions (name -> degrees), read back
        from the body where the transport can: OPC UA joint
        nodes, ROS2 joint states. {} when the transport cannot
        report them — drift then honestly cannot be judged."""
        try:
            if self._transport == "opc-ua" and self._opcua is not None:
                out = {}
                for name in _joint_names(self._profile or {}):
                    value = self._opcua.read_joint(name)
                    if isinstance(value, (int, float)) \
                            and math.isfinite(value):
                        out[name] = float(value)
                return out
            if self._transport == "ros2" and self._ros2 is not None:
                with self._ros2._lock:
                    return {k: v for k, v in
                            self._ros2._joint_states.items()
                            if isinstance(v, (int, float))
                            and math.isfinite(v)}
        except Exception:
            pass
        return {}

    # --- heartbeat ---------------------------------------------------
    def heartbeat(self):
        """One heartbeat tick. A REAL link must prove the body
        answered — OPC UA reads a joint node back, ROS2 needs
        fresh joint states inside the watchdog window. Merely
        calling this never refreshes anything (that was theatre:
        a dead body looked alive forever). Failure marks the
        link dead and sends stop best-effort. The fake link
        overrides this with its simulated heartbeat."""
        if not self._attached or self._link_dead:
            return False
        alive = False
        try:
            if self._transport == "opc-ua" and self._opcua is not None:
                names = sorted(_joint_names(self._profile or {}))
                _reading = (self._opcua.read_joint(names[0])
                            if names else None)
                alive = bool(names) and isinstance(
                    _reading, (int, float)) \
                    and math.isfinite(_reading)
            elif self._transport == "ros2" and self._ros2 is not None:
                last = self._ros2._last_states_mono
                alive = bool(self._ros2.is_connected()
                             and last is not None
                             and (time.monotonic() - last) * 1000
                             <= self._watchdog_ms())
            else:
                # Handshake-only transports cannot prove the body
                # is still there — say so, never pretend.
                alive = False
        except Exception:
            alive = False
        if alive:
            self._last_seen_mono = time.monotonic()
            return True
        self._link_dead = True
        try:
            self.send_stop()
        except Exception:
            pass
        try:
            _safety.log_safety_event(
                "heartbeat_lost",
                "Heartbeat query got no answer from the body — "
                "link marked dead, stop sent.",
                body=(self._profile or {}).get("name"))
        except Exception:
            pass
        return False

    def _watchdog_ms(self):
        try:
            conn = (self._profile or {}).get("connection") or {}
            value = conn.get("watchdog_ms")
            if isinstance(value, (int, float)) \
                    and math.isfinite(value) and value > 0:
                return value
        except Exception:
            pass
        return _profiles.DEFAULT_WATCHDOG_MS

    def _transport_down(self):
        """True when the transport itself is down (a cut link).
        The base link never reports this; subclasses (the fake
        link's simulate_drop) do."""
        return False

    def heartbeat_alive(self):
        """True while status has arrived inside the watchdog
        window. No status for the watchdog window means the link
        is dead and the body is assumed stopped."""
        if not self._attached or self._link_dead:
            return False
        if self._transport_down():
            return False
        if self._last_seen_mono is None:
            return False
        age_ms = (time.monotonic() - self._last_seen_mono) * 1000
        return age_ms <= self._watchdog_ms()

    def last_seen_ms(self):
        """Milliseconds since the last status/heartbeat, or None
        when nothing has ever been seen."""
        if self._last_seen_mono is None:
            return None
        return int((time.monotonic() - self._last_seen_mono) * 1000)

    # --- attach ------------------------------------------------------
    def attach(self, profile, switches=None, credentials=None):
        """The four-step handshake. Returns {"ok", "reason",
        "transport"}. Refuses plainly when the body_control
        switch is OFF, the profile is invalid, the body does
        not match the profile, or a remote link is unencrypted
        or unauthenticated. Never raises."""
        try:
            profile = profile or {}
            states = _live_switches(
                switches if switches is not None
                else self._switches_override)
            if not states.get("master", True):
                return {"ok": False, "reason": "Master switch is "
                        "OFF — nothing runs.", "transport": None}
            if not states.get("body_control"):
                return {"ok": False,
                        "reason": ("Body control is OFF — turn it "
                                   "on in the Switches tab (owner "
                                   "only) before attaching."),
                        "transport": None}
            if self._attached and self._profile is not None:
                if self._profile.get("name") == profile.get("name"):
                    return {"ok": True,
                            "reason": ("Already attached to %s."
                                      % profile.get("name")),
                            "transport": self._transport}
                return {"ok": False,
                        "reason": ("Already attached to %s — detach "
                                   "first."
                                   % self._profile.get("name")),
                        "transport": None}
            errors = _profiles.validate_profile(profile)
            if errors:
                return {"ok": False,
                        "reason": ("The profile is not valid: "
                                   + "; ".join(errors)),
                        "transport": None}
            connected = self.connect_with_fallback(
                profile, credentials=credentials)
            if not connected.get("ok"):
                return {"ok": False,
                        "reason": connected.get("reason") or
                        "Could not reach the body.",
                        "transport": None}
            identity = connected.get("identity") or {}
            ok, reason = self._handshake_check(profile, identity)
            if not ok:
                return {"ok": False, "reason": reason,
                        "transport": None}
            self._profile = profile
            self._transport = connected.get("transport")
            self._attached = True
            self._link_dead = False
            self._battery_percent = identity.get("battery_percent")
            self._last_seen_mono = time.monotonic()
            homed = self._send_to_body({"kind": "home"})
            if not homed.get("ok"):
                self._attached = False
                self._profile = None
                self._transport = None
                return {"ok": False,
                        "reason": ("Attached, but the body would "
                                   "not go home: %s"
                                   % homed.get("reason")),
                        "transport": None}
            self._last_seen_mono = time.monotonic()
            _ledger.record(
                base=self._base, action="body_attach",
                canonical="attach to body %s"
                          % profile.get("name"),
                did="Attached to %s over %s — home reached."
                    % (profile.get("name"), self._transport),
                context="body %s" % profile.get("name"),
                outcome="ok")
            return {"ok": True,
                    "reason": ("Attached to %s over %s — ready."
                               % (profile.get("name"),
                                  self._transport)),
                    "transport": self._transport}
        except Exception:
            return {"ok": False,
                    "reason": "The attach could not be read — "
                              "nothing was done.",
                    "transport": None}

    def _handshake_check(self, profile, identity):
        """Step 3 of the handshake: the body's answer must match
        the profile. Only fields the body actually reported are
        compared — a transport that cannot report joint counts
        cannot fail the check on them. Returns (ok, reason)."""
        try:
            identity = identity or {}
            name = identity.get("name")
            if name and name != profile.get("name"):
                return False, ("This body says it is %r, but the "
                               "profile says %r — I will not move "
                               "it until that is sorted out."
                               % (name, profile.get("name")))
            count = identity.get("joint_count")
            if isinstance(count, int) and count != _joint_count(profile):
                return False, ("This body reports %d joints, but "
                               "the profile says %d — I will not "
                               "move it until that is sorted out."
                               % (count, _joint_count(profile)))
            names = identity.get("joint_names")
            if names:
                want = _joint_names(profile)
                if set(names) != want:
                    return False, ("This body's joints do not "
                                   "match the profile — I will not "
                                   "move it until that is sorted "
                                   "out.")
            if identity.get("estop_clear") is False:
                return False, ("The body's e-stop is pressed — "
                               "clear it on the body first.")
            return True, ""
        except Exception:
            return False, ("The body's answer could not be checked "
                           "— refusing to attach.")

    def connect_with_fallback(self, profile, credentials=None):
        """Try transports in order: the profile's connection type
        first, then its ``connection.fallback`` list. REMOTE IS
        NEVER AN AUTOMATIC FALLBACK: a ``remote-tls`` entry in
        the fallback list is skipped unless the profile's own
        connection type IS remote-tls. Returns {"ok", "reason",
        "transport", "identity", "attempted", "remote_skipped"}.
        Never raises."""
        try:
            profile = profile or {}
            connection = profile.get("connection") or {}
            primary = connection.get("type")
            order = []
            if primary:
                order.append(primary)
            for item in connection.get("fallback") or []:
                if item not in order:
                    order.append(item)
            attempted = []
            remote_skipped = False
            last_reason = None
            for transport in order:
                if (transport in _REMOTE_TRANSPORTS
                        and primary not in _REMOTE_TRANSPORTS):
                    # Explicit only: falling back to a remote
                    # endpoint by accident could move the wrong
                    # body, far away, with nobody watching.
                    remote_skipped = True
                    continue
                if transport == "remote-tls":
                    ok, reason = _profiles.check_remote_connection(
                        connection)
                    if not ok:
                        return {"ok": False, "reason": reason,
                                "transport": None,
                                "attempted": attempted,
                                "remote_skipped": remote_skipped}
                if transport == "opc-ua":
                    ok, reason = _profiles.check_opcua_connection(
                        connection)
                    if not ok:
                        return {"ok": False, "reason": reason,
                                "transport": None,
                                "attempted": attempted,
                                "remote_skipped": remote_skipped}
                if transport == "ros2":
                    ok, reason = _profiles.check_ros2_connection(
                        connection)
                    if not ok:
                        return {"ok": False, "reason": reason,
                                "transport": None,
                                "attempted": attempted,
                                "remote_skipped": remote_skipped}
                attempted.append(transport)
                result = self._connect_transport(
                    profile, transport, credentials=credentials)
                if result.get("ok"):
                    result["attempted"] = attempted
                    result["remote_skipped"] = remote_skipped
                    return result
                # Keep the specific failure reason — a generic
                # "could not reach" tells the owner nothing about
                # why (ROS2 not loaded, wrong password, ...).
                if result.get("reason"):
                    last_reason = result.get("reason")
            reason = ("Could not reach the body over %s."
                      % (", ".join(attempted) if attempted
                         else "any transport"))
            if last_reason:
                reason += " " + last_reason
            if remote_skipped:
                reason += (" (A remote link was listed as a "
                           "fallback and skipped — remote attaches "
                           "only when the profile names it.)")
            return {"ok": False, "reason": reason,
                    "transport": None, "attempted": attempted,
                    "remote_skipped": remote_skipped}
        except Exception:
            return {"ok": False,
                    "reason": "The connection could not be read — "
                              "nothing was done.",
                    "transport": None, "attempted": [],
                    "remote_skipped": False}

    def detach(self):
        """Stop the body and let go. Idempotent. Never raises."""
        try:
            if not self._attached:
                return {"ok": True, "reason": "Not attached."}
            name = (self._profile or {}).get("name") or "the body"
            try:
                self.send_stop()
            except Exception:
                pass
            try:
                if self._opcua is not None:
                    self._opcua.disconnect()
            except Exception:
                pass
            try:
                if self._ros2 is not None:
                    self._ros2.disconnect()
            except Exception:
                pass
            self._attached = False
            self._profile = None
            self._transport = None
            self._opcua = None
            self._ros2 = None
            self._battery_percent = None
            self._last_seen_mono = None
            self._link_dead = False
            _ledger.record(
                base=self._base, action="body_detach",
                canonical="detach from body %s" % name,
                did="Detached from %s." % name,
                context="body %s" % name, outcome="ok")
            return {"ok": True,
                    "reason": "Detached from %s." % name}
        except Exception:
            return {"ok": False,
                    "reason": "The detach could not be read."}

    # --- commands ----------------------------------------------------
    def send_command(self, cmd, wait_confirm=None,
                     timeout_ms=None):
        """Send one command to the attached body. Returns {"ok",
        "reason", "command"}. Refuses when not attached, when
        the e-stop is latched, when the link is dead, and when
        the command breaks the safety limits. On a remote link
        Wren waits for confirmation by default (``wait_confirm``
        True); if the confirmation never arrives inside
        ``timeout_ms`` the command fails safely and the link is
        marked dead. Every command is one action-ledger entry.
        Never raises."""
        try:
            # Stop is ALWAYS allowed (Round 2): not attached,
            # e-stop latched, heartbeat dead — none of them
            # refuse a stop. It is sent best-effort and
            # reported plainly; stopping is the safe
            # direction and every gate below guards movement.
            if isinstance(cmd, dict) and cmd.get("kind") == "stop":
                sent = self.send_stop()
                return {"ok": True,
                        "reason": (sent.get("reason")
                                   or "Stop sent."),
                        "command": {"kind": "stop"}}
            if not self._attached or self._profile is None:
                return {"ok": False, "reason": "Not attached.",
                        "command": None}
            if _safety.is_estop_latched():
                return {"ok": False,
                        "reason": ("The e-stop is latched — the "
                                   "body stays stopped until a "
                                   "human clears it."),
                        "command": None}
            if not self.heartbeat_alive():
                self._link_dead = True
                return {"ok": False,
                        "reason": ("The link is dead — no heartbeat "
                                   "for %d ms, so the body stopped "
                                   "itself." % self._watchdog_ms()),
                        "command": None}
            checked, refused = _safety.enforce_limits(
                self._profile, cmd, current=self.positions())
            if refused:
                _safety.log_safety_event(
                    "limit_refused", refused,
                    body=self._profile.get("name"))
                return {"ok": False, "reason": refused,
                        "command": None}
            sent = self._send_to_body(checked)
            if not sent.get("ok"):
                return {"ok": False,
                        "reason": sent.get("reason") or
                        "The body did not take the command.",
                        "command": None}
            self._last_seen_mono = time.monotonic()
            if self._transport in _REMOTE_TRANSPORTS:
                if wait_confirm is None:
                    wait_confirm = True
                if wait_confirm:
                    timeout = timeout_ms
                    if timeout is None:
                        conn = self._profile.get("connection") or {}
                        timeout = conn.get("confirm_timeout_ms") or 2000
                    confirmed = self._wait_confirmation(
                        id(checked), timeout)
                    if not confirmed:
                        self._link_dead = True
                        _safety.log_safety_event(
                            "confirm_timeout",
                            "No confirmation within %d ms — the "
                            "remote body stopped safely."
                            % timeout,
                            body=self._profile.get("name"))
                        return {"ok": False,
                                "reason": ("No confirmation from "
                                           "the body within %d ms "
                                           "— the body stopped "
                                           "safely." % timeout),
                                "command": None}
            _ledger.record(
                base=self._base, action="body_command",
                canonical="body command: %s"
                          % (checked.get("kind") or "?"),
                did="Sent %s to %s."
                    % (checked.get("kind"),
                       self._profile.get("name")),
                context="body %s" % self._profile.get("name"),
                outcome="ok")
            return {"ok": True, "reason": "Command sent.",
                    "command": checked}
        except Exception:
            return {"ok": False,
                    "reason": "The command could not be read — "
                              "nothing was done.",
                    "command": None}

    def send_stop(self):
        """Stop now (used by the e-stop). Best-effort, never
        raises, and never refused — but said plainly when
        there was no attached body to tell, or the body did
        not take it (a dead link's body is assumed stopped
        by its own watchdog; that is not a confirmed stop)."""
        try:
            if not self._attached:
                return {"ok": True,
                        "reason": "No body attached — nothing "
                                  "to stop."}
            sent = self._send_to_body({"kind": "stop"}) or {}
            if sent.get("ok"):
                return {"ok": True, "reason": "Stop sent."}
            return {"ok": True,
                    "reason": "Stop sent best-effort — the "
                              "body did not confirm it (%s); "
                              "its own watchdog stops it."
                              % (sent.get("reason")
                                 or "no answer")}
        except Exception:
            return {"ok": True,
                    "reason": "Stop attempted best-effort — "
                              "it could not be confirmed."}

    def status(self):
        """{"attached", "transport", "battery_percent",
        "heartbeat_alive", "estop_clear", "last_seen_ms"} — plus
        the body name and, on a remote link, the last measured
        latency. Never raises."""
        try:
            return {
                "attached": bool(self._attached),
                "transport": self._transport,
                "name": ((self._profile or {}).get("name")
                         if self._profile else None),
                "battery_percent": self._battery_percent,
                "heartbeat_alive": self.heartbeat_alive(),
                "estop_clear": not _safety.is_estop_latched(),
                "last_seen_ms": self.last_seen_ms(),
                "latency_ms": self._last_latency_ms,
                "link_dead": bool(self._link_dead),
            }
        except Exception:
            return {"attached": False, "transport": None,
                    "name": None, "battery_percent": None,
                    "heartbeat_alive": False, "estop_clear": False,
                    "last_seen_ms": None, "latency_ms": None,
                    "link_dead": True}

    # --- transport hooks (real transports override _send_to_body) ---
    def _connect_transport(self, profile, transport,
                           credentials=None):
        """One transport attempt. Returns {"ok", "reason",
        "transport", "identity"}. Never raises."""
        try:
            handler = {
                "wifi-mqtt": self._try_mqtt,
                "bluetooth": self._try_bluetooth,
                "usb": self._try_usb,
                "hotspot": self._try_hotspot,
                "remote-tls": self._try_remote_tls,
                "opc-ua": self._try_opcua,
                "ros2": self._try_ros2,
            }.get(transport)
            if handler is None:
                return {"ok": False,
                        "reason": "Unknown transport %r." % transport,
                        "transport": None, "identity": None}
            return handler(profile, credentials)
        except Exception:
            return {"ok": False,
                    "reason": "Transport %r could not be tried."
                              % transport,
                    "transport": None, "identity": None}

    def _send_to_body(self, cmd):
        """Send a checked command over the live transport. The
        base link has no live transport — subclasses (the fake
        link, and real transports) implement this. OPC UA and
        ROS2 keep a live client on the link and send through it;
        the older real transports (MQTT / remote-tls) only did
        the attach handshake, so they still report unavailable
        here."""
        try:
            if self._transport == "opc-ua" and self._opcua is not None:
                return self._send_opcua(cmd)
            if self._transport == "ros2" and self._ros2 is not None:
                return self._send_ros2(cmd)
        except Exception:
            pass
        if self._transport in ("wifi-mqtt", "bluetooth", "usb",
                               "hotspot", "remote-tls"):
            return {"ok": False,
                    "reason": ("The %s transport only does the "
                               "attach handshake — it cannot send "
                               "movements yet, so nothing moved."
                               % self._transport)}
        return {"ok": False,
                "reason": "No transport attached."}

    def _wait_confirmation(self, cmd_id, timeout_ms):
        """Wait for the body's confirmation of a command. The
        base link never receives one — subclasses implement it.
        OPC UA and ROS2 read the command back from the body."""
        try:
            if self._transport == "opc-ua" and self._opcua is not None:
                return self._opcua.confirm_last_write(timeout_ms)
            if self._transport == "ros2" and self._ros2 is not None:
                return self._ros2.confirm_last_write(timeout_ms)
        except Exception:
            pass
        return False

    def _send_opcua(self, cmd):
        """One checked command over the live OPC UA client.
        Joint/home/grip/drive write the mapped nodes; a command
        whose node is not mapped is refused plainly (the profile
        is the source of truth — an unmapped joint is never used).
        Returns {\"ok\", \"reason\"}."""
        try:
            link = self._opcua
            if link is None or not link.is_connected():
                return {"ok": False,
                        "reason": "OPC UA link is not open."}
            self._last_command = cmd
            kind = (cmd or {}).get("kind")
            if kind == "joint":
                return link.write_joint(cmd.get("joint"),
                                        cmd.get("target_deg"))
            if kind == "home":
                return self._opcua_home(link)
            if kind == "stop":
                return link.write_control("stop", True)
            if kind == "grip":
                return link.write_control(
                    "grip", cmd.get("gripper") == "closed")
            if kind == "drive":
                first = link.write_control(
                    "drive_linear", cmd.get("linear_m_s", 0.0))
                if not first.get("ok"):
                    return first
                return link.write_control(
                    "drive_angular", cmd.get("angular_deg_s", 0.0))
            return {"ok": False,
                    "reason": "OPC UA cannot send command kind %r."
                              % (kind,)}
        except Exception:
            return {"ok": False,
                    "reason": "OPC UA send failed."}

    def _opcua_home(self, link):
        """Home by writing every mapped joint to its profile home
        position (the joint nodes ARE the home mechanism — no
        special home node needed). The profile's ``home`` maps a
        limb name to its joints' angles, parallel to the limb's
        joint list; a joint with no home entry uses its own
        ``home_deg``."""
        try:
            profile = self._profile or {}
            home = profile.get("home") or {}
            for limb in (profile.get("limbs") or []) \
                    + (profile.get("legs") or []):
                lname = limb.get("name")
                angles = home.get("%s_deg" % lname) or []
                for index, joint in enumerate(limb.get("joints") or []):
                    name = joint.get("name")
                    if not name:
                        continue
                    if index < len(angles):
                        target = angles[index]
                    else:
                        target = joint.get("home_deg", 0)
                    res = link.write_joint(name, target)
                    if not res.get("ok"):
                        return res
            return {"ok": True, "reason": "Home reached."}
        except Exception:
            return {"ok": False,
                    "reason": "OPC UA home failed."}

    def _send_ros2(self, cmd):
        """One checked command over the live ROS2 node. Home is
        resolved here (the profile's home positions per joint) —
        the link itself only moves the joints it is told to."""
        try:
            link = self._ros2
            if link is None or not link.is_connected():
                return {"ok": False,
                        "reason": "ROS2 link is not open."}
            self._last_command = cmd
            if (cmd or {}).get("kind") == "home":
                profile = self._profile or {}
                home = profile.get("home") or {}
                for limb in (profile.get("limbs") or []) \
                        + (profile.get("legs") or []):
                    lname = limb.get("name")
                    angles = home.get("%s_deg" % lname) or []
                    for index, joint in enumerate(
                            limb.get("joints") or []):
                        name = joint.get("name")
                        if not name:
                            continue
                        if index < len(angles):
                            target = angles[index]
                        else:
                            target = joint.get("home_deg", 0)
                        res = link._send_joint(name, target)
                        if not res.get("ok"):
                            return res
                return {"ok": True, "reason": "Home reached."}
            return link.send_command(cmd)
        except Exception:
            return {"ok": False,
                    "reason": "ROS2 send failed."}

    # --- real transports (only when asked AND installed) ------------
    def _try_mqtt(self, profile, credentials=None):
        """Wi-Fi MQTT (the default): broker connect, hello on the
        command topic, wait for the body's status/identity.
        Needs paho-mqtt installed."""
        try:
            import paho.mqtt.client as _mqtt
        except Exception:
            return {"ok": False,
                    "reason": ("MQTT is unavailable — paho-mqtt is "
                               "not installed."),
                    "transport": None, "identity": None}
        connection = (profile or {}).get("connection") or {}
        host = connection.get("host")
        port = connection.get("port") or 1883
        status_topic = (connection.get("status_topic")
                        or "wren/body/status")
        command_topic = (connection.get("command_topic")
                         or "wren/body/command")
        identity = {}

        def _on_message(_client, _userdata, message):
            try:
                import json as _json
                data = _json.loads(message.payload.decode("utf-8"))
                if isinstance(data, dict):
                    identity.update(data.get("identity") or data)
            except Exception:
                pass

        try:
            client = _mqtt.Client()
            client.on_message = _on_message
            client.connect(host, port, keepalive=10)
            client.subscribe(status_topic)
            client.loop_start()
            client.publish(command_topic,
                           '{"hello": "wren", "profile": "%s"}'
                           % profile.get("name"))
            deadline = time.monotonic() + _HELLO_WAIT_S
            while time.monotonic() < deadline and not identity:
                time.sleep(0.05)
            client.loop_stop()
            client.disconnect()
            if not identity:
                return {"ok": False,
                        "reason": ("The MQTT broker answered, but "
                                   "the body did not — no status on "
                                   "%s." % status_topic),
                        "transport": None, "identity": None}
            return {"ok": True, "reason": "MQTT link up.",
                    "transport": "wifi-mqtt", "identity": identity}
        except Exception as e:
            return {"ok": False,
                    "reason": "MQTT connect failed (%s)." % e,
                    "transport": None, "identity": None}

    def _try_bluetooth(self, profile, credentials=None):
        """Bluetooth (backup / pendant): scan for the body by
        address or name, connect over its BLE service. Needs
        bleak installed AND the profile to name
        ``connection.service_uuid`` — without a service Wren
        cannot talk to the body, and says so instead of
        guessing."""
        try:
            import bleak as _bleak
            import asyncio as _asyncio
        except Exception:
            return {"ok": False,
                    "reason": ("Bluetooth is unavailable — bleak "
                               "is not installed."),
                    "transport": None, "identity": None}
        connection = (profile or {}).get("connection") or {}
        address = connection.get("address")
        name = connection.get("name") or profile.get("name")
        service_uuid = connection.get("service_uuid")
        if not service_uuid:
            return {"ok": False,
                    "reason": ("Bluetooth needs "
                               "connection.service_uuid in the "
                               "profile — without it Wren cannot "
                               "talk to the body."),
                    "transport": None, "identity": None}
        try:
            async def _scan():
                devices = await _bleak.BleakScanner.discover(
                    timeout=5.0)
                for device in devices:
                    if address and device.address.lower() == \
                            str(address).lower():
                        return device
                    if name and device.name == name:
                        return device
                return None

            device = _asyncio.run(_scan())
            if device is None:
                return {"ok": False,
                        "reason": ("No Bluetooth device %r found."
                                   % (address or name,)),
                        "transport": None, "identity": None}
            return {"ok": True,
                    "reason": "Bluetooth device found.",
                    "transport": "bluetooth",
                    "identity": {"name": device.name or name}}
        except Exception as e:
            return {"ok": False,
                    "reason": "Bluetooth scan failed (%s)." % e,
                    "transport": None, "identity": None}

    def _try_usb(self, profile, credentials=None):
        """USB (bench setup): open the serial device, say hello,
        wait for the body's identity. Needs pyserial installed
        and ``connection.port`` naming the device."""
        try:
            import serial as _serial
        except Exception:
            return {"ok": False,
                    "reason": ("USB is unavailable — pyserial is "
                               "not installed."),
                    "transport": None, "identity": None}
        connection = (profile or {}).get("connection") or {}
        port = connection.get("port")
        if not port or not isinstance(port, str):
            return {"ok": False,
                    "reason": ("USB needs connection.port naming "
                               "the serial device (e.g. "
                               "/dev/ttyACM0)."),
                    "transport": None, "identity": None}
        baud = connection.get("baud") or 115200
        try:
            link = _serial.Serial(port, baud, timeout=0.5)
            try:
                link.write(b'{"hello": "wren"}\n')
                identity = {}
                deadline = time.monotonic() + _HELLO_WAIT_S
                buf = b""
                while time.monotonic() < deadline and not identity:
                    chunk = link.read(256)
                    if chunk:
                        buf += chunk
                        if b"\n" in buf:
                            line, buf = buf.split(b"\n", 1)
                            try:
                                import json as _json
                                data = _json.loads(
                                    line.decode("utf-8"))
                                if isinstance(data, dict):
                                    identity.update(
                                        data.get("identity") or data)
                            except Exception:
                                pass
                if not identity:
                    return {"ok": False,
                            "reason": ("The body did not answer on "
                                       "USB %s." % port),
                            "transport": None, "identity": None}
                return {"ok": True, "reason": "USB link up.",
                        "transport": "usb", "identity": identity}
            finally:
                link.close()
        except Exception as e:
            return {"ok": False,
                    "reason": "USB open failed (%s)." % e,
                    "transport": None, "identity": None}

    def _try_hotspot(self, profile, credentials=None):
        """Hotspot: the body makes its own Wi-Fi network. Joining
        one is an OS step — Wren cannot join a network by
        itself — so this says plainly what to do instead of
        pretending it connected."""
        return {"ok": False,
                "reason": ("Hotspot attach needs the body's own "
                           "Wi-Fi network joined first (from the "
                           "OS Wi-Fi settings) — then attach over "
                           "Wi-Fi."),
                "transport": None, "identity": None}

    def _try_remote_tls(self, profile, credentials=None):
        """Remote TLS: stdlib TLS handshake to the endpoint
        first (proves encryption), then MQTT-over-TLS when
        paho-mqtt is installed and credentials were supplied
        in memory. The profile's auth block is checked before
        anything is attempted (see connect_with_fallback)."""
        connection = (profile or {}).get("connection") or {}
        host = connection.get("host")
        port = connection.get("port") or 8883
        try:
            context = ssl.create_default_context()
            raw = socket.create_connection(
                (host, port), timeout=_TLS_CONNECT_TIMEOUT_S)
            try:
                with context.wrap_socket(raw, server_hostname=host):
                    pass
            except Exception:
                raw.close()
                raise
        except Exception as e:
            return {"ok": False,
                    "reason": ("TLS handshake to %s:%d failed "
                               "(%s) — the remote endpoint is not "
                               "reachable securely."
                               % (host, port, e)),
                    "transport": None, "identity": None}
        try:
            import paho.mqtt.client as _mqtt
        except Exception:
            return {"ok": False,
                    "reason": ("TLS is up, but MQTT (paho-mqtt) "
                               "is not installed — cannot attach "
                               "over remote MQTT."),
                    "transport": None, "identity": None}
        auth = connection.get("auth") or {}
        status_topic = (connection.get("status_topic")
                        or "wren/body/status")
        command_topic = (connection.get("command_topic")
                         or "wren/body/command")
        identity = {}

        def _on_message(_client, _userdata, message):
            try:
                import json as _json
                data = _json.loads(message.payload.decode("utf-8"))
                if isinstance(data, dict):
                    identity.update(data.get("identity") or data)
            except Exception:
                pass

        try:
            client = _mqtt.Client()
            client.tls_set_context(ssl.create_default_context())
            if auth.get("method") == "token":
                token = (credentials or {}).get("token")
                if not token:
                    return {"ok": False,
                            "reason": ("Remote token auth needs the "
                                       "token supplied in memory "
                                       "(from the secure store) — "
                                       "it is never in the profile."),
                            "transport": None, "identity": None}
                client.username_pw_set("wren", token)
            elif auth.get("method") == "certificate":
                cert = auth.get("cert_path")
                key = auth.get("key_path")
                if not cert or not key:
                    return {"ok": False,
                            "reason": ("Remote certificate auth "
                                       "needs cert_path and key_path "
                                       "in the profile."),
                            "transport": None, "identity": None}
                client.tls_set(certfile=cert, keyfile=key)
            client.on_message = _on_message
            client.connect(host, port, keepalive=10)
            client.subscribe(status_topic)
            client.loop_start()
            client.publish(command_topic,
                           '{"hello": "wren", "profile": "%s"}'
                           % profile.get("name"))
            deadline = time.monotonic() + _HELLO_WAIT_S
            while time.monotonic() < deadline and not identity:
                time.sleep(0.05)
            client.loop_stop()
            client.disconnect()
            if not identity:
                return {"ok": False,
                        "reason": ("TLS is up, but the remote body "
                                   "did not answer on %s."
                                   % status_topic),
                        "transport": None, "identity": None}
            return {"ok": True, "reason": "Remote TLS link up.",
                    "transport": "remote-tls", "identity": identity}
        except Exception as e:
            return {"ok": False,
                    "reason": "Remote MQTT attach failed (%s)." % e,
                    "transport": None, "identity": None}

    # --- V40.12 long-range remote (opc-ua + ros2) ---------------------
    def _try_opcua(self, profile, credentials=None):
        """OPC UA (V40.12): secure channel + session to the body's
        OPC UA server, identity read from its mapped nodes. The
        auth check already ran in connect_with_fallback; this
        opens the link and keeps the client for commands. Needs
        asyncua installed. Returns {\"ok\", \"reason\", \"transport\",
        \"identity\"}. Never raises."""
        try:
            from tools import body_opcua as _opcua
        except Exception:
            return {"ok": False,
                    "reason": ("OPC UA is unavailable — the OPC UA "
                               "module could not be loaded."),
                    "transport": None, "identity": None}
        connection = (profile or {}).get("connection") or {}
        auth = connection.get("auth") or {}
        creds = credentials or {}
        # Username/password travel in memory only (from the secure
        # store); the profile holds references, never the secrets.
        if auth.get("method") == "username":
            username = creds.get("username")
            password = creds.get("password")
            if not (username and password):
                return {"ok": False,
                        "reason": ("OPC UA username auth needs the "
                                   "username and password supplied in "
                                   "memory (from the secure store) — "
                                   "they are never in the profile."),
                        "transport": None, "identity": None}
            creds = {"username": username, "password": password}
        link = _opcua.OpcUaLink(
            host=connection.get("host"),
            port=connection.get("port") or 4840,
            nodes=connection.get("nodes") or {},
            sensor_nodes=connection.get("sensor_nodes") or {},
            tls=connection.get("tls"),
            auth=auth,
            credentials=creds,
            timeout_s=5.0,
            client_cert_path=connection.get("client_cert_path"),
            client_key_path=connection.get("client_key_path"))
        result = link.connect()
        if not result.get("ok"):
            return {"ok": False, "reason": result.get("reason"),
                    "transport": None, "identity": None}
        self._opcua = link
        identity = result.get("identity") or {}
        if identity.get("battery_percent") is not None:
            try:
                self._battery_percent = identity["battery_percent"]
            except Exception:
                pass
        return {"ok": True, "reason": result.get("reason"),
                "transport": "opc-ua", "identity": identity}

    def _try_ros2(self, profile, credentials=None):
        """ROS2 (V40.12): a real rclpy node talking to the body's
        ROS2 topics. Needs a ROS2 environment (sourced
        /opt/ros/<distro>/setup.bash) and rclpy importable.
        Returns {\"ok\", \"reason\", \"transport\", \"identity\"}.
        Never raises."""
        try:
            from tools import body_ros2 as _ros2
        except Exception:
            return {"ok": False,
                    "reason": ("ROS2 is unavailable — the ROS2 "
                               "module could not be loaded."),
                    "transport": None, "identity": None}
        if not _ros2.ros2_available():
            return {"ok": False,
                    "reason": ("ROS2 is unavailable — no ROS2 "
                               "environment is loaded (source "
                               "/opt/ros/jazzy/setup.bash) or rclpy "
                               "is not installed."),
                    "transport": None, "identity": None}
        connection = (profile or {}).get("connection") or {}
        link = _ros2.Ros2Link(
            namespace=connection.get("namespace") or "/wren_body",
            domain_id=connection.get("ros_domain_id"),
            nodes=connection.get("nodes") or {},
            sensor_nodes=connection.get("sensor_nodes") or {},
            timeout_s=5.0)
        result = link.connect()
        if not result.get("ok"):
            return {"ok": False, "reason": result.get("reason"),
                    "transport": None, "identity": None}
        self._ros2 = link
        identity = result.get("identity") or {}
        if identity.get("battery_percent") is not None:
            try:
                self._battery_percent = identity["battery_percent"]
            except Exception:
                pass
        return {"ok": True, "reason": result.get("reason"),
                "transport": "ros2", "identity": identity}


class FakeBodyLink(BodyLink):
    """An in-memory simulated body for tests and demo. Answers
    the handshake, reports joint positions, takes commands
    inside the limits, simulates the heartbeat. No hardware,
    no network.

    ``body_profile`` is the simulated REAL body (what the fake
    answers with). When it is None, the fake IS the profile
    being attached — the handshake matches. Pass a different
    profile to simulate a body that does not match.

    ``remote_latency_ms`` simulates the round-trip on a remote
    link (confirmation delay). ``simulate_drop()`` cuts the
    link: heartbeat stops, commands refuse, the body is
    assumed stopped.
    """

    def __init__(self, body_profile=None, remote_latency_ms=0,
                 switches=None, base=None):
        super().__init__(switches=switches, base=base)
        self._body_profile = body_profile
        self._remote_latency_ms = remote_latency_ms
        self._dropped = False
        self._positions = {}
        self._gripper = "open"
        self._base_state = "stopped"
        self._battery = 87
        # The simulated body has a battery whether or not Wren is
        # attached to it yet, so status() reports it pre-attach too.
        # (Integration fix, Dec 9: test_body_senses expected the fake
        # link to report battery through status() before attach;
        # _battery_percent was None until attach set it from identity.)
        self._battery_percent = 87
        self.sensor_values = {"bump@base": 0, "touch@left_palm": 0, "force@wrist_3": 0.0, "imu@torso": 0.0, "proximity@base": 100.0, "temperature@torso": 25.0}

    # --- simulation controls (tests / demo only) ---------------------

    # --- simulated body experience (V40.29 awareness testing) ---
    def sensor_readings(self):
        out=dict(self.sensor_values); out["battery"]=self._battery_percent; return out
    def simulate_bump(self, where="base"):
        self.sensor_values["bump@%s" % where] = 1
        self.sensor_values["touch@left_palm"] = 1
        self.sensor_values["touch@right_palm"] = 1
        self.sensor_values["imu@torso"] = 9.0
        self.sensor_values["force@wrist_3"] = 6.0
        return {"ok": True, "reason": "Simulated bump at %s." % where}
    def simulate_push(self, tilt_deg=12.0):
        self.sensor_values["imu@torso"] = float(tilt_deg)
        self.sensor_values["force@wrist_3"] = 5.0
        return {"ok": True, "reason": "Simulated push, tilt %sdeg." % tilt_deg}
    def simulate_tilt(self, tilt_deg=35.0):
        self.sensor_values["imu@torso"] = float(tilt_deg)
        return {"ok": True, "reason": "Simulated tilt %sdeg." % tilt_deg}
    def simulate_external_joint(self, joint, deg):
        self._positions[joint] = float(deg)
        return {"ok": True, "reason": "Simulated external move of %s." % joint}
    def simulate_battery(self, percent):
        self._battery = percent; self._battery_percent = percent
        return {"ok": True, "reason": "Simulated battery %s%%." % percent}
    def simulate_calm(self):
        self.sensor_values.update({"bump@base":0,"touch@left_palm":0,"force@wrist_3":0.0,"imu@torso":0.0})
        return {"ok": True, "reason": "Simulated body calm."}
    def simulate_drop(self):
        """Cut the link: no more heartbeat, no more answers."""
        self._dropped = True
        return {"ok": True, "reason": "Link dropped (simulated)."}

    def simulate_restore(self):
        """Bring the link back (re-attach is still required)."""
        self._dropped = False
        self._last_seen_mono = time.monotonic()
        return {"ok": True, "reason": "Link restored (simulated)."}

    def simulate_latency(self, ms):
        """Set the simulated remote round-trip, in ms."""
        self._remote_latency_ms = max(0, int(ms))
        return self._remote_latency_ms

    def positions(self):
        """Current simulated joint positions (name -> degrees)."""
        return dict(self._positions)

    def heartbeat(self):
        """Simulated heartbeat: the fake body answers unless
        dropped. (The real link's heartbeat queries the body;
        this one is pretend and labelled simulated.)"""
        if self._dropped or not self._attached or self._link_dead:
            return False
        self._last_seen_mono = time.monotonic()
        return True

    def _transport_down(self):
        return bool(self._dropped)

    # --- transport (simulated) ---------------------------------------
    def _connect_transport(self, profile, transport,
                           credentials=None):
        if self._dropped:
            return {"ok": False,
                    "reason": "The link is down (simulated).",
                    "transport": None, "identity": None}
        real = self._body_profile or profile
        identity = {
            "name": real.get("name"),
            "joint_count": _joint_count(real),
            "joint_names": sorted(_joint_names(real)),
            "battery_percent": self._battery,
            "estop_clear": True,
        }
        self._last_latency_ms = (
            self._remote_latency_ms
            if transport in _REMOTE_TRANSPORTS else 0)
        return {"ok": True,
                "reason": "Simulated %s link up." % transport,
                "transport": transport, "identity": identity}

    def _send_to_body(self, cmd):
        if self._dropped:
            return {"ok": False,
                    "reason": "The link is down — the body stopped "
                              "itself (simulated)."}
        if not self._attached or self._profile is None:
            # Home during attach: positions from the profile.
            if cmd.get("kind") == "home":
                self._apply_home(self._profile or {})
                return {"ok": True, "reason": "Home reached."}
            return {"ok": False, "reason": "Not attached."}
        kind = cmd.get("kind")
        if kind == "home":
            self._apply_home(self._profile)
            self._base_state = "stopped"
        elif kind == "joint":
            self._positions[cmd.get("joint")] = cmd.get("target_deg")
        elif kind == "grip":
            if cmd.get("gripper") in ("open", "closed"):
                self._gripper = cmd["gripper"]
        elif kind == "drive":
            self._base_state = "moving"
        elif kind == "stop":
            self._base_state = "stopped"
        self._last_seen_mono = time.monotonic()
        return {"ok": True, "reason": "Applied (simulated).",
                "positions": dict(self._positions)}

    def _apply_home(self, profile):
        home = (profile or {}).get("home") or {}
        self._positions = {}
        for section in ("limbs", "legs"):
            for limb in (profile or {}).get(section) or []:
                if not isinstance(limb, dict):
                    continue
                angles = home.get("%s_deg" % limb.get("name"))
                for joint, angle in zip(limb.get("joints") or [],
                                        angles or []):
                    self._positions[joint.get("name")] = angle
        self._gripper = home.get("gripper", "open")
        self._base_state = "stopped"

    def _wait_confirmation(self, cmd_id, timeout_ms):
        """Simulated confirmation: arrives after the simulated
        latency, or never when the link is down / the latency
        is past the timeout."""
        if self._dropped:
            return False
        latency = self._remote_latency_ms
        if latency <= timeout_ms:
            time.sleep(latency / 1000.0)
            self._last_seen_mono = time.monotonic()
            return True
        time.sleep(timeout_ms / 1000.0)
        return False
