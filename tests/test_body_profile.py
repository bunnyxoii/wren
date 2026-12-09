"""Body profiles (V40.11 — Robot Body, Wave A): validation,
minimal profiles, known-body templates, capabilities, and the
remote (TLS + auth) schema rules."""

import copy
import json

import pytest

from tools import body_profile as bp


def _joints(limb="left_arm", count=2):
    joints = []
    for i in range(count):
        joints.append({"name": "j%d" % i, "servo_id": i + 1,
                       "min_deg": -90, "max_deg": 90,
                       "max_speed_deg_s": 30, "home_deg": 0})
    return [{"name": limb, "kind": "arm", "joints": joints,
             "gripper": {"servo_id": 9, "type": "1-dof",
                         "open_deg": 0, "closed_deg": 90,
                         "max_force_n": 5}}]


def _good():
    return bp.minimal_profile(
        "Testy", {"type": "wifi-mqtt", "host": "192.168.1.50"},
        _joints())


# --- validation: valid ----------------------------------------------


def test_valid_minimal_profile():
    assert bp.validate_profile(_good()) == []


def test_valid_with_legs_and_wheels():
    profile = _good()
    profile["legs"] = [{"name": "leg1", "kind": "leg", "joints": [
        {"name": "hip", "servo_id": 20, "min_deg": -45,
         "max_deg": 45, "max_speed_deg_s": 30, "home_deg": 0}]}]
    profile["locomotion"] = {"type": "legs", "max_speed_m_s": 0.1,
                             "max_turn_deg_s": 20, "can_move": True}
    assert bp.validate_profile(profile) == []


def test_new_sensor_type_is_just_a_new_string():
    profile = _good()
    profile["sensors"] = [{"type": "sniffer", "where": "nose",
                           "reports": "smell"}]
    assert bp.validate_profile(profile) == []


# --- validation: each invalid case ----------------------------------


def test_invalid_not_a_dict():
    assert bp.validate_profile("nope")
    assert bp.validate_profile(None)
    assert bp.validate_profile([])


def test_invalid_format_and_version():
    profile = _good()
    profile["format"] = "other"
    assert any("format" in e for e in bp.validate_profile(profile))
    profile = _good()
    profile["version"] = 0
    assert any("version" in e for e in bp.validate_profile(profile))


def test_invalid_missing_name_and_kind():
    profile = _good()
    del profile["name"]
    assert any("name" in e for e in bp.validate_profile(profile))
    profile = _good()
    del profile["kind"]
    assert any("kind" in e for e in bp.validate_profile(profile))


def test_invalid_missing_connection():
    profile = _good()
    del profile["connection"]
    assert any("connection" in e for e in bp.validate_profile(profile))


def test_invalid_unknown_transport():
    profile = _good()
    profile["connection"]["type"] = "smoke-signals"
    errors = bp.validate_profile(profile)
    assert any("smoke-signals" in e for e in errors)


def test_invalid_no_joints():
    profile = _good()
    profile["limbs"] = []
    assert any("joint" in e for e in bp.validate_profile(profile))


def test_invalid_joint_range_reversed():
    profile = _good()
    profile["limbs"][0]["joints"][0]["min_deg"] = 90
    profile["limbs"][0]["joints"][0]["max_deg"] = -90
    assert any("min_deg" in e for e in bp.validate_profile(profile))


def test_invalid_home_outside_range():
    profile = _good()
    profile["limbs"][0]["joints"][0]["home_deg"] = 500
    assert any("home_deg" in e for e in bp.validate_profile(profile))


def test_invalid_duplicate_servo():
    profile = _good()
    profile["limbs"][0]["joints"][1]["servo_id"] = 1
    assert any("servo_id" in e for e in bp.validate_profile(profile))


def test_invalid_joint_speed_zero():
    profile = _good()
    profile["limbs"][0]["joints"][0]["max_speed_deg_s"] = 0
    assert any("max_speed_deg_s" in e
               for e in bp.validate_profile(profile))


