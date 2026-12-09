"""Body link (V40.11 — Robot Body, Wave A): attach handshake,
fallback order, fake-link heartbeat/dead detection, and the
remote rules — explicit only, encrypted + authenticated, and
confirmation-aware."""

import copy
import time

import pytest

from tools import body_link as bl
from tools import body_profile as bp

ON = {"master": True, "body_control": True}
OFF = {"master": True, "body_control": False}


@pytest.fixture(autouse=True)
def _tmp_body_dir(tmp_path, monkeypatch):
    # Safety-event logging (ledger + safety.log) derives its
    # root from BODY_DIR — point it at a fake tree so test
    # runs never touch the real self/.
    monkeypatch.setattr(bp, "BODY_DIR", tmp_path / "self" / "body")


def _xlerobot():
    return copy.deepcopy(bp.KNOWN_BODIES["xlerobot"])


def _remote():
    return copy.deepcopy(bp.KNOWN_BODIES["remote-arm"])


class FailFirstFake(bl.FakeBodyLink):
    """A fake whose first transport fails, so fallback order
    can be watched."""

    def __init__(self, fail_transport, **kw):
        super().__init__(**kw)
        self._fail_transport = fail_transport

    def _connect_transport(self, profile, transport,
                           credentials=None):
        if transport == self._fail_transport:
            return {"ok": False,
                    "reason": "Simulated %s failure." % transport,
                    "transport": None, "identity": None}
        return super()._connect_transport(profile, transport,
                                          credentials)


# --- attach handshake ---------------------------------------------------


def test_attach_fake_match_goes_home(tmp_path):
    link = bl.FakeBodyLink(switches=ON, base=tmp_path)
    result = link.attach(_xlerobot())
    assert result["ok"] is True
    assert result["transport"] == "wifi-mqtt"
    status = link.status()
    assert status["attached"] is True
    assert status["heartbeat_alive"] is True
    assert status["battery_percent"] == 87
    # Home reached: every joint at its home angle.
    positions = link.positions()
    assert positions["shoulder_pan"] == 0
    assert positions["elbow"] == 90


def test_attach_refused_when_body_control_off(tmp_path):
    link = bl.FakeBodyLink(switches=OFF, base=tmp_path)
    result = link.attach(_xlerobot())
    assert result["ok"] is False
    assert "OFF" in result["reason"]
    assert link.status()["attached"] is False


def test_attach_refused_when_master_off(tmp_path):
    link = bl.FakeBodyLink(switches={"master": False,
                                     "body_control": True},
                           base=tmp_path)
    assert link.attach(_xlerobot())["ok"] is False


def test_attach_refused_for_invalid_profile(tmp_path):
    link = bl.FakeBodyLink(switches=ON, base=tmp_path)
    profile = _xlerobot()
    profile["safety"]["max_tool_speed_mm_s"] = 999
    result = link.attach(profile)
    assert result["ok"] is False
    assert "not valid" in result["reason"]


def test_attach_mismatch_joint_count_refuses(tmp_path):
    # The real body has one arm (same name, fewer joints);
    # the profile says two — the count check must refuse.
    real = copy.deepcopy(bp.KNOWN_BODIES["so-101"])
    real["name"] = "XLeRobot"
    link = bl.FakeBodyLink(body_profile=real, switches=ON,
                           base=tmp_path)
    result = link.attach(_xlerobot())
    assert result["ok"] is False
    assert "joint" in result["reason"].lower()
    assert link.status()["attached"] is False


def test_attach_mismatch_name_refuses(tmp_path):
    real = copy.deepcopy(bp.KNOWN_BODIES["so-101"])
    real["name"] = "Somebody Else"
    link = bl.FakeBodyLink(body_profile=real, switches=ON,
                           base=tmp_path)
    profile = copy.deepcopy(bp.KNOWN_BODIES["so-101"])
    result = link.attach(profile)
    assert result["ok"] is False
    assert "Somebody Else" in result["reason"]


def test_attach_twice_is_idempotent(tmp_path):
    link = bl.FakeBodyLink(switches=ON, base=tmp_path)
    assert link.attach(_xlerobot())["ok"] is True
    again = link.attach(_xlerobot())
    assert again["ok"] is True
    assert "Already attached" in again["reason"]


