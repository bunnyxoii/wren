"""Wave D: sim-to-real scaffolding (tools/body_sim.py).

Dec 8 report: export the sim model, register a sim-trained
policy, probationary deployment, sim corrections, fallback to
the profile, downtime training jobs. NO actual RL training runs
in this build — the layer is the scaffolding.
"""

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from tools import body_learn as learn
from tools import body_sim as sim

LEARN_ON = {"body_control": True, "body_learning": True}

PROFILE = {
    "format": "wren-body-profile", "version": 1,
    "name": "testbot", "kind": "wheeled-dual-arm",
    "limbs": [{"name": "left_arm", "kind": "arm",
               "joints": [
                   {"name": "shoulder_pan", "servo_id": 1,
                    "min_deg": -90, "max_deg": 90, "home_deg": 0},
                   {"name": "elbow", "servo_id": 3,
                    "min_deg": 0, "max_deg": 120, "home_deg": 90}]}],
    "legs": [{"name": "leg1", "joints": [
        {"name": "hip", "servo_id": 11,
         "min_deg": -45, "max_deg": 45, "home_deg": 0}]}],
    "safety": {"max_tool_speed_mm_s": 100, "max_grip_force_n": 5,
               "max_joint_step_deg": 15,
               "human_must_be_present": True},
}


def _setup(tmp_path, monkeypatch):
    body_dir = tmp_path / "self" / "body" / "testbot"
    body_dir.mkdir(parents=True)
    (body_dir / "profile.json").write_text(
        json.dumps(PROFILE), encoding="utf-8")
    monkeypatch.setattr(learn, "human_present_gate",
                        lambda: True)
    return body_dir


def _fake_policy(tmp_path, name="policy.pt"):
    path = tmp_path / name
    path.write_bytes(b"fake-policy-weights")
    return path


def _register(tmp_path):
    return sim.register_policy(
        "testbot", "get up", _fake_policy(tmp_path),
        trained_in="sim", base=tmp_path,
        training_log={"skill": "get up", "episodes": 1000,
                      "finished_at": 100.0, "sim": "mujoco"})


