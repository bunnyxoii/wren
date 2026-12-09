"""OPC UA transport (V40.12, long-range remote): a REAL asyncua
server in-process on localhost, and the real OpcUaLink client
against it. Secure attach (TLS + username auth), node mapping
(profile joints/sensors only), command + read-back confirmation,
link-drop -> stopped, interlock-override refused, remote never an
automatic fallback. Plaintext / unauthenticated links are refused
before anything is attempted.

The fake server's certificate validator accepts any client
certificate — TEST-ONLY (localhost, throwaway certs). In
production the body's server trusts Wren's provisioned client
certificate. The channel itself is genuinely encrypted
(Basic256Sha256 SignAndEncrypt) and the session is genuinely
authenticated (username/password checked by the server).
"""

import asyncio
import copy
import socket
import threading
import time

import pytest

from tools import body_link as bl
from tools import body_opcua as opc
from tools import body_profile as bp

ON = {"master": True, "body_control": True}

USER = "wren"
PASSWORD = "test-pass"


def _free_port():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class _TestUserManager:
    """Accepts exactly one username/password (the test's)."""

    def get_user(self, iserver, username=None, password=None,
                 certificate=None):
        from asyncua.server.users import User, UserRole
        if username == USER and password == PASSWORD:
            return User(role=UserRole.User, name=username)
        return None


async def _accept_all_certificate(certificate, app_description):
    """Test-only: the fake server trusts any client certificate."""
    return None


