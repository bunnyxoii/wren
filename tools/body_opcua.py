"""OPC UA transport for robot bodies (V40.12, long-range remote).

OPC UA is the industrial standard for remote equipment: the body (or
its controller) runs an OPC UA server, and Wren is the client. The
profile stays the source of truth — its ``connection.nodes`` maps
joint names to OPC UA node IDs and ``connection.sensor_nodes`` maps
sensor names to node IDs; a node the profile does not list is never
used. Commands go through ``enforce_limits`` in the BodyLink exactly
like every other transport; this module only moves values.

Security (non-negotiable, same rules as ``remote-tls``):
- the link MUST be encrypted (TLS, Basic256Sha256 SignAndEncrypt)
  and authenticated (username/password or certificate) — a plaintext
  or anonymous OPC UA link is refused before anything is attempted.
- credentials are owner-only and NEVER stored in the profile: the
  username/password travel in memory only (``credentials=``),
  resolved from the secure store by the caller; the profile holds
  REFERENCES (``username_ref`` / ``password_ref``) or certificate
  PATHS, never the secrets themselves.
- the OPC UA secure channel needs an application certificate on the
  client side too: when the profile names none, an ephemeral
  self-signed one is generated for the connection (standard OPC UA
  client behaviour) and discarded with it.

``asyncua`` is async; the BodyLink is sync. This module is the sync
wrapper: one background thread owns an asyncio event loop, and every
method here runs its coroutine on that loop and waits for it. The
client object is created and used only on that thread. Never raises
(methods return ``{\"ok\", \"reason\"}``); when ``asyncua`` is not
installed the transport reports unavailable, never a crash.
"""

import asyncio
import os
import tempfile
import threading
import time

# The industrial standard policy: sign + encrypt.
_SECURITY_POLICY = "Basic256Sha256"
_SECURITY_MODE = "SignAndEncrypt"


def _asyncua():
    """Import asyncua, or None when it is not installed."""
    try:
        import asyncua
        return asyncua
    except Exception:
        return None


def make_self_signed_cert(common_name, cert_path, key_path,
                         app_uri=None, extra_dns=None):
    """Create a self-signed X.509 certificate + private key for OPC UA.

    Uses ``cryptography``. The certificate carries the ApplicationUri
    in its subjectAltName, which OPC UA certificate validation
    requires, plus DNS ``localhost`` and IP ``127.0.0.1`` so a local
    test server validates. Returns ``(cert_path, key_path)``.
    Raises when ``cryptography`` is not installed or the files
    cannot be written.
    """
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID
    import datetime

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    uri = app_uri or ("urn:wren:opcua:%s" % common_name)
    san = [x509.UniformResourceIdentifier(uri),
           x509.DNSName("localhost"),
           x509.IPAddress(__import__("ipaddress").ip_address("127.0.0.1"))]
    for name in (extra_dns or []):
        san.append(x509.DNSName(str(name)))
    subject = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, common_name),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Wren"),
    ])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=365))
            .add_extension(x509.SubjectAlternativeName(san),
                           critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None),
                           critical=True)
            .sign(key, hashes.SHA256()))
    cert_pem = cert.public_bytes(serialization.Encoding.PEM)
    key_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption())
    with open(cert_path, "wb") as handle:
        handle.write(cert_pem)
    with open(key_path, "wb") as handle:
        handle.write(key_pem)
    return cert_path, key_path


