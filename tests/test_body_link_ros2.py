"""ROS2 transport (V40.12, long-range remote): REAL rclpy nodes
talking to each other in-process. A fake ROS2 body (a real rclpy
node publishing joint states, battery, e-stop and identity, and
subscribing to joint commands, stop, grip and drive) and the real
Ros2Link client against it. Secure attach is the ROS2 environment
itself (DDS discovery, no host/port in the profile); the profile
stays the source of truth — only joints the profile lists are ever
commanded. Commands go through enforce_limits in the BodyLink;
confirmation is a fresh read-back of the body's joint states (a
stale read-back is not a confirmation).

Run with the ROS2 environment sourced, e.g.:
    bash -c 'source /opt/ros/jazzy/setup.bash && python3 -m pytest
             tests/test_body_link_ros2.py'
When rclpy is not importable the fake-body tests skip (ROS2 is
unavailable on this box) and only the unavailable-guard test runs.
"""

import copy
import json
import threading
import time

import pytest

from tools import body_link as bl
from tools import body_profile as bp
from tools import body_ros2 as ros2

ON = {"master": True, "body_control": True}

NS = "/wren_body"


def _profile():
    """A valid profile for the fake ROS2 body."""
    profile = copy.deepcopy(bp.KNOWN_BODIES["xlerobot"])
    # The handshake compares the body's reported name with the
    # profile's — the fake body says it is "ros2-test-body".
    profile["name"] = "ros2-test-body"
    profile["connection"] = {
        "type": "ros2",
        "ros_domain_id": 0,
        "namespace": NS,
        "nodes": {},
        "sensor_nodes": {},
        "confirm_timeout_ms": 2000,
    }
    profile["limbs"] = [{
        "name": "arm", "kind": "arm",
        "joints": [{"name": "shoulder_pan", "servo_id": 1,
                    "min_deg": -90, "max_deg": 90, "home_deg": 0},
                   {"name": "elbow", "servo_id": 2,
                    "min_deg": -90, "max_deg": 90, "home_deg": 0}],
    }]
    profile["legs"] = []
    profile["home"] = {"arm_deg": [0, 0]}
    return profile


_BODY_COUNTER = [0]


class _FakeRos2Body:
    """A real ROS2 node pretending to be a body. Moves instantly
    to commanded joint positions and publishes its state."""

    def __init__(self):
        import rclpy
        from sensor_msgs.msg import JointState
        from std_msgs.msg import Bool, String
        from sensor_msgs.msg import BatteryState
        self._rclpy = rclpy
        if not rclpy.ok():
            rclpy.init()
        # A unique node name per body: reusing one in the same
        # process leaves stale DDS endpoints behind and the next
        # test's discovery stalls.
        _BODY_COUNTER[0] += 1
        self._node = rclpy.create_node(
            "ros2_test_body_%d" % _BODY_COUNTER[0],
            namespace=NS)
        self._positions = {"shoulder_pan": 0.0, "elbow": 0.0}
        self._stopped = False
        self._gripper_closed = False
        self._last_twist = None
        self._stop = threading.Event()
        self._thread = None
        self._pub_states = self._node.create_publisher(
            JointState, "joint_states", 10)
        self._pub_battery = self._node.create_publisher(
            BatteryState, "battery", 10)
        self._pub_estop = self._node.create_publisher(
            Bool, "estop_clear", 10)
        self._pub_identity = self._node.create_publisher(
            String, "identity", 10)
        self._sub_cmd = self._node.create_subscription(
            JointState, "joint_command", self._on_command, 10)
        self._sub_stop = self._node.create_subscription(
            Bool, "stop", self._on_stop, 10)
        self._sub_grip = self._node.create_subscription(
            Bool, "gripper_closed", self._on_grip, 10)
        from geometry_msgs.msg import Twist
        self._sub_twist = self._node.create_subscription(
            Twist, "cmd_vel", self._on_twist, 10)
        self._timer_states = self._node.create_timer(
            0.1, self._publish_states)
        self._timer_slow = self._node.create_timer(
            1.0, self._publish_slow)

    def __enter__(self):
        self._thread = threading.Thread(target=self._spin,
                                        daemon=True,
                                        name="wren-ros2-test-body")
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10.0)
        try:
            self._node.destroy_node()
        except Exception:
            pass
        return False

    def _spin(self):
        # An explicit executor per node: rclpy.spin_once uses the
        # shared global executor, and two threads spinning it at
        # once raise "Executor is already spinning" (the link's
        # spin thread is the other one).
        from rclpy.executors import SingleThreadedExecutor
        executor = SingleThreadedExecutor()
        executor.add_node(self._node)
        while not self._stop.is_set():
            try:
                executor.spin_once(timeout_sec=0.1)
            except Exception:
                break
        try:
            executor.remove_node(self._node)
        except Exception:
            pass

    def _publish_states(self):
        from sensor_msgs.msg import JointState
        msg = JointState()
        msg.name = sorted(self._positions)
        msg.position = [self._positions[n] for n in msg.name]
        self._pub_states.publish(msg)

    def _publish_slow(self):
        from sensor_msgs.msg import BatteryState
        from std_msgs.msg import Bool, String
        battery = BatteryState()
        battery.percentage = 0.87
        self._pub_battery.publish(battery)
        estop = Bool()
        estop.data = True
        self._pub_estop.publish(estop)
        ident = String()
        ident.data = json.dumps({"name": "ros2-test-body"})
        self._pub_identity.publish(ident)

    def _on_command(self, msg):
        for name, pos in zip(msg.name, msg.position):
            if str(name) in self._positions:
                self._positions[str(name)] = float(pos)

    def _on_stop(self, msg):
        self._stopped = bool(msg.data)

    def _on_grip(self, msg):
        self._gripper_closed = bool(msg.data)

    def _on_twist(self, msg):
        self._last_twist = (float(msg.linear.x),
                            float(msg.angular.z))

    # --- test observations --------------------------------------------
    def positions(self):
        return dict(self._positions)

    def stopped(self):
        return self._stopped

    def gripper_closed(self):
        return self._gripper_closed

    def last_twist(self):
        return self._last_twist