class _FakeOpcUaServer:
    """A real asyncua OPC UA server for one body, in a thread.

    Nodes (namespace ``wren-test``): one writable variable per
    mapped joint (current position), identity nodes, a battery
    sensor, and control nodes (stop/grip/drive). ``secure`` False
    builds a plaintext NoSecurity server (for the refusal tests).
    """

    def __init__(self, tmp_path, secure=True, joints=None):
        self._tmp = tmp_path
        self._secure = secure
        self._joints = joints or ["shoulder_pan", "elbow"]
        self.port = _free_port()
        self._stop = threading.Event()
        self._thread = None
        self._server = None
        self._values = {}   # node id string -> last written value

    def __enter__(self):
        import socket as _socket
        cert = str(self._tmp / "server-cert.pem")
        key = str(self._tmp / "server-key.pem")
        opc.make_self_signed_cert(
            "wren-opcua-test-server", cert, key,
            app_uri="urn:wren:opcua:test-server",
            extra_dns=[_socket.gethostname()])
        self._cert = cert
        self._key = key
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name="wren-opcua-test-server")
        self._thread.start()
        deadline = time.monotonic() + 15.0
        while time.monotonic() < deadline:
            try:
                sock = socket.create_connection(
                    ("127.0.0.1", self.port), timeout=0.5)
                sock.close()
                return self
            except OSError:
                time.sleep(0.1)
        raise RuntimeError("fake OPC UA server did not start")

    def __exit__(self, *exc):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=15.0)
        return False

    def _run(self):
        asyncio.run(self._serve())

    async def _serve(self):
        from asyncua import Server, ua
        server = Server(user_manager=_TestUserManager())
        self._server = server
        await server.init()
        await server.set_application_uri("urn:wren:opcua:test-server")
        server.set_endpoint("opc.tcp://127.0.0.1:%d" % self.port)
        if self._secure:
            server.set_security_policy(
                [ua.SecurityPolicyType.Basic256Sha256_SignAndEncrypt])
            await server.load_certificate(self._cert)
            await server.load_private_key(self._key)
            server.set_certificate_validator(_accept_all_certificate)
        idx = await server.register_namespace("wren-test")
        # add_variable/add_object take the nodeid FIRST (asyncua
        # 1.1.6) — the namespace index is inside the NodeId.
        arm = await server.nodes.objects.add_object(
            ua.NodeId("Arm", idx), "Arm")
        self._idx = idx
        self._nodes = {}
        for name in self._joints:
            var = await arm.add_variable(
                ua.NodeId("Arm.Joint_" + name, idx),
                "Joint_" + name, 0.0)
            await var.set_writable()
            self._nodes[name] = var
        ident = await arm.add_object(
            ua.NodeId("Arm.Identity", idx), "Identity")
        self._nodes["identity:name"] = await ident.add_variable(
            ua.NodeId("Arm.Identity.Name", idx), "Name",
            "opcua-test-body")
        self._nodes["identity:joint_names"] = await ident.add_variable(
            ua.NodeId("Arm.Identity.JointNames", idx), "JointNames",
            ",".join(self._joints))
        self._nodes["identity:battery_percent"] = \
            await ident.add_variable(
                ua.NodeId("Arm.Identity.BatteryPercent", idx),
                "BatteryPercent", 87.0)
        self._nodes["identity:estop_clear"] = await ident.add_variable(
            ua.NodeId("Arm.Identity.EstopClear", idx), "EstopClear",
            True)
        self._nodes["sensor:battery"] = await arm.add_variable(
            ua.NodeId("Arm.Battery", idx), "Battery", 87.0)
        self._nodes["control:stop"] = await arm.add_variable(
            ua.NodeId("Arm.Stop", idx), "Stop", False)
        await self._nodes["control:stop"].set_writable()
        self._nodes["control:grip"] = await arm.add_variable(
            ua.NodeId("Arm.GripClosed", idx), "GripClosed", False)
        await self._nodes["control:grip"].set_writable()
        self._nodes["control:drive_linear"] = await arm.add_variable(
            ua.NodeId("Arm.DriveLinear", idx), "DriveLinear", 0.0)
        await self._nodes["control:drive_linear"].set_writable()
        self._nodes["control:drive_angular"] = await arm.add_variable(
            ua.NodeId("Arm.DriveAngular", idx), "DriveAngular", 0.0)
        await self._nodes["control:drive_angular"].set_writable()
        await server.start()
        while not self._stop.is_set():
            await asyncio.sleep(0.1)
        await server.stop()

    def node_id(self, key):
        """The string node ID for a mapped key (joint name,
        ``identity:*``, ``sensor:*``, ``control:*``)."""
        return "ns=%d;s=Arm.%s" % (self._idx, {
            "identity:name": "Identity.Name",
            "identity:joint_names": "Identity.JointNames",
            "identity:battery_percent": "Identity.BatteryPercent",
            "identity:estop_clear": "Identity.EstopClear",
            "sensor:battery": "Battery",
            "control:stop": "Stop",
            "control:grip": "GripClosed",
            "control:drive_linear": "DriveLinear",
            "control:drive_angular": "DriveAngular",
        }.get(key, "Joint_" + key))

    def read(self, key):
        """Read a node's current value through a throwaway client
        (the server's own view, for assertions)."""
        link = opc.OpcUaLink(
            "127.0.0.1", self.port,
            nodes={key: self.node_id(key)},
            sensor_nodes={key: self.node_id(key)} if key.startswith(
                "sensor:") else {},
            tls=self._secure,
            auth={"method": "username"},
            credentials={"username": USER, "password": PASSWORD})
        result = link.connect()
        assert result["ok"], result
        try:
            if key.startswith("sensor:"):
                return link.read_sensor(key)
            return link.read_joint(key)
        finally:
            link.disconnect()


def _profile(server, joints=None, secure=True):
    """A valid profile for the fake OPC UA body."""
    joints = joints or ["shoulder_pan", "elbow"]
    profile = copy.deepcopy(bp.KNOWN_BODIES["xlerobot"])
    # The handshake compares the body's reported name with the
    # profile's — the fake server says it is "opcua-test-body".
    profile["name"] = "opcua-test-body"
    nodes = {name: server.node_id(name) for name in joints}
    nodes["identity:name"] = server.node_id("identity:name")
    nodes["identity:joint_names"] = server.node_id("identity:joint_names")
    nodes["identity:battery_percent"] = server.node_id(
        "identity:battery_percent")
    nodes["identity:estop_clear"] = server.node_id("identity:estop_clear")
    nodes["control:stop"] = server.node_id("control:stop")
    nodes["control:grip"] = server.node_id("control:grip")
    nodes["control:drive_linear"] = server.node_id("control:drive_linear")
    nodes["control:drive_angular"] = server.node_id(
        "control:drive_angular")
    profile["connection"] = {
        "type": "opc-ua",
        "host": "127.0.0.1",
        "port": server.port,
        "tls": secure,
        "auth": {"method": "username",
                 "username_ref": "opcua-test-user",
                 "password_ref": "opcua-test-pass"},
        "nodes": nodes,
        "sensor_nodes": {"battery": server.node_id("sensor:battery")},
        "confirm_timeout_ms": 2000,
    }
    # The test profile's joints are the fake server's joints.
    profile["limbs"] = [{
        "name": "arm", "kind": "arm",
        "joints": [{"name": name, "servo_id": i + 1,
                    "min_deg": -90, "max_deg": 90, "home_deg": 0}
                   for i, name in enumerate(joints)],
    }]
    profile["legs"] = []
    profile["home"] = {"arm_deg": [0] * len(joints)}
    return profile