def test_invalid_tool_speed_over_ceiling():
    profile = _good()
    profile["safety"]["max_tool_speed_mm_s"] = 500
    assert any("250" in e for e in bp.validate_profile(profile))


def test_invalid_grip_over_ceiling():
    profile = _good()
    profile["safety"]["max_grip_force_n"] = 500
    assert any("max_grip_force_n" in e
               for e in bp.validate_profile(profile))


def test_invalid_step_over_ceiling():
    profile = _good()
    profile["safety"]["max_joint_step_deg"] = 180
    assert any("max_joint_step_deg" in e
               for e in bp.validate_profile(profile))


def test_invalid_missing_safety_and_home():
    profile = _good()
    del profile["safety"]
    assert any("safety" in e for e in bp.validate_profile(profile))
    profile = _good()
    del profile["home"]
    assert any("home" in e for e in bp.validate_profile(profile))


def test_invalid_home_length_mismatch():
    profile = _good()
    profile["home"]["left_arm_deg"] = [0]
    assert any("home.left_arm_deg" in e
               for e in bp.validate_profile(profile))


def test_invalid_sensor_without_type():
    profile = _good()
    profile["sensors"] = [{"where": "torso"}]
    assert any("sensor" in e for e in bp.validate_profile(profile))


def test_invalid_bad_fallback():
    profile = _good()
    profile["connection"]["fallback"] = ["telepathy"]
    assert any("fallback" in e for e in bp.validate_profile(profile))


# --- validation: remote (TLS + auth) --------------------------------


def _remote(connection_updates=None):
    connection = {
        "type": "remote-tls", "host": "192.0.2.10", "port": 8883,
        "tls": True,
        "auth": {"method": "token",
                 "token_ref": "secure-store:body/x/token"},
    }
    if connection_updates:
        connection.update(connection_updates)
    profile = bp.minimal_profile("Remoty", connection, _joints())
    return profile


def test_remote_valid_with_token_ref():
    assert bp.validate_profile(_remote()) == []


def test_remote_valid_with_certificate():
    profile = _remote({"auth": {"method": "certificate",
                                "cert_path": "/etc/wren/remote.pem"}})
    assert bp.validate_profile(profile) == []


def test_remote_invalid_without_tls():
    profile = _remote({"tls": False})
    errors = bp.validate_profile(profile)
    assert any("TLS" in e for e in errors)
    profile = _remote()
    del profile["connection"]["tls"]
    errors = bp.validate_profile(profile)
    assert any("TLS" in e for e in errors)


def test_remote_invalid_without_auth():
    profile = _remote()
    del profile["connection"]["auth"]
    assert any("auth" in e for e in bp.validate_profile(profile))


def test_remote_invalid_plaintext_token_in_profile():
    profile = _remote({"auth": {"method": "token",
                                "token": "abc123-secret"}})
    errors = bp.validate_profile(profile)
    assert any("plaintext" in e for e in errors)


def test_remote_invalid_token_without_ref():
    profile = _remote({"auth": {"method": "token"}})
    assert any("token_ref" in e for e in bp.validate_profile(profile))


def test_remote_invalid_bad_auth_method():
    profile = _remote({"auth": {"method": "password",
                                "token_ref": "x"}})
    assert any("token" in e or "certificate" in e
               for e in bp.validate_profile(profile))


# --- minimal profile defaults ----------------------------------------


