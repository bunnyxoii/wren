"""Body safety (V40.11 — Robot Body, Wave A): limit
enforcement, learning caps, e-stop latching, the human-present
gate, safety-event logging, the safety-override refusal
(local + remote), and the body switches (default OFF,
owner-only, wired into the capabilities CAN list)."""

import copy
import json

import pytest

import main as mainmod
from gui import switches_info
from tools import action_ledger as ledger
from tools import body_link as bl
from tools import body_profile as bp
from tools import body_safety as bs
from tools import capabilities as caps

ON = {"master": True, "body_control": True}


def _xlerobot():
    return copy.deepcopy(bp.KNOWN_BODIES["xlerobot"])


def _remote():
    return copy.deepcopy(bp.KNOWN_BODIES["remote-arm"])


def _joint_cmd(**kw):
    cmd = {"kind": "joint", "joint": "shoulder_pan",
           "target_deg": 10, "speed_deg_s": 30}
    cmd.update(kw)
    return cmd


@pytest.fixture(autouse=True)
def _reset_safety_state():
    bs.set_human_present(False)
    if bs.is_estop_latched():
        bs.set_human_present(True)
        bs.clear_estop()
        bs.set_human_present(False)
    yield
    if bs.is_estop_latched():
        bs.set_human_present(True)
        bs.clear_estop()
    bs.set_human_present(False)


@pytest.fixture()
def _tmp_body_dir(tmp_path, monkeypatch):
    # A fake tree root: BODY_DIR is <root>/self/body, so the
    # safety log AND the ledger both land under tmp_path.
    monkeypatch.setattr(bp, "BODY_DIR", tmp_path / "self" / "body")
    return tmp_path


# --- limit enforcement -------------------------------------------------


def test_joint_move_inside_limits_ok():
    profile = _xlerobot()
    cmd, reason = bs.enforce_limits(profile, _joint_cmd())
    assert reason is None
    assert cmd["target_deg"] == 10


def test_over_speed_refused():
    profile = _xlerobot()
    cmd, reason = bs.enforce_limits(
        profile, _joint_cmd(speed_deg_s=300))
    assert cmd is None
    assert "30" in reason


def test_over_step_refused():
    profile = _xlerobot()
    # Home is 0°; one step may be at most 15°.
    cmd, reason = bs.enforce_limits(
        profile, _joint_cmd(target_deg=30))
    assert cmd is None
    assert "15" in reason


def test_step_within_limit_ok():
    profile = _xlerobot()
    cmd, reason = bs.enforce_limits(
        profile, _joint_cmd(target_deg=15))
    assert reason is None
    assert cmd["target_deg"] == 15


def test_step_measured_from_current():
    profile = _xlerobot()
    cmd, reason = bs.enforce_limits(
        profile, _joint_cmd(target_deg=30),
        current={"shoulder_pan": 20})
    assert reason is None
    cmd, reason = bs.enforce_limits(
        profile, _joint_cmd(target_deg=40),
        current={"shoulder_pan": 20})
    assert cmd is None


def test_joint_target_clamps_into_range():
    profile = _xlerobot()
    cmd, reason = bs.enforce_limits(
        profile, _joint_cmd(target_deg=200),
        current={"shoulder_pan": 85})
    assert reason is None
    assert cmd["target_deg"] == 90  # clamped to max


def test_unknown_joint_refused():
    profile = _xlerobot()
    cmd, reason = bs.enforce_limits(
        profile, _joint_cmd(joint="third_arm"))
    assert cmd is None
    assert "no joint" in reason


def test_over_grip_refused():
    profile = _xlerobot()
    cmd, reason = bs.enforce_limits(
        profile, {"kind": "grip", "force_n": 50})
    assert cmd is None
    assert "5" in reason


def test_grip_inside_limit_ok():
    profile = _xlerobot()
    cmd, reason = bs.enforce_limits(
        profile, {"kind": "grip", "force_n": 5})
    assert reason is None


def test_tool_over_speed_refused():
    profile = _xlerobot()
    cmd, reason = bs.enforce_limits(
        profile, {"kind": "move", "speed_mm_s": 500})
    assert cmd is None
    assert "100" in reason


