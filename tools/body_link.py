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

import socket
import ssl
import time

from tools import action_ledger as _ledger
from tools import body_profile as _profiles
from tools import body_safety as _safety

# A broker / body that never answers is not a hang: short waits.
_HELLO_WAIT_S = 2.0
_TLS_CONNECT_TIMEOUT_S = 3.0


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

    # --- switches ----------------------------------------------------
    def _switches(self):
        return _live_switches(self._switches_override)

    # --- heartbeat ---------------------------------------------------
    def heartbeat(self):
        """One heartbeat tick (the caller sends these at 10 Hz).
        Returns True while the link is alive."""
        if not self._attached or self._link_dead:
            return False
        self._last_seen_mono = time.monotonic()
        return True

    def _watchdog_ms(self):
        try:
            conn = (self._profile or {}).get("connection") or {}
            value = conn.get("watchdog_ms")
            if isinstance(value, (int, float)) and value > 0:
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
            for transport in order:
                if (transport == "remote-tls"
                        and primary != "remote-tls"):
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
                attempted.append(transport)
                result = self._connect_transport(
                    profile, transport, credentials=credentials)
                if result.get("ok"):
                    result["attempted"] = attempted
                    result["remote_skipped"] = remote_skipped
                    return result
            reason = ("Could not reach the body over %s."
                      % (", ".join(attempted) if attempted
                         else "any transport"))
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
            self._attached = False
            self._profile = None
            self._transport = None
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
                self._profile, cmd)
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
            if self._transport == "remote-tls":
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
        raises."""
        try:
            if self._attached:
                self._send_to_body({"kind": "stop"})
            return {"ok": True, "reason": "Stop sent."}
        except Exception:
            return {"ok": False, "reason": "Stop could not be sent."}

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
        link, and real transports) implement this."""
        return {"ok": False,
                "reason": "No transport attached."}

    def _wait_confirmation(self, cmd_id, timeout_ms):
        """Wait for the body's confirmation of a command. The
        base link never receives one — subclasses implement it."""
        return False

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

    # --- simulation controls (tests / demo only) ---------------------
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
        """A dropped link sends no heartbeat."""
        if self._dropped:
            return False
        return super().heartbeat()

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
            if transport == "remote-tls" else 0)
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