def test_detach_clears_state(tmp_path):
    link = bl.FakeBodyLink(switches=ON, base=tmp_path)
    link.attach(_xlerobot())
    assert link.detach()["ok"] is True
    assert link.status()["attached"] is False
    assert link.detach()["ok"] is True  # idempotent


def test_send_command_moves_joint(tmp_path):
    link = bl.FakeBodyLink(switches=ON, base=tmp_path)
    link.attach(_xlerobot())
    result = link.send_command(
        {"kind": "joint", "joint": "elbow", "target_deg": 80,
         "speed_deg_s": 30})
    assert result["ok"] is True
    assert link.positions()["elbow"] == 80


def test_send_command_refuses_over_limits(tmp_path):
    link = bl.FakeBodyLink(switches=ON, base=tmp_path)
    link.attach(_xlerobot())
    result = link.send_command(
        {"kind": "joint", "joint": "elbow", "target_deg": 80,
         "speed_deg_s": 300})
    assert result["ok"] is False
    assert link.positions()["elbow"] == 90  # home, unmoved


def test_send_command_when_not_attached(tmp_path):
    link = bl.FakeBodyLink(switches=ON, base=tmp_path)
    result = link.send_command(
        {"kind": "joint", "joint": "elbow", "target_deg": 80})
    assert result["ok"] is False
    assert "Not attached" in result["reason"]


# --- fallback order -------------------------------------------------------


def test_fallback_order_tries_primary_first_then_list(tmp_path):
    profile = _xlerobot()
    profile["connection"]["fallback"] = ["bluetooth", "usb"]
    link = FailFirstFake("wifi-mqtt", switches=ON, base=tmp_path)
    result = link.attach(profile)
    assert result["ok"] is True
    assert result["transport"] == "bluetooth"


def test_fallback_skips_unavailable_transports(tmp_path):
    # The base link has no libraries and no hardware: every
    # transport reports unavailable, never a crash.
    link = bl.BodyLink(switches=ON, base=tmp_path)
    result = link.attach(_xlerobot())
    assert result["ok"] is False
    assert "Could not reach" in result["reason"]


def test_connect_with_fallback_reports_attempted(tmp_path):
    profile = _xlerobot()
    profile["connection"]["fallback"] = ["bluetooth", "usb"]
    link = FailFirstFake("wifi-mqtt", switches=ON, base=tmp_path)
    result = link.connect_with_fallback(profile)
    assert result["ok"] is True
    assert result["attempted"] == ["wifi-mqtt", "bluetooth"]
    assert result["remote_skipped"] is False


# --- heartbeat / watchdog ---------------------------------------------------


def test_heartbeat_alive_then_dead_after_300ms(tmp_path):
    link = bl.FakeBodyLink(switches=ON, base=tmp_path)
    link.attach(_xlerobot())
    assert link.status()["heartbeat_alive"] is True
    time.sleep(0.35)
    status = link.status()
    assert status["heartbeat_alive"] is False
    assert status["last_seen_ms"] >= 300
    # A heartbeat brings it back.
    assert link.heartbeat() is True
    assert link.status()["heartbeat_alive"] is True


def test_send_command_refused_when_link_dead(tmp_path):
    link = bl.FakeBodyLink(switches=ON, base=tmp_path)
    link.attach(_xlerobot())
    time.sleep(0.35)
    result = link.send_command(
        {"kind": "joint", "joint": "elbow", "target_deg": 80})
    assert result["ok"] is False
    assert "dead" in result["reason"].lower()
    assert link.status()["link_dead"] is True


# --- remote: explicit only, encrypted + authenticated -----------------------


def test_remote_attach_explicit_ok(tmp_path):
    link = bl.FakeBodyLink(switches=ON, base=tmp_path)
    result = link.attach(_remote())
    assert result["ok"] is True
    assert result["transport"] == "remote-tls"
    assert link.status()["attached"] is True


def test_remote_attach_plaintext_refused(tmp_path):
    link = bl.FakeBodyLink(switches=ON, base=tmp_path)
    profile = _remote()
    profile["connection"]["tls"] = False
    result = link.attach(profile)
    assert result["ok"] is False
    assert "TLS" in result["reason"] or "encrypt" in result["reason"]
    assert link.status()["attached"] is False