def test_drive_refused_when_body_cannot_drive():
    profile = copy.deepcopy(bp.KNOWN_BODIES["so-101"])
    cmd, reason = bs.enforce_limits(
        profile, {"kind": "drive", "speed_m_s": 0.1})
    assert cmd is None
    assert "cannot drive" in reason


def test_drive_over_speed_refused():
    profile = _xlerobot()
    cmd, reason = bs.enforce_limits(
        profile, {"kind": "drive", "speed_m_s": 1.0})
    assert cmd is None
    assert "0.2" in reason


def test_drive_inside_limit_ok():
    profile = _xlerobot()
    cmd, reason = bs.enforce_limits(
        profile, {"kind": "drive", "speed_m_s": 0.1,
                  "turn_deg_s": 10})
    assert reason is None


def test_forbidden_zone_by_name_refused():
    profile = _remote()
    cmd, reason = bs.enforce_limits(
        profile, {"kind": "move", "speed_mm_s": 10,
                  "zone": "guarded cell"})
    assert cmd is None
    assert "guarded cell" in reason


def test_forbidden_zone_structured_range_refused():
    profile = _xlerobot()
    profile["safety"]["forbidden_zones"] = [
        {"name": "centre line", "joint": "shoulder_pan",
         "min_deg": 80, "max_deg": 90}]
    cmd, reason = bs.enforce_limits(
        profile, _joint_cmd(target_deg=85),
        current={"shoulder_pan": 80})
    assert cmd is None
    assert "centre line" in reason


def test_unknown_kind_refused():
    profile = _xlerobot()
    cmd, reason = bs.enforce_limits(profile, {"kind": "dance"})
    assert cmd is None
    assert "Unknown" in reason


def test_stop_and_home_always_pass_limits():
    profile = _xlerobot()
    for kind in ("stop", "home"):
        cmd, reason = bs.enforce_limits(profile, {"kind": kind})
        assert reason is None


# --- safety overrides: NEVER -------------------------------------------


@pytest.mark.parametrize("kind", [
    "override_safety", "disable_estop", "disable_interlock",
    "bypass_guard", "disable_watchdog", "override_limits",
])
def test_override_kinds_refused(kind):
    profile = _xlerobot()
    cmd, reason = bs.enforce_limits(profile, {"kind": kind})
    assert cmd is None
    assert "never overrides" in reason


@pytest.mark.parametrize("flag", [
    "override_safety", "ignore_limits", "bypass_interlock",
    "disable_estop", "disable_watchdog", "force",
])
def test_override_flags_refused(flag):
    profile = _xlerobot()
    cmd, reason = bs.enforce_limits(
        profile, {"kind": "joint", "joint": "elbow",
                  "target_deg": 80, flag: True})
    assert cmd is None
    assert "never overrides" in reason


def test_override_refused_on_remote_body_too():
    profile = _remote()
    cmd, reason = bs.enforce_limits(
        profile, {"kind": "disable_interlock"})
    assert cmd is None
    assert "never overrides" in reason


# --- learning caps -------------------------------------------------------


def test_learning_caps_are_half():
    caps_out = bs.learning_caps(_xlerobot())
    assert caps_out["max_tool_speed_mm_s"] == 50
    assert caps_out["max_grip_force_n"] == 2.5
    assert caps_out["max_joint_step_deg"] == 7.5
    assert caps_out["human_must_be_present"] is True


def test_learning_caps_never_raise_limits():
    profile = _xlerobot()
    profile["safety"]["max_tool_speed_mm_s"] = 200
    profile["safety"]["max_grip_force_n"] = 10
    caps_out = bs.learning_caps(profile)
    assert caps_out["max_tool_speed_mm_s"] == 100
    assert caps_out["max_grip_force_n"] == 5


# --- e-stop --------------------------------------------------------------


def test_estop_latches_and_blocks_commands(_tmp_body_dir):
    link = bl.FakeBodyLink(switches=ON, base=_tmp_body_dir)
    link.attach(_xlerobot())
    assert bs.estop(link)["ok"] is True
    assert bs.is_estop_latched() is True
    result = link.send_command(
        {"kind": "joint", "joint": "elbow", "target_deg": 80})
    assert result["ok"] is False
    assert "e-stop" in result["reason"].lower()
    # The stop itself still goes through.
    assert link.send_stop()["ok"] is True
    # Clean up: a present human clears the latch.
    bs.set_human_present(True)
    assert bs.clear_estop()["ok"] is True