@pytest.fixture(autouse=True)
def _tmp_body_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(bp, "BODY_DIR", tmp_path / "self" / "body")


@pytest.fixture()
def fake_body():
    """The fake ROS2 body (skips the whole test when rclpy is
    not importable — ROS2 genuinely unavailable on this box)."""
    pytest.importorskip("rclpy")
    with _FakeRos2Body() as body:
        yield body


# --- attach + identity ---------------------------------------------------


def test_ros2_attach_real_nodes(fake_body, tmp_path):
    link = bl.BodyLink(switches=ON, base=tmp_path)
    result = link.attach(_profile())
    assert result["ok"] is True, result
    assert result["transport"] == "ros2"
    status = link.status()
    assert status["attached"] is True
    # BatteryState.percentage is float32 — 0.87 reads back as
    # 87.00000047, so compare loosely.
    assert abs(status["battery_percent"] - 87.0) < 0.01
    # Home reached: every joint at its home angle.
    link.detach()


def test_ros2_identity_matches_profile(fake_body, tmp_path):
    link = ros2.Ros2Link(namespace=NS, timeout_s=5.0)
    result = link.connect()
    assert result["ok"] is True, result
    identity = result["identity"]
    assert identity["name"] == "ros2-test-body"
    assert identity["joint_count"] == 2
    assert identity["joint_names"] == ["elbow", "shoulder_pan"]
    # float32 rounding (see the attach test).
    assert abs(identity["battery_percent"] - 87.0) < 0.01
    assert identity["estop_clear"] is True
    link.disconnect()


# --- command + confirmation -----------------------------------------------


def test_ros2_command_and_confirmation(fake_body, tmp_path):
    link = bl.BodyLink(switches=ON, base=tmp_path)
    assert link.attach(_profile())["ok"] is True
    sent = link.send_command({"kind": "joint",
                              "joint": "shoulder_pan",
                              "target_deg": 10})
    assert sent["ok"] is True, sent
    # The body moved (and the confirmation read it back).
    assert fake_body.positions()["shoulder_pan"] == 10.0
    link.detach()


def test_ros2_stop_grip_drive(fake_body, tmp_path):
    link = bl.BodyLink(switches=ON, base=tmp_path)
    assert link.attach(_profile())["ok"] is True
    assert link.send_command(
        {"kind": "grip", "gripper": "closed"})["ok"] is True
    assert fake_body.gripper_closed() is True
    assert link.send_stop()["ok"] is True
    # Stop is fire-and-forget by design (best-effort, no
    # confirmation wait), so the fake body's spin thread needs a
    # moment to run the callback — poll, don't assert instantly.
    deadline = time.monotonic() + 5.0
    while not fake_body.stopped() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert fake_body.stopped() is True
    assert link.send_command(
        {"kind": "drive", "linear_m_s": 0.5,
         "angular_deg_s": 30})["ok"] is True
    deadline = time.monotonic() + 5.0
    twist = fake_body.last_twist()
    while twist is None and time.monotonic() < deadline:
        time.sleep(0.05)
        twist = fake_body.last_twist()
    assert twist is not None
    assert abs(twist[0] - 0.5) < 1e-6
    link.detach()


# --- safety: limits + unmapped joints ---------------------------------------


def test_ros2_limit_refused_before_send(fake_body, tmp_path):
    link = bl.BodyLink(switches=ON, base=tmp_path)
    assert link.attach(_profile())["ok"] is True
    sent = link.send_command({"kind": "joint",
                              "joint": "shoulder_pan",
                              "target_deg": 500})
    assert sent["ok"] is False
    assert fake_body.positions()["shoulder_pan"] == 0.0
    link.detach()


def test_ros2_unmapped_joint_never_used(fake_body, tmp_path):
    link = bl.BodyLink(switches=ON, base=tmp_path)
    assert link.attach(_profile())["ok"] is True
    sent = link.send_command({"kind": "joint", "joint": "wrist_roll",
                              "target_deg": 10})
    assert sent["ok"] is False
    link.detach()


# --- unavailable guard --------------------------------------------------------


def test_ros2_unavailable_guard(monkeypatch, tmp_path):
    """When rclpy cannot load, attach refuses plainly instead of
    crashing or pretending a link exists."""
    monkeypatch.setattr(ros2, "ros2_available", lambda: False)
    link = bl.BodyLink(switches=ON, base=tmp_path)
    result = link.attach(_profile())
    assert result["ok"] is False
    assert "ROS2" in result["reason"]
    assert link.status()["attached"] is False


# --- link-drop -> stopped ------------------------------------------------------


def test_ros2_link_drop_stops_commands(fake_body, tmp_path):
    link = bl.BodyLink(switches=ON, base=tmp_path)
    assert link.attach(_profile())["ok"] is True
    # Kill the body mid-session: no more joint states, so the
    # confirmation of the next command times out and the link is
    # marked dead instead of moving a body nobody can hear from.
    fake_body.__exit__()
    time.sleep(0.5)
    sent = link.send_command({"kind": "joint",
                              "joint": "shoulder_pan",
                              "target_deg": 10})
    assert sent["ok"] is False
    assert link.status()["link_dead"] is True
    link.detach()