def test_remote_attach_without_tls_field_refused(tmp_path):
    link = bl.FakeBodyLink(switches=ON, base=tmp_path)
    profile = _remote()
    del profile["connection"]["tls"]
    assert link.attach(profile)["ok"] is False


def test_remote_attach_without_auth_refused(tmp_path):
    link = bl.FakeBodyLink(switches=ON, base=tmp_path)
    profile = _remote()
    del profile["connection"]["auth"]
    result = link.attach(profile)
    assert result["ok"] is False
    assert "auth" in result["reason"].lower()


def test_remote_attach_plaintext_secret_refused(tmp_path):
    link = bl.FakeBodyLink(switches=ON, base=tmp_path)
    profile = _remote()
    profile["connection"]["auth"] = {"method": "token",
                                     "token": "abc123"}
    result = link.attach(profile)
    assert result["ok"] is False
    assert "plaintext" in result["reason"]


def test_remote_never_reached_by_automatic_fallback(tmp_path):
    # Local profile, remote listed as a fallback, primary down:
    # the fallback must skip remote and use bluetooth instead.
    profile = _xlerobot()
    profile["connection"]["fallback"] = ["remote-tls", "bluetooth"]
    link = FailFirstFake("wifi-mqtt", switches=ON, base=tmp_path)
    result = link.connect_with_fallback(profile)
    assert result["ok"] is True
    assert result["transport"] == "bluetooth"
    assert "remote-tls" not in result["attempted"]
    assert result["remote_skipped"] is True


def test_remote_fallback_skip_leaves_attach_failing_not_remote(tmp_path):
    # Primary down, ONLY remote in the fallback: attach fails
    # rather than silently going remote.
    profile = _xlerobot()
    profile["connection"]["fallback"] = ["remote-tls"]
    link = FailFirstFake("wifi-mqtt", switches=ON, base=tmp_path)
    result = link.attach(profile)
    assert result["ok"] is False
    assert "remote" in result["reason"].lower()
    assert link.status()["attached"] is False


def test_remote_link_drop_marks_dead_and_stopped(tmp_path):
    link = bl.FakeBodyLink(switches=ON, base=tmp_path)
    link.attach(_remote())
    assert link.status()["heartbeat_alive"] is True
    link.simulate_drop()
    assert link.status()["heartbeat_alive"] is False
    assert link.status()["link_dead"] is False  # not yet noticed
    result = link.send_command(
        {"kind": "joint", "joint": "elbow", "target_deg": 10})
    assert result["ok"] is False
    assert link.status()["link_dead"] is True
    assert link.positions()["elbow"] == 0  # home, unmoved


def test_remote_command_waits_for_confirmation(tmp_path):
    link = bl.FakeBodyLink(remote_latency_ms=50, switches=ON,
                           base=tmp_path)
    link.attach(_remote())
    result = link.send_command(
        {"kind": "joint", "joint": "elbow", "target_deg": 10})
    assert result["ok"] is True
    assert link.positions()["elbow"] == 10
    assert link.status()["latency_ms"] == 50


def test_remote_command_stops_safely_on_confirm_timeout(tmp_path):
    link = bl.FakeBodyLink(remote_latency_ms=600, switches=ON,
                           base=tmp_path)
    link.attach(_remote())
    result = link.send_command(
        {"kind": "joint", "joint": "elbow", "target_deg": 10},
        timeout_ms=100)
    assert result["ok"] is False
    assert "confirmation" in result["reason"]
    assert link.status()["link_dead"] is True
    # The move itself was sent — what failed is the
    # confirmation, so Wren treats the body as stopped and
    # refuses everything after.
    assert link.positions()["elbow"] == 10
    again = link.send_command(
        {"kind": "joint", "joint": "elbow", "target_deg": 20})
    assert again["ok"] is False


def test_remote_command_explicit_no_wait(tmp_path):
    link = bl.FakeBodyLink(remote_latency_ms=600, switches=ON,
                           base=tmp_path)
    link.attach(_remote())
    result = link.send_command(
        {"kind": "joint", "joint": "elbow", "target_deg": 10},
        wait_confirm=False)
    assert result["ok"] is True
    assert link.positions()["elbow"] == 10