def test_minimal_profile_defaults():
    profile = bp.minimal_profile(
        "Mini", {"type": "wifi-mqtt", "host": "192.168.1.50"},
        _joints())
    assert profile["name"] == "Mini"
    assert profile["connection"]["type"] == "wifi-mqtt"
    assert profile["connection"]["heartbeat_hz"] == 10
    assert profile["connection"]["watchdog_ms"] == 300
    assert profile["safety"]["max_tool_speed_mm_s"] == 100
    assert profile["safety"]["max_grip_force_n"] == 5
    assert profile["safety"]["max_joint_step_deg"] == 15
    assert profile["safety"]["human_must_be_present"] is True
    assert profile["safety"]["estop"] == "hardware-button"
    assert profile["limbs"][0]["joints"][0]["max_speed_deg_s"] == 30
    assert profile["home"]["left_arm_deg"] == [0, 0]
    assert profile["home"]["gripper"] == "open"
    assert profile["home"]["base"] == "stopped"
    assert bp.validate_profile(profile) == []


def test_minimal_profile_custom_limits():
    profile = bp.minimal_profile(
        "Mini", {"type": "usb"}, _joints(),
        max_tool_speed_mm_s=50, max_grip_force_n=3)
    assert profile["safety"]["max_tool_speed_mm_s"] == 50
    assert profile["safety"]["max_grip_force_n"] == 3
    assert bp.validate_profile(profile) == []


def test_minimal_profile_bad_name():
    with pytest.raises(ValueError):
        bp.minimal_profile("../evil", "usb", _joints())


# --- known bodies -----------------------------------------------------


def test_known_bodies_all_validate():
    for name in ("so-101", "lekiwi", "xlerobot", "remote-arm"):
        profile = bp.KNOWN_BODIES[name]
        assert bp.validate_profile(profile) == [], name


def test_known_so101_is_one_arm_no_drive():
    profile = bp.KNOWN_BODIES["so-101"]
    assert len(profile["limbs"]) == 1
    assert len(profile["limbs"][0]["joints"]) == 5
    assert profile["limbs"][0]["gripper"]["max_force_n"] == 5
    assert "locomotion" not in profile


def test_minimal_profile_string_connection():
    # A bare transport string builds the connection shape — but
    # without an address it is not yet a valid profile: the
    # six-field minimum includes HOW to reach the body.
    profile = bp.minimal_profile("Mini", "wifi-mqtt", _joints())
    assert profile["connection"]["type"] == "wifi-mqtt"
    assert profile["connection"]["heartbeat_hz"] == 10
    assert any("host" in e for e in bp.validate_profile(profile))


def test_known_xlerobot_two_arms_and_wheels():
    profile = bp.KNOWN_BODIES["xlerobot"]
    assert len(profile["limbs"]) == 2
    servo_ids = [j["servo_id"] for limb in profile["limbs"]
                 for j in limb["joints"]]
    assert len(servo_ids) == 10  # 5 joints per arm
    gripper_ids = [limb["gripper"]["servo_id"]
                   for limb in profile["limbs"]]
    assert gripper_ids == [6, 12]
    assert len(set(servo_ids + gripper_ids)) == 12
    assert profile["locomotion"]["can_move"] is True
    assert profile["head"]["neck"]["pan"]["servo_id"] == 16


def test_known_lekiwi_one_arm_wheels_two_cameras():
    profile = bp.KNOWN_BODIES["lekiwi"]
    assert len(profile["limbs"]) == 1
    assert profile["locomotion"]["type"] == "wheels"
    assert len(profile["head"]["cameras"]) == 2


def test_known_remote_arm_is_tls_with_ref_not_secret():
    profile = bp.KNOWN_BODIES["remote-arm"]
    connection = profile["connection"]
    assert connection["type"] == "remote-tls"
    assert connection["tls"] is True
    assert connection["auth"]["method"] == "token"
    assert connection["auth"]["token_ref"].startswith("secure-store:")
    assert "token" not in connection["auth"]
    assert connection["fallback"] == []
    assert len(profile["limbs"][0]["joints"]) == 6
    assert profile["safety"]["max_tool_speed_mm_s"] == 100


def test_known_body_template_is_a_fresh_copy():
    first = bp.known_body_template("so-101")
    first["name"] = "Changed"
    assert bp.KNOWN_BODIES["so-101"]["name"] == "SO-101"
    with pytest.raises(KeyError):
        bp.known_body_template("no-such-body")