def test_export_sim_model_produces_valid_files(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    mjcf = sim.export_sim_model(PROFILE, base=tmp_path)
    assert mjcf.is_file()
    assert mjcf.name == "testbot.xml"
    urdf = tmp_path / "self" / "body" / "testbot" / "sim" \
        / "testbot.urdf"
    assert urdf.is_file()
    # Both files are well-formed XML with the profile's joints.
    mjcf_root = ET.parse(mjcf).getroot()
    assert mjcf_root.tag == "mujoco"
    joint_names = [j.get("name") for j in
                   mjcf_root.iter("joint")]
    assert "elbow" in joint_names
    assert "hip" in joint_names  # any-shape: legs too
    urdf_root = ET.parse(urdf).getroot()
    assert urdf_root.tag == "robot"
    assert "elbow" in [j.get("name") for j in
                       urdf_root.iter("joint")]
    manifest = json.loads(
        (tmp_path / "self" / "body" / "testbot" / "sim"
         / "model.json").read_text(encoding="utf-8"))
    assert manifest["joints"] == 3
    assert manifest["source"] == "profile"


def test_export_reports_not_installed_gracefully(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    libs = sim.sim_libraries()
    # This box has neither MuJoCo nor PyBullet installed (checked
    # Dec 9): the export must still work and the status must say
    # so plainly instead of crashing.
    assert libs["mujoco"] is False
    assert libs["pybullet"] is False
    assert libs["preferred"] == "not installed"
    mjcf = sim.export_sim_model(PROFILE, base=tmp_path)
    assert mjcf.is_file()
    status = sim.sim_status("testbot", base=tmp_path)
    assert status["sim"] == "not installed"
    assert status["model_exported"] is True
    assert status["healthy"] is True  # model exists, no fallback


def test_policy_registration(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    res = _register(tmp_path)
    assert res["ok"] is True
    assert res["status"] == "registered"
    skill_dir = (tmp_path / "self" / "body" / "testbot"
                 / "learned" / "skills" / "get_up")
    assert (skill_dir / "policy.pt").is_file()
    assert (skill_dir / "skill.json").is_file()
    assert (skill_dir / "training_log.json").is_file()
    meta = json.loads((skill_dir / "skill.json").read_text(
        encoding="utf-8"))
    assert meta["trained_in"] == "sim"
    assert meta["status"] == "registered"
    # A registered sim skill shows up in the learned-skills list.
    found = learn.skills("testbot", base=tmp_path)
    assert [s["name"] for s in found] == ["get up"]
    assert found[0]["source"] == "sim"


def test_policy_registration_missing_file_refused(tmp_path,
                                                monkeypatch):
    _setup(tmp_path, monkeypatch)
    res = sim.register_policy("testbot", "get up",
                              tmp_path / "nope.pt",
                              trained_in="sim", base=tmp_path)
    assert res["ok"] is False


def test_deploy_probationary_gates(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    _register(tmp_path)
    # body_learning OFF -> refused.
    res = sim.deploy_policy("testbot", "get up", base=tmp_path,
                            switches={"body_control": True,
                                      "body_learning": False})
    assert res["ok"] is False
    assert "body_learning" in res["reason"]
    # body_control OFF -> refused.
    res = sim.deploy_policy("testbot", "get up", base=tmp_path,
                            switches={"body_control": False,
                                      "body_learning": True})
    assert res["ok"] is False
    assert "body_control" in res["reason"]
    # No human present -> refused.
    monkeypatch.setattr(learn, "human_present_gate",
                        lambda: False)
    res = sim.deploy_policy("testbot", "get up", base=tmp_path,
                            switches=LEARN_ON)
    assert res["ok"] is False
    assert "human present" in res["reason"]
    # Unknown skill -> refused.
    monkeypatch.setattr(learn, "human_present_gate",
                        lambda: True)
    res = sim.deploy_policy("testbot", "no such skill",
                            base=tmp_path, switches=LEARN_ON)
    assert res["ok"] is False


def test_deploy_probationary_half_caps(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    _register(tmp_path)
    res = sim.deploy_policy("testbot", "get up", base=tmp_path,
                            switches=LEARN_ON)
    assert res["ok"] is True
    assert res["status"] == "probationary"
    assert res["supervised_tries_required"] == 10
    # Half speed/force: the sim never raises a limit.
    assert res["caps"]["max_tool_speed_mm_s"] == 50.0
    assert res["caps"]["max_grip_force_n"] == 2.5
    assert res["caps"]["max_joint_step_deg"] == 7.5


def test_ten_supervised_tries_before_normal_caps(tmp_path,
                                                 monkeypatch):
    _setup(tmp_path, monkeypatch)
    _register(tmp_path)
    sim.deploy_policy("testbot", "get up", base=tmp_path,
                      switches=LEARN_ON)
    # Nine good tries: still probationary.
    for _ in range(9):
        out = sim.record_supervised_try(
            "testbot", "get up", True, base=tmp_path, miss_mm=6)
        assert out["ok"] is True
        assert out["status"] == "probationary"
    assert out["supervised_tries_done"] == 9
    # Tenth good try: graduates to active (normal caps).
    out = sim.record_supervised_try("testbot", "get up", True,
                                    base=tmp_path, miss_mm=5)
    assert out["status"] == "active"
    assert out["success_rate"] == 1.0
    # The tries became episodes in the learning log.
    card = learn.scorecard("testbot", "get up", base=tmp_path)
    assert card["tries"] == 10
    assert card["success_rate"] == 1.0


def test_ten_tries_with_bad_record_stays_probationary(tmp_path,
                                                      monkeypatch):
    _setup(tmp_path, monkeypatch)
    _register(tmp_path)
    sim.deploy_policy("testbot", "get up", base=tmp_path,
                      switches=LEARN_ON)
    for _ in range(10):
        out = sim.record_supervised_try(
            "testbot", "get up", False, base=tmp_path)
    assert out["status"] == "probationary"
    assert out["review_needed"] is True


def test_sim_correction_logging(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    sim.export_sim_model(PROFILE, base=tmp_path)
    res = sim.record_sim_correction(
        "testbot",
        {"skill": "get up",
         "observed": {"joints": {"elbow": 87}}},
        {"predicted_joints": {"elbow": 90}}, base=tmp_path)
    assert res["ok"] is True
    assert res["correction"]["diff_deg"]["elbow"] == -3.0
    log = tmp_path / "self" / "body" / "testbot" / "sim" \
        / "corrections.jsonl"
    assert log.is_file()
    # The measured truth becomes the centre of the range.
    ranges = json.loads(
        (tmp_path / "self" / "body" / "testbot" / "sim"
         / "randomization.json").read_text(encoding="utf-8"))
    assert ranges["ranges"]["elbow"]["centre"] == 87.0
    sysid = json.loads(
        (tmp_path / "self" / "body" / "testbot" / "sim"
         / "system_id.json").read_text(encoding="utf-8"))
    assert sysid["measured"]["elbow"] == 87.0
    status = sim.sim_status("testbot", base=tmp_path)
    assert status["corrections_logged"] == 1
    assert status["gap_estimate_mm"] == 3.0


def test_fallback_switches_failing_skill_off_and_logs(tmp_path,
                                                     monkeypatch):
    _setup(tmp_path, monkeypatch)
    _register(tmp_path)
    sim.deploy_policy("testbot", "get up", base=tmp_path,
                      switches=LEARN_ON)
    res = sim.fallback_to_profile(
        "testbot", "get up", base=tmp_path,
        reason="policy misses by centimetres on the real body")
    assert res["ok"] is True
    assert res["fallback"] == "profile"
    assert res["skill_disabled"] is True
    meta = json.loads(
        (tmp_path / "self" / "body" / "testbot" / "learned"
         / "skills" / "get_up" / "skill.json").read_text(
            encoding="utf-8"))
    assert meta["status"] == "disabled"
    # The failure became data in the episode log.
    rows = learn.episodes("testbot", skill="get up", base=tmp_path)
    assert len(rows) == 1
    assert rows[0]["success"] is False
    assert rows[0]["source"] == "sim-fallback"
    status = sim.sim_status("testbot", base=tmp_path)
    assert status["fallback_active"] is True
    assert status["healthy"] is False
    # A disabled skill cannot be deployed again until fixed.
    res = sim.deploy_policy("testbot", "get up", base=tmp_path,
                            switches=LEARN_ON)
    assert res["ok"] is False
    assert "disabled" in res["reason"]


def test_sim_status_before_export(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    status = sim.sim_status("testbot", base=tmp_path)
    assert status["model_exported"] is False
    assert status["last_training_run"] is None
    assert status["gap_estimate_mm"] is None


def test_sim_status_last_training_run(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    _register(tmp_path)
    status = sim.sim_status("testbot", base=tmp_path)
    assert status["last_training_run"] is not None
    assert status["last_training_run"]["skill"] == "get up"
    assert status["last_training_run"]["sim"] == "mujoco"


def test_downtime_training_job(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    res = sim.downtime_training_job("testbot", "walk",
                                    base=tmp_path)
    assert res["ok"] is True
    job = res["job"]
    assert job["status"] == "queued"
    assert job["priority"] == "lowest"
    assert job["skill"] == "walk"
    assert job["draft_policy"] is None
    stored = json.loads(
        (tmp_path / "self" / "body" / "testbot" / "sim"
         / "downtime_jobs" / ("%s.json" % job["id"])).read_text(
            encoding="utf-8"))
    assert stored["status"] == "queued"
    assert "never touches the live policy" in stored["notes"]