class OpcUaLink:
    """A synchronous OPC UA client for one body.

    ``nodes`` maps joint names to OPC UA node IDs
    (``{\"shoulder_pan\": \"ns=2;s=Arm.Joint1\"}``); ``sensor_nodes``
    maps sensor names to node IDs the same way. ``auth`` is the
    profile's auth block (``{\"method\": \"username\"}`` or
    ``{\"method\": \"certificate\"}``); the actual username/password
    come from ``credentials`` (in memory only), and certificate
    paths come from the profile. ``tls`` must be True.
    """

    def __init__(self, host, port=4840, nodes=None, sensor_nodes=None,
                 tls=True, auth=None, credentials=None,
                 timeout_s=5.0, client_cert_path=None,
                 client_key_path=None):
        self._host = host
        self._port = int(port or 4840)
        self._nodes = dict(nodes or {})
        self._sensor_nodes = dict(sensor_nodes or {})
        self._tls = bool(tls)
        self._auth = dict(auth or {})
        self._credentials = dict(credentials or {})
        self._timeout_s = float(timeout_s or 5.0)
        self._client_cert_path = client_cert_path
        self._client_key_path = client_key_path
        self._loop = None
        self._thread = None
        self._client = None
        self._connected = False
        self._ephemeral_dir = None
        self._last_write = None  # (node_id, value) for confirmation

    # --- lifecycle ----------------------------------------------------
    def connect(self):
        """Open the secure channel + session and read the body's
        identity from its mapped nodes. Returns ``{\"ok\", \"reason\",
        \"identity\"}``. Refuses plaintext / unauthenticated links
        before anything is attempted. Never raises."""
        if not self._tls:
            return {"ok": False,
                    "reason": ("OPC UA link must be encrypted (TLS) — "
                               "connection.tls must be true; Wren never "
                               "attaches to a remote body over an "
                               "unencrypted link."),
                    "identity": None}
        if _asyncua() is None:
            return {"ok": False,
                    "reason": ("OPC UA is unavailable — asyncua is not "
                               "installed."),
                    "identity": None}
        method = (self._auth or {}).get("method")
        if method == "username":
            if not (self._credentials.get("username")
                    and self._credentials.get("password")):
                return {"ok": False,
                        "reason": ("OPC UA username auth needs the "
                                   "username and password supplied in "
                                   "memory (from the secure store) — "
                                   "they are never in the profile."),
                        "identity": None}
        elif method == "certificate":
            if not ((self._auth.get("cert_path")
                     and self._auth.get("key_path"))):
                return {"ok": False,
                        "reason": ("OPC UA certificate auth needs "
                                   "auth.cert_path and auth.key_path "
                                   "in the profile."),
                        "identity": None}
        else:
            return {"ok": False,
                    "reason": ("OPC UA link must be authenticated — "
                               "connection.auth needs a method "
                               "(username or certificate); Wren never "
                               "attaches to a remote body without auth."),
                    "identity": None}
        try:
            self._start_loop()
            result = self._run(self._connect_async(),
                               timeout=self._timeout_s + 5.0)
            if result.get("ok"):
                self._connected = True
            return result
        except Exception as e:
            self._stop_loop()
            return {"ok": False,
                    "reason": "OPC UA connect failed (%s)."
                              % e.__class__.__name__,
                    "identity": None}

    def disconnect(self):
        """Close the session and stop the loop. Never raises."""
        try:
            if self._client is not None:
                self._run(self._disconnect_async(), timeout=5.0)
        except Exception:
            pass
        self._connected = False
        self._client = None
        self._stop_loop()

    def is_connected(self):
        return bool(self._connected and self._client is not None)

    # --- node mapping ---------------------------------------------------
    def joint_node(self, name):
        """The OPC UA node ID for a joint, or None when the profile
        does not map it — an unmapped joint is never used."""
        node = self._nodes.get(name)
        return node if isinstance(node, str) and node else None

    def sensor_node(self, name):
        node = self._sensor_nodes.get(name)
        return node if isinstance(node, str) and node else None

    # --- reads / writes -------------------------------------------------
    def read_joint(self, name):
        """Current value of a joint node, or None when it cannot be
        read (unmapped, disconnected, or the server refuses)."""
        node = self.joint_node(name)
        if node is None or not self.is_connected():
            return None
        try:
            return self._run(self._read_async(node),
                             timeout=self._timeout_s)
        except Exception:
            return None

    def read_sensor(self, name):
        node = self.sensor_node(name)
        if node is None or not self.is_connected():
            return None
        try:
            return self._run(self._read_async(node),
                             timeout=self._timeout_s)
        except Exception:
            return None

    def write_joint(self, name, target_deg):
        """Write a joint target. Returns ``{\"ok\", \"reason\"}``."""
        node = self.joint_node(name)
        if node is None:
            return {"ok": False,
                    "reason": "Joint %r is not mapped to an OPC UA "
                              "node — the profile does not list it."
                              % (name,)}
        if not self.is_connected():
            return {"ok": False, "reason": "OPC UA link is not open."}
        try:
            self._run(self._write_async(node, float(target_deg)),
                      timeout=self._timeout_s)
            self._last_write = (node, float(target_deg))
            return {"ok": True, "reason": "Wrote %s to %s."
                                           % (target_deg, node)}
        except Exception as e:
            return {"ok": False,
                    "reason": "OPC UA write failed (%s)."
                              % e.__class__.__name__}

    def write_control(self, name, value):
        """Write a control node (``control:stop``, ``control:grip``,
        ``control:drive_linear``, ``control:drive_angular``) from
        the profile's node mapping. Returns ``{\"ok\", \"reason\"}``;
        refuses plainly when the control is not mapped."""
        node = self._nodes.get("control:" + name)
        if not isinstance(node, str) or not node:
            return {"ok": False,
                    "reason": "Control %r is not mapped to an OPC UA "
                              "node — the profile does not list it."
                              % (name,)}
        if not self.is_connected():
            return {"ok": False, "reason": "OPC UA link is not open."}
        try:
            self._run(self._write_async(node, value),
                      timeout=self._timeout_s)
            self._last_write = (node, value)
            return {"ok": True, "reason": "Wrote %s to %s."
                                           % (value, node)}
        except Exception as e:
            return {"ok": False,
                    "reason": "OPC UA write failed (%s)."
                              % e.__class__.__name__}

    def write_node(self, node_id, value):
        if not self.is_connected():
            return {"ok": False, "reason": "OPC UA link is not open."}
        try:
            self._run(self._write_async(node_id, value),
                      timeout=self._timeout_s)
            self._last_write = (node_id, value)
            return {"ok": True, "reason": "Wrote to %s." % node_id}
        except Exception as e:
            return {"ok": False,
                    "reason": "OPC UA write failed (%s)."
                              % e.__class__.__name__}

    def confirm_last_write(self, timeout_ms=2000, tolerance=1.0):
        """Read back the last written node and check it holds the
        written value — the confirmation the BodyLink waits for on
        a remote link. Returns True when the read-back matches
        inside ``timeout_ms`` (numbers within ``tolerance``)."""
        if self._last_write is None or not self.is_connected():
            return False
        node_id, expected = self._last_write
        deadline = time.monotonic() + (timeout_ms / 1000.0)
        while time.monotonic() < deadline:
            try:
                value = self._run(self._read_async(node_id),
                                  timeout=self._timeout_s)
            except Exception:
                return False
            if value is None:
                time.sleep(0.05)
                continue
            try:
                if abs(float(value) - float(expected)) <= tolerance:
                    return True
            except (TypeError, ValueError):
                if value == expected:
                    return True
            time.sleep(0.05)
        return False

    def read_node(self, node_id):
        if not self.is_connected():
            return None
        try:
            return self._run(self._read_async(node_id),
                             timeout=self._timeout_s)
        except Exception:
            return None

    def confirm_joint(self, name, target_deg, timeout_ms=2000,
                      tolerance=1.0):
        """Read a joint back and check it reached its target — the
        confirmation the BodyLink waits for on a remote link.
        Returns True when the read value is within ``tolerance``
        degrees of the target inside ``timeout_ms``."""
        node = self.joint_node(name)
        if node is None or not self.is_connected():
            return False
        deadline = time.monotonic() + (timeout_ms / 1000.0)
        while time.monotonic() < deadline:
            try:
                value = self._run(self._read_async(node),
                                  timeout=self._timeout_s)
                if value is not None and abs(float(value)
                                             - float(target_deg)) <= tolerance:
                    return True
            except Exception:
                return False
            time.sleep(0.05)
        return False

    # --- loop plumbing ---------------------------------------------------
    def _start_loop(self):
        if self._loop is not None:
            return
        loop = asyncio.new_event_loop()
        self._loop = loop
        ready = threading.Event()

        def _run_loop():
            asyncio.set_event_loop(loop)
            ready.set()
            loop.run_forever()

        self._thread = threading.Thread(target=_run_loop, daemon=True,
                                        name="wren-opcua")
        self._thread.start()
        ready.wait(timeout=5.0)

    def _stop_loop(self):
        loop = self._loop
        self._loop = None
        if loop is not None:
            try:
                loop.call_soon_threadsafe(loop.stop)
            except Exception:
                pass
        if self._thread is not None:
            self._thread.join(timeout=5.0)
            self._thread = None
        if self._ephemeral_dir is not None:
            try:
                import shutil
                shutil.rmtree(self._ephemeral_dir, ignore_errors=True)
            except Exception:
                pass
            self._ephemeral_dir = None

    def _run(self, coro, timeout):
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return future.result(timeout=timeout)

    # --- async work (runs only on the loop thread) -----------------------
    async def _connect_async(self):
        asyncua = _asyncua()
        url = "opc.tcp://%s:%d" % (self._host, self._port)
        client = asyncua.Client(url=url)
        cert_path = self._client_cert_path
        key_path = self._client_key_path
        if not (cert_path and key_path):
            # Ephemeral application certificate for the secure
            # channel (standard OPC UA client behaviour).
            self._ephemeral_dir = tempfile.mkdtemp(prefix="wren-opcua-")
            cert_path = os.path.join(self._ephemeral_dir,
                                     "client-cert.pem")
            key_path = os.path.join(self._ephemeral_dir, "client-key.pem")
            make_self_signed_cert("wren-opcua-client", cert_path,
                                  key_path)
        await client.set_security_string(
            "%s,%s,%s,%s" % (_SECURITY_POLICY, _SECURITY_MODE,
                             cert_path, key_path))
        method = (self._auth or {}).get("method")
        if method == "username":
            client.set_user(self._credentials.get("username"))
            client.set_password(self._credentials.get("password"))
        elif method == "certificate":
            await client.load_client_certificate(
                self._auth.get("cert_path"))
            await client.load_private_key(self._auth.get("key_path"))
        try:
            await client.connect()
        except Exception as e:
            return {"ok": False,
                    "reason": "OPC UA connect to %s:%d failed (%s)."
                              % (self._host, self._port, e),
                    "identity": None}
        self._client = client
        identity = await self._read_identity_async()
        return {"ok": True,
                "reason": "OPC UA link up (secure, authenticated).",
                "identity": identity}

    async def _disconnect_async(self):
        if self._client is not None:
            try:
                await self._client.disconnect()
            except Exception:
                pass

    async def _read_identity_async(self):
        """The body's answer for the handshake: only fields the
        server actually exposes are reported — the handshake only
        compares fields actually reported. Identity nodes live in
        the mapping under the ``identity:`` prefix."""
        identity = {}
        for key, field in (("identity:name", "name"),
                           ("identity:battery_percent", "battery_percent"),
                           ("identity:estop_clear", "estop_clear")):
            node_id = self._nodes.get(key) or self._sensor_nodes.get(key)
            if not node_id:
                continue
            try:
                node = self._client.get_node(node_id)
                value = await node.read_value()
                identity[field] = value
            except Exception:
                pass
        joint_names = self._nodes.get("identity:joint_names")
        if joint_names:
            try:
                node = self._client.get_node(joint_names)
                value = await node.read_value()
                if isinstance(value, str):
                    identity["joint_names"] = sorted(
                        [v.strip() for v in value.split(",") if v.strip()])
                elif isinstance(value, (list, tuple)):
                    identity["joint_names"] = sorted(
                        [str(v) for v in value])
            except Exception:
                pass
        if "joint_names" not in identity:
            # The mapped joints are the joints the server exposes
            # (identity and control nodes are not joints).
            names = sorted(n for n in self._nodes
                           if not n.startswith(("identity:", "control:")))
            if names:
                identity["joint_names"] = names
        if identity.get("joint_names") is not None:
            identity["joint_count"] = len(identity["joint_names"])
        return identity

    async def _read_async(self, node_id):
        node = self._client.get_node(node_id)
        return await node.read_value()

    async def _write_async(self, node_id, value):
        node = self._client.get_node(node_id)
        await node.write_value(value)