# --- capabilities ------------------------------------------------------


def test_capabilities_xlerobot():
    caps = bp.profile_capabilities(bp.KNOWN_BODIES["xlerobot"])
    for sense in ("imu", "touch", "battery", "camera",
                  "microphone"):
        assert sense in caps["senses"], sense
    for action in ("move_left_arm", "move_right_arm", "grip",
                   "drive", "look_around", "speak", "go_home"):
        assert action in caps["actions"], action


def test_capabilities_so101_has_no_drive():
    caps = bp.profile_capabilities(bp.KNOWN_BODIES["so-101"])
    assert "drive" not in caps["actions"]
    assert "move_left_arm" in caps["actions"]
    assert "grip" in caps["actions"]


def test_capabilities_never_claims_unlisted_senses():
    caps = bp.profile_capabilities(bp.KNOWN_BODIES["so-101"])
    assert "lidar" not in caps["senses"]
    assert "camera" not in caps["senses"]
    assert "microphone" not in caps["senses"]


def test_capabilities_remote_arm():
    caps = bp.profile_capabilities(bp.KNOWN_BODIES["remote-arm"])
    assert "force" in caps["senses"]
    assert "proximity" in caps["senses"]
    assert "move_arm" in caps["actions"]
    assert "grip" in caps["actions"]
    assert "drive" not in caps["actions"]


def test_capability_lines_gated_by_body_control_switch():
    profile = bp.KNOWN_BODIES["xlerobot"]
    assert bp.capability_lines(profile, {"body_control": False}) == []
    assert bp.capability_lines(profile, {}) == []
    lines = bp.capability_lines(profile, {"body_control": True})
    assert lines
    assert "XLeRobot" in " ".join(lines)
    assert "move_left_arm" in " ".join(lines)


# --- save / load / list / versioning ----------------------------------


def test_save_load_list_round_trip(tmp_path, monkeypatch):
    monkeypatch.setattr(bp, "BODY_DIR", tmp_path / "body")
    profile = _good()
    path = bp.save_profile("Testy", profile)
    assert path.name == "profile.json"
    loaded = bp.load_profile("Testy")
    assert loaded == profile
    assert bp.list_profiles() == ["Testy"]


def test_save_versions_old_profile(tmp_path, monkeypatch):
    monkeypatch.setattr(bp, "BODY_DIR", tmp_path / "body")
    first = _good()
    bp.save_profile("Testy", first)
    second = copy.deepcopy(first)
    second["notes"] = "changed my mind"
    bp.save_profile("Testy", second)
    versions = list((tmp_path / "body" / "Testy"
                     / "versions").glob("profile-*.json"))
    assert len(versions) == 1
    old = json.loads(versions[0].read_text(encoding="utf-8"))
    assert old == first
    assert bp.load_profile("Testy") == second


def test_save_unchanged_does_not_version(tmp_path, monkeypatch):
    monkeypatch.setattr(bp, "BODY_DIR", tmp_path / "body")
    bp.save_profile("Testy", _good())
    bp.save_profile("Testy", _good())
    versions_dir = tmp_path / "body" / "Testy" / "versions"
    assert not versions_dir.exists()


def test_save_invalid_profile_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(bp, "BODY_DIR", tmp_path / "body")
    profile = _good()
    profile["safety"]["max_tool_speed_mm_s"] = 999
    with pytest.raises(ValueError):
        bp.save_profile("Testy", profile)
    assert bp.list_profiles() == []


def test_load_missing_profile(tmp_path, monkeypatch):
    monkeypatch.setattr(bp, "BODY_DIR", tmp_path / "body")
    with pytest.raises(FileNotFoundError):
        bp.load_profile("Nope")
    with pytest.raises(ValueError):
        bp.load_profile("../evil")
    assert bp.list_profiles() == []