@pytest.fixture(autouse=True)
def _tmp_body_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(bp, "BODY_DIR", tmp_path / "self" / "body")


# --- secure attach -------------------------------------------------------


def test_opcua_secure_attach_username(tmp_path):
    with _FakeOpcUaServer(tmp_path) as server:
        link = bl.BodyLink(switches=ON, base=tmp_path)
        result = link.attach(
            _profile(server),
            credentials={"username": USER, "password": PASSWORD})
        assert result["ok"] is True, result
        assert result["transport"] == "opc-ua"
        status = link.status()
        assert status["attached"] is True
        assert status["battery_percent"] == 87.0
        link.detach()


def test_opcua_identity_matches_profile(tmp_path):
    with _FakeOpcUaServer(tmp_path) as server:
        link = opc.OpcUaLink(
            "127.0.0.1", server.port,
            nodes={"shoulder_pan": server.node_id("shoulder_pan"),
                   "elbow": server.node_id("elbow"),
                   "identity:name": server.node_id("identity:name"),
                   "identity:joint_names": server.node_id(
                       "identity:joint_names"),
                   "identity:battery_percent": server.node_id(
                       "identity:battery_percent"),
                   "identity:estop_clear": server.node_id(
                       "identity:estop_clear")},
            tls=True, auth={"method": "username"},
            credentials={"username": USER, "password": PASSWORD})
        result = link.connect()
        assert result["ok"] is True, result
        identity = result["identity"]
        assert identity["name"] == "opcua-test-body"
        assert identity["joint_count"] == 2
        assert identity["joint_names"] == ["elbow", "shoulder_pan"]
        assert identity["battery_percent"] == 87.0
        assert identity["estop_clear"] is True
        link.disconnect()


# --- refusal: plaintext / unauthenticated ----------------------------------


def test_opcua_plaintext_refused(tmp_path):
    with _FakeOpcUaServer(tmp_path) as server:
        profile = _profile(server, secure=False)
        link = bl.BodyLink(switches=ON, base=tmp_path)
        result = link.attach(
            profile, credentials={"username": USER,
                                  "password": PASSWORD})
        assert result["ok"] is False
        assert "TLS" in result["reason"] or "encrypt" in result["reason"]
        assert link.status()["attached"] is False


def test_opcua_no_auth_refused(tmp_path):
    with _FakeOpcUaServer(tmp_path) as server:
        profile = _profile(server)
        del profile["connection"]["auth"]
        link = bl.BodyLink(switches=ON, base=tmp_path)
        result = link.attach(
            profile, credentials={"username": USER,
                                  "password": PASSWORD})
        assert result["ok"] is False
        assert "auth" in result["reason"].lower()
        assert link.status()["attached"] is False


def test_opcua_wrong_password_refused(tmp_path):
    with _FakeOpcUaServer(tmp_path) as server:
        link = bl.BodyLink(switches=ON, base=tmp_path)
        result = link.attach(
            _profile(server),
            credentials={"username": USER, "password": "wrong"})
        assert result["ok"] is False
        assert link.status()["attached"] is False


def test_opcua_missing_credentials_refused(tmp_path):
    with _FakeOpcUaServer(tmp_path) as server:
        link = bl.BodyLink(switches=ON, base=tmp_path)
        result = link.attach(_profile(server), credentials=None)
        assert result["ok"] is False
        assert link.status()["attached"] is False


# --- node mapping: profile only --------------------------------------------


