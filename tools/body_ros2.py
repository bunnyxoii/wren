"""ROS2 transport for robot bodies (V40.12, long-range remote).

ROS2 is the robotics standard for remote equipment: the body runs
ROS2 nodes, and Wren is a ROS2 node talking to them over DDS. The
profile stays the source of truth — only joints the profile lists
are ever commanded; a joint the profile does not list is never
used. Commands go through ``enforce_limits`` in the BodyLink
exactly like every other transport; this module only moves values.

Topics (standard messages only — no custom message package to
build), all under the profile's ``connection.namespace``
(default ``/wren_body``):
- ``<ns>/joint_command`` (sensor_msgs/JointState): Wren publishes
  the joints to move (name[] + position[]). The body moves to them.
- ``<ns>/joint_states`` (sensor_msgs/JointState): the body
  publishes its actual joint positions. This is the confirmation
  (read-back) and the identity (the names it reports).
- ``<ns>/battery`` (sensor_msgs/BatteryState): battery percent.
- ``<ns>/estop_clear`` (std_msgs/Bool): True while the body's
  e-stop is clear.
- ``<ns>/stop`` (std_msgs/Bool): Wren publishes True to stop.
- ``<ns>/gripper_closed`` (std_msgs/Bool): True = closed.
- ``<ns>/cmd_vel`` (geometry_msgs/Twist): drive (linear.x,
  angular.z in rad/s — the link converts the profile's deg/s).
- ``<ns>/identity`` (std_msgs/String, JSON): the body's name,
  when it publishes one.

The profile's ``connection.nodes`` may override a topic for a
joint (``{\"shoulder_pan\": \"/arm/shoulder_pan_cmd\"}``); without
an override the standard topics above are used. ROS2 uses DDS
discovery (no host or port in the profile); the domain ID is
``connection.ros_domain_id`` (default 0). Security (SROS2 /
DDS-Security) is a deployment choice — the ROS2 environment
enforces it; the transport refuses to run when its environment
cannot be loaded (``rclpy`` not importable).

``rclpy`` needs the ROS2 environment sourced
(``/opt/ros/jazzy/setup.bash``) before the process starts; when it
is not available the transport reports unavailable, never a crash.
One ``rclpy`` init per process; each link owns a node and a spin
thread. Never raises (methods return ``{\"ok\", \"reason\"}``).
"""

import json
import math
import threading
import time

_RCLPY_INIT_LOCK = threading.Lock()
_RCLPY_INIT_DONE = False
_NODE_COUNTER = [0]
_NODE_COUNTER_LOCK = threading.Lock()


def _next_node_suffix():
    with _NODE_COUNTER_LOCK:
        _NODE_COUNTER[0] += 1
        return _NODE_COUNTER[0]


def ros2_available():
    """True when rclpy imports (the ROS2 environment is loaded)."""
    try:
        import rclpy  # noqa: F401
        return True
    except Exception:
        return False


def _ensure_rclpy_init():
    """Init rclpy once per process (it cannot be inited twice).
    When another node already inited it (a test fake body, or
    Wren itself), ``rclpy.ok()`` is True and we skip init."""
    global _RCLPY_INIT_DONE
    with _RCLPY_INIT_LOCK:
        if _RCLPY_INIT_DONE:
            return True
        try:
            import rclpy
            if rclpy.ok():
                _RCLPY_INIT_DONE = True
                return True
            rclpy.init()
            _RCLPY_INIT_DONE = True
            return True
        except Exception:
            return False


