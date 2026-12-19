"""Body audit fixes: brain body door, simulated-vs-real,
GUI transport selection, honest handshake-only transports,
real heartbeat, safety contents. Tmp/stub only."""

import sys
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from tools import body_action as ba  # noqa: E402
from tools import body_link as bl  # noqa: E402
from tools import body_profile as bp  # noqa: E402
from tools import body_safety as bs  # noqa: E402
from tools import do_channel as dc  # noqa: E402

ON = {"master": True, "body_control": True}
PROFILE = {
    "name": "testbody",
    "limbs": [{"name": "arm", "joints": [
        {"name": "elbow", "servo_id": 1, "min_deg": -90,
         "max_deg": 90, "home_deg": 0, "max_speed_deg_s": 30}]}],
    "safety": {"max_tool_speed_mm_s": 100, "max_grip_force_n": 10,
               "max_joint_step_deg": 90, "max_tilt_deg": 20,
               "human_must_be_present": True},
    "home": {"arm_deg": [0]},
}


class _Link:
    def __init__(self):
        self.sent = []

    def send_command(self, cmd):
        self.sent.append(dict(cmd))
        return {"ok": True, "reason": "sent", "command": cmd}


@pytest.fixture(autouse=True)
def _present(monkeypatch):
    monkeypatch.setattr(bs, "human_present_gate", lambda: True)
    yield
    ba.clear_attached()


def test_brain_body_door_gates():
    link = _Link()
    out = ba.execute("joint elbow 40", switches=ON, link=link,
                     profile=PROFILE)
    assert out["ok"] and link.sent[0]["target_deg"] == 40
    # OFF means cannot use; non-owner never moves it.
    assert not ba.execute("home", switches={"body_control": False},
                          link=link, profile=PROFILE)["ok"]
    assert not ba.execute("home", switches=ON, link=link,
                          profile=PROFILE,
                          speaker_is_owner=False)["ok"]
    assert len(link.sent) == 1
    # Unknown command refused, never guessed.
    assert not ba.execute("dance", switches=ON, link=link,
                          profile=PROFILE)["ok"]


def test_body_door_human_presence_and_simulated_label(monkeypatch):
    monkeypatch.setattr(bs, "human_present_gate", lambda: False)
    out = ba.execute("home", switches=ON, link=_Link(),
                     profile=PROFILE)
    assert not out["ok"] and out.get("needs_you")
    monkeypatch.setattr(bs, "human_present_gate", lambda: True)
    fake = bl.FakeBodyLink(switches=ON)
    template = bp.known_body_template("xlerobot")
    assert fake.attach(template)["ok"]
    out = ba.execute("home", switches=ON, link=fake,
                     profile=dict(template, _simulated=True))
    assert out["simulated"] and "simulated" in out["observation"]
    lines = bp.capability_lines(
        dict(PROFILE, _simulated=True,
             sensors=[{"type": "imu"}]),
        switches=ON)
    assert any("SIMULATED" in line for line in lines)


def test_do_channel_has_body_action():
    names = [a["name"] for a in dc.DIRECT_ACTIONS]
    assert "body" in names
    link = _Link()
    out = dc._run_body({"command": "home"},
                       {"switches": ON, "body_link": link,
                        "body_profile": PROFILE,
                        "speaker_is_owner": True})
    assert out["ok"] and link.sent == [{"kind": "home"}]


def test_chat_door():
    ba.set_attached(_Link(), PROFILE, simulated=True)
    reply = ba.handle_chat_turn("body: home", switches=ON)
    assert "simulated" in reply
    assert ba.handle_chat_turn("hello there", switches=ON) is None


def test_real_heartbeat_must_query_body():
    link = bl.BodyLink(switches=ON)
    link._attached = True
    link._profile = PROFILE
    link._transport = "wifi-mqtt"  # handshake-only: cannot prove
    assert link.heartbeat() is False
    assert link._link_dead is True
    # OPC UA: readback decides.
    class _Opc:
        def __init__(self, value):
            self.value = value

        def read_joint(self, name):
            return self.value

        def is_connected(self):
            return True
    link2 = bl.BodyLink(switches=ON)
    link2._attached = True
    link2._profile = PROFILE
    link2._transport = "opc-ua"
    link2._opcua = _Opc(12.0)
    assert link2.heartbeat() is True
    assert link2.positions() == {"elbow": 12.0}
    link2._opcua = _Opc(None)
    assert link2.heartbeat() is False


def test_handshake_only_transport_honest():
    link = bl.BodyLink(switches=ON)
    link._transport = "bluetooth"
    out = link._send_to_body({"kind": "home"})
    assert not out["ok"] and "cannot send" in out["reason"]


def test_credentials_resolve_from_env_only():
    profile = {"connection": {"auth": {
        "username_ref": "secure-store:body/u",
        "password_ref": "secure-store:body/p"}}}
    env = {"WREN_BODY_USERNAME": "u1", "WREN_BODY_PASSWORD": "p1"}
    assert bl.resolve_credentials(profile, environ=env) == {
        "username": "u1", "password": "p1"}
    assert bl.resolve_credentials({}, environ=env) == {}


def test_safety_negative_and_home_limits():
    cmd, why = bs.enforce_limits(
        PROFILE, {"kind": "joint", "joint": "elbow",
                  "target_deg": 10, "speed_deg_s": -5})
    assert cmd is None and "negative" in why
    cmd, why = bs.enforce_limits(
        PROFILE, {"kind": "grip", "force_n": -1})
    assert cmd is None
    tight = dict(PROFILE, safety=dict(
        PROFILE["safety"], max_joint_step_deg=10))
    cmd, why = bs.enforce_limits(tight, {"kind": "home"},
                                 current={"elbow": 80})
    assert cmd is None and "safe step" in why
    bad_home = dict(PROFILE, home={"arm_deg": [999]})
    cmd, why = bs.enforce_limits(bad_home, {"kind": "home"})
    assert cmd is None and "outside" in why


def test_profile_validation_contents():
    profile = bp.known_body_template("xlerobot")
    assert profile["safety"]["max_tilt_deg"] == 20
    bad = dict(profile)
    bad["safety"] = dict(profile["safety"], max_tilt_deg=999)
    assert any("max_tilt_deg" in e
               for e in bp.validate_profile(bad))