def test_opcua_unmapped_joint_never_used(tmp_path):
    with _FakeOpcUaServer(tmp_path) as server:
        link = bl.BodyLink(switches=ON, base=tmp_path)
        profile = _profile(server)
        # Drop the elbow mapping: the profile lists the joint but
        # no OPC UA node for it. Attach must refuse outright (the
        # body cannot be homed) instead of attaching to a body it
        # can only half move.
        del profile["connection"]["nodes"]["elbow"]
        result = link.attach(
            profile, credentials={"username": USER,
                                  "password": PASSWORD})
        assert result["ok"] is False
        assert "not mapped" in result["reason"]
        assert link.status()["attached"] is False
        # And a joint the profile never lists at all is refused
        # after a successful attach.
        link2 = bl.BodyLink(switches=ON, base=tmp_path)
        assert link2.attach(
            _profile(server),
            credentials={"username": USER,
                         "password": PASSWORD})["ok"] is True
        sent = link2.send_command({"kind": "joint", "joint": "wrist_roll",
                                   "target_deg": 10})
        assert sent["ok"] is False
        link2.detach()


# --- command + confirmation -------------------------------------------------


def test_opcua_command_and_confirmation(tmp_path):
    with _FakeOpcUaServer(tmp_path) as server:
        link = bl.BodyLink(switches=ON, base=tmp_path)
        result = link.attach(
            _profile(server),
            credentials={"username": USER, "password": PASSWORD})
        assert result["ok"] is True, result
        sent = link.send_command({"kind": "joint",
                                  "joint": "shoulder_pan",
                                  "target_deg": 10})
        assert sent["ok"] is True, sent
        # Read-back through a fresh client: the node holds 10.
        assert server.read("shoulder_pan") == 10.0
        link.detach()


def test_opcua_stop_and_grip(tmp_path):
    with _FakeOpcUaServer(tmp_path) as server:
        link = bl.BodyLink(switches=ON, base=tmp_path)
        assert link.attach(
            _profile(server),
            credentials={"username": USER,
                          "password": PASSWORD})["ok"] is True
        assert link.send_command(
            {"kind": "grip", "gripper": "closed"})["ok"] is True
        assert server.read("control:grip") is True
        assert link.send_stop()["ok"] is True
        assert server.read("control:stop") is True
        link.detach()


# --- safety: interlock-override refused --------------------------------------


def test_opcua_limit_refused_before_send(tmp_path):
    with _FakeOpcUaServer(tmp_path) as server:
        link = bl.BodyLink(switches=ON, base=tmp_path)
        assert link.attach(
            _profile(server),
            credentials={"username": USER,
                          "password": PASSWORD})["ok"] is True
        # Beyond the profile's max (90) — enforce_limits refuses,
        # and the node never moves.
        sent = link.send_command({"kind": "joint",
                                  "joint": "shoulder_pan",
                                  "target_deg": 500})
        assert sent["ok"] is False
        assert server.read("shoulder_pan") == 0.0
        link.detach()


# --- link-drop -> stopped ------------------------------------------------------


def test_opcua_link_drop_stops_commands(tmp_path):
    with _FakeOpcUaServer(tmp_path) as server:
        link = bl.BodyLink(switches=ON, base=tmp_path)
        assert link.attach(
            _profile(server),
            credentials={"username": USER,
                          "password": PASSWORD})["ok"] is True
        # Kill the server mid-session: the next command must fail
        # (the link is dead) instead of moving a body nobody can
        # hear from.
        server._stop.set()
        server._thread.join(timeout=15.0)
        time.sleep(0.5)
        sent = link.send_command({"kind": "joint",
                                  "joint": "shoulder_pan",
                                  "target_deg": 10})
        assert sent["ok"] is False
        link.detach()


# --- remote never an automatic fallback ---------------------------------------


def test_opcua_never_auto_fallback(tmp_path):
    with _FakeOpcUaServer(tmp_path) as server:
        profile = _profile(server)
        profile["connection"]["type"] = "wifi-mqtt"
        profile["connection"]["fallback"] = ["opc-ua"]
        link = bl.BodyLink(switches=ON, base=tmp_path)
        result = link.attach(
            profile, credentials={"username": USER,
                                  "password": PASSWORD})
        assert result["ok"] is False
        assert "remote" in result["reason"].lower()
        assert link.status()["attached"] is False