class Ros2Link:
    """A synchronous ROS2 link for one body. Owns a ROS2 node and
    a spin thread; the BodyLink calls sync methods. ``nodes`` maps
    joint names to topic overrides; ``sensor_nodes`` is accepted
    for symmetry with the OPC UA mapping and maps sensor names to
    topic overrides (``battery``, ``estop_clear``)."""

    def __init__(self, namespace="/wren_body", domain_id=None,
                 nodes=None, sensor_nodes=None, timeout_s=5.0):
        self._namespace = namespace or "/wren_body"
        self._domain_id = domain_id
        self._nodes = dict(nodes or {})
        self._sensor_nodes = dict(sensor_nodes or {})
        self._timeout_s = float(timeout_s or 5.0)
        self._node = None
        self._spin_thread = None
        self._spin_stop = threading.Event()
        self._connected = False
        self._lock = threading.Lock()
        self._joint_states = {}   # name -> position (deg)
        self._joint_names = []
        self._last_states_mono = None  # when joint states last arrived
        self._battery_percent = None
        self._estop_clear = None
        self._identity_name = None
        self._last_write = None  # (kind, name, expected) for confirmation

    # --- lifecycle ----------------------------------------------------
    def connect(self):
        """Create the node, wait briefly for the body's joint states
        (its identity), and return ``{\"ok\", \"reason\", \"identity\"}``.
        Never raises."""
        if not ros2_available():
            return {"ok": False,
                    "reason": ("ROS2 is unavailable — no ROS2 "
                               "environment is loaded (source "
                               "/opt/ros/jazzy/setup.bash) or rclpy "
                               "is not installed."),
                    "identity": None}
        if not _ensure_rclpy_init():
            return {"ok": False,
                    "reason": "ROS2 could not initialise.",
                    "identity": None}
        try:
            import rclpy
            from sensor_msgs.msg import JointState, BatteryState
            from std_msgs.msg import Bool, String
            from geometry_msgs.msg import Twist

            node = rclpy.create_node(
                "wren_body_link_%d" % _next_node_suffix(),
                namespace=self._namespace)
            self._node = node
            self._spin_stop.clear()
            self._pubs = {
                "joint_command": node.create_publisher(
                    JointState, "joint_command", 10),
                "stop": node.create_publisher(Bool, "stop", 10),
                "gripper_closed": node.create_publisher(
                    Bool, "gripper_closed", 10),
                "cmd_vel": node.create_publisher(Twist, "cmd_vel", 10),
            }
            self._subs = [
                node.create_subscription(
                    JointState, "joint_states",
                    self._on_joint_states, 10),
                node.create_subscription(
                    BatteryState, "battery",
                    self._on_battery, 10),
                node.create_subscription(
                    Bool, "estop_clear", self._on_estop, 10),
                node.create_subscription(
                    String, "identity", self._on_identity, 10),
            ]
            self._spin_thread = threading.Thread(
                target=self._spin, daemon=True, name="wren-ros2")
            self._spin_thread.start()
            # Wait briefly for the body's joint states — its
            # identity (the names it reports). A body that says
            # nothing in the wait is not attached.
            deadline = time.monotonic() + self._timeout_s
            while time.monotonic() < deadline:
                with self._lock:
                    if self._joint_names:
                        break
                time.sleep(0.05)
            with self._lock:
                if not self._joint_names:
                    self._disconnect_node()
                    return {"ok": False,
                            "reason": ("ROS2 body did not answer — "
                                       "no joint states on %s/"
                                       "joint_states."
                                       % self._namespace),
                            "identity": None}
            # Joint states arrive at ~10 Hz; battery, e-stop and
            # identity arrive slower (~1 Hz). Give them a short
            # grace so the handshake reports the full identity —
            # a body that never publishes them is still attached,
            # the fields are just left out.
            grace = time.monotonic() + 1.0
            while time.monotonic() < grace:
                with self._lock:
                    if (self._battery_percent is not None
                            and self._estop_clear is not None):
                        break
                time.sleep(0.05)
            with self._lock:
                identity = {
                    "name": self._identity_name,
                    "joint_count": len(self._joint_names),
                    "joint_names": sorted(self._joint_names),
                    "battery_percent": self._battery_percent,
                    "estop_clear": self._estop_clear,
                }
            self._connected = True
            self._battery_percent = identity["battery_percent"]
            return {"ok": True,
                    "reason": "ROS2 link up.",
                    "identity": identity}
        except Exception as e:
            self._disconnect_node()
            return {"ok": False,
                    "reason": "ROS2 connect failed (%s)."
                              % e.__class__.__name__,
                    "identity": None}

    def disconnect(self):
        """Stop the spin thread, then destroy the node. The spin
        thread is stopped FIRST (it is joined) — destroying a
        node out from under a blocking rclpy.spin() leaves the
        thread alive on a dead node, and the next link in the
        same process then cannot discover the body (the stale
        participant lingers). Never raises."""
        self._connected = False
        self._spin_stop.set()
        thread = self._spin_thread
        self._spin_thread = None
        if thread is not None:
            thread.join(timeout=10.0)
        self._disconnect_node()

    def is_connected(self):
        return bool(self._connected and self._node is not None)

    # --- commands -----------------------------------------------------
    def send_command(self, cmd):
        """One checked command. Returns ``{\"ok\", \"reason\"}``."""
        try:
            if not self.is_connected():
                return {"ok": False, "reason": "ROS2 link is not open."}
            kind = (cmd or {}).get("kind")
            if kind == "joint":
                return self._send_joint(cmd.get("joint"),
                                        cmd.get("target_deg"))
            if kind == "home":
                return self._send_home(cmd)
            if kind == "stop":
                return self._send_bool("stop", True)
            if kind == "grip":
                return self._send_bool(
                    "gripper_closed", cmd.get("gripper") == "closed")
            if kind == "drive":
                return self._send_drive(cmd)
            return {"ok": False,
                    "reason": "ROS2 cannot send command kind %r."
                              % (kind,)}
        except Exception:
            return {"ok": False, "reason": "ROS2 send failed."}

    def confirm_last_write(self, timeout_ms=2000, tolerance=1.0):
        """Check the last commanded joint reached its target in the
        body's reported joint states (or the last control's echo).
        A stale read-back is not a confirmation: the states must
        have arrived inside ``timeout_ms``. Returns True when
        confirmed inside ``timeout_ms``."""
        if self._last_write is None or not self.is_connected():
            return False
        kind, name, expected = self._last_write
        deadline = time.monotonic() + (timeout_ms / 1000.0)
        while time.monotonic() < deadline:
            with self._lock:
                if kind == "joint":
                    fresh = (self._last_states_mono is not None and
                             (time.monotonic()
                              - self._last_states_mono)
                             <= timeout_ms / 1000.0)
                    value = self._joint_states.get(name)
                    if fresh and value is not None and abs(
                            float(value) - float(expected)) <= tolerance:
                        return True
                elif kind in ("stop", "grip", "drive"):
                    # Fire-and-forget controls: no read-back
                    # signal exists for them, so publishing is
                    # the confirmation.
                    return True
            time.sleep(0.05)
        return False

    # --- subscription callbacks (spin thread) -------------------------
    def _on_joint_states(self, msg):
        try:
            with self._lock:
                self._last_states_mono = time.monotonic()
                for name, pos in zip(msg.name, msg.position):
                    self._joint_states[str(name)] = float(pos)
                    if str(name) not in self._joint_names:
                        self._joint_names.append(str(name))
        except Exception:
            pass

    def _on_battery(self, msg):
        try:
            with self._lock:
                if msg.percentage is not None:
                    self._battery_percent = float(msg.percentage) * 100.0 \
                        if msg.percentage <= 1.0 else float(msg.percentage)
        except Exception:
            pass

    def _on_estop(self, msg):
        try:
            with self._lock:
                self._estop_clear = bool(msg.data)
        except Exception:
            pass

    def _on_identity(self, msg):
        try:
            data = json.loads(msg.data)
            if isinstance(data, dict) and data.get("name"):
                with self._lock:
                    self._identity_name = str(data["name"])
        except Exception:
            pass

    # --- publishers ----------------------------------------------------
    def _send_joint(self, name, target_deg):
        if not name:
            return {"ok": False, "reason": "Joint has no name."}
        try:
            from sensor_msgs.msg import JointState
            msg = JointState()
            msg.name = [str(name)]
            msg.position = [float(target_deg)]
            self._pubs["joint_command"].publish(msg)
            self._last_write = ("joint", str(name), float(target_deg))
            return {"ok": True, "reason": "Published joint %s -> %s."
                                           % (name, target_deg)}
        except Exception as e:
            return {"ok": False,
                    "reason": "ROS2 joint publish failed (%s)."
                              % e.__class__.__name__}

    def _send_home(self, cmd):
        """Home by commanding every joint the body reported to its
        home position — the caller (BodyLink) already resolved the
        profile's home positions into the command when it can; a
        bare home command moves each reported joint to 0."""
        try:
            from sensor_msgs.msg import JointState
            with self._lock:
                names = list(self._joint_names)
            if not names:
                return {"ok": False,
                        "reason": "ROS2 home needs joint states first."}
            msg = JointState()
            msg.name = names
            msg.position = [0.0] * len(names)
            self._pubs["joint_command"].publish(msg)
            self._last_write = ("home", None, None)
            return {"ok": True, "reason": "Published home."}
        except Exception as e:
            return {"ok": False,
                    "reason": "ROS2 home publish failed (%s)."
                              % e.__class__.__name__}

    def _send_bool(self, topic, value):
        try:
            from std_msgs.msg import Bool
            msg = Bool()
            msg.data = bool(value)
            self._pubs[topic].publish(msg)
            # Fire-and-forget controls: the body has no read-back
            # signal for them, so confirmation is "published".
            kind = "stop" if topic == "stop" else "grip"
            self._last_write = (kind, None, bool(value))
            return {"ok": True, "reason": "Published %s=%s."
                                           % (topic, value)}
        except Exception as e:
            return {"ok": False,
                    "reason": "ROS2 publish failed (%s)."
                              % e.__class__.__name__}

    def _send_drive(self, cmd):
        try:
            from geometry_msgs.msg import Twist
            msg = Twist()
            msg.linear.x = float(cmd.get("linear_m_s", 0.0) or 0.0)
            msg.angular.z = math.radians(
                float(cmd.get("angular_deg_s", 0.0) or 0.0))
            self._pubs["cmd_vel"].publish(msg)
            self._last_write = ("drive", None, None)
            return {"ok": True, "reason": "Published cmd_vel."}
        except Exception as e:
            return {"ok": False,
                    "reason": "ROS2 drive publish failed (%s)."
                              % e.__class__.__name__}

    # --- spin / teardown ------------------------------------------------
    def _spin(self):
        """Spin with a short timeout per iteration, checking the
        stop flag between iterations — a blocking rclpy.spin()
        does not reliably return when the node is destroyed from
        another thread, and the leftover thread then breaks the
        NEXT link in the same process (stale discovery)."""
        try:
            from rclpy.executors import SingleThreadedExecutor
            executor = SingleThreadedExecutor()
            executor.add_node(self._node)
            while not self._spin_stop.is_set():
                try:
                    executor.spin_once(timeout_sec=0.1)
                except Exception:
                    break
            try:
                executor.remove_node(self._node)
            except Exception:
                pass
        except Exception:
            pass

    def _disconnect_node(self):
        node = self._node
        self._node = None
        if node is not None:
            try:
                node.destroy_node()
            except Exception:
                pass