def test_estop_needs_human_to_clear(_tmp_body_dir):
    link = bl.FakeBodyLink(switches=ON, base=_tmp_body_dir)
    link.attach(_xlerobot())
    bs.estop(link)
    # No human present: refused.
    assert bs.clear_estop()["ok"] is False
    assert bs.is_estop_latched() is True
    # Human present and confirmed: clears.
    bs.set_human_present(True)
    assert bs.clear_estop()["ok"] is True
    assert bs.is_estop_latched() is False
    # A live body heartbeats continuously; the fake only refreshes
    # its last-seen stamp when heartbeat() is called. The estop /
    # clear steps above do ledger file writes, which under chunk
    # load can take longer than the 300 ms watchdog — so refresh
    # the heartbeat here, as a live body would have, before the
    # command. (Flaky failure in the V40.13 chunk-1 run.)
    assert link.heartbeat() is True
    result = link.send_command(
        {"kind": "joint", "joint": "elbow", "target_deg": 80})
    assert result["ok"] is True


def test_clear_estop_when_not_latched():
    assert bs.clear_estop()["ok"] is True


# --- human-present gate ---------------------------------------------------


def test_human_present_gate_defaults_closed():
    assert bs.human_present_gate() is False
    bs.set_human_present(True)
    assert bs.human_present_gate() is True
    bs.set_human_present(False)
    assert bs.human_present_gate() is False


# --- safety-event logging ---------------------------------------------------


def test_log_safety_event_writes_ledger_and_log(_tmp_body_dir):
    entry = bs.log_safety_event("estop", "pressed in a test",
                                body="XLeRobot")
    assert entry is not None
    log_path = (_tmp_body_dir / "self" / "body" / "XLeRobot"
                / "safety.log")
    assert log_path.is_file()
    assert "estop" in log_path.read_text(encoding="utf-8")
    rows = ledger.load(base=_tmp_body_dir)
    assert any(r["action"] == "body_safety" for r in rows)


def test_log_safety_event_without_body_uses_shared_log(_tmp_body_dir):
    bs.log_safety_event("watchdog", "link went quiet")
    log_path = _tmp_body_dir / "self" / "body" / "safety.log"
    assert log_path.is_file()
    assert "watchdog" in log_path.read_text(encoding="utf-8")


# --- switches: default OFF, owner-only, CAN list ---------------------------


def test_body_switches_default_off():
    assert switches_info._DEFAULTS["body_control"] is False
    assert switches_info._DEFAULTS["body_learning"] is False
    assert mainmod._DEFAULT_SWITCHES["body_control"] is False
    assert mainmod._DEFAULT_SWITCHES["body_learning"] is False


def test_body_switches_in_gui_table():
    keys = [s["key"] for s in switches_info.SWITCHES]
    assert "body_control" in keys
    assert "body_learning" in keys
    for entry in switches_info.SWITCHES:
        if entry["key"] in ("body_control", "body_learning"):
            assert entry["label"]
            assert len(entry["explanation"]) > 40


def test_body_switch_flips_through_owner_tap(tmp_path):
    path = tmp_path / "switches.json"
    path.write_text("{}", encoding="utf-8")
    assert switches_info.read_switches(str(path))["body_control"] is False
    ok, _msg = switches_info.set_switch("body_control", True,
                                        switches_path=str(path))
    assert ok is True
    assert switches_info.read_switches(str(path))["body_control"] is True
    ok, _msg = switches_info.set_switch("body_control", False,
                                        switches_path=str(path))
    assert ok is True
    assert switches_info.read_switches(str(path))["body_control"] is False


def test_capabilities_list_shows_body_only_when_switch_on():
    on = {"body_control": True, "body_learning": False,
          "master": True}
    summary = caps.build_capabilities_summary(on)
    assert "Robot body control" in summary
    off = {"body_control": False, "body_learning": False,
           "master": True}
    summary_off = caps.build_capabilities_summary(off)
    assert "Robot body control" not in summary_off


def test_body_learning_switch_in_capabilities_when_on():
    on = {"body_control": True, "body_learning": True,
          "master": True}
    summary = caps.build_capabilities_summary(on)
    assert "Robot body learning" in summary
