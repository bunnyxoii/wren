"""Wave D: learning from the real body (tools/body_learn.py).

Dec 7 report section 5: episodes, calibration, dynamics model,
scorecards, plain-words notes, demonstrations, learned skills.
Learning gates: body_learning ON + a human present.
"""

import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from tools import body_learn as learn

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
    "legs": [],
    "safety": {"max_tool_speed_mm_s": 100, "max_grip_force_n": 5,
               "max_joint_step_deg": 15,
               "human_must_be_present": True},
}


def _setup(tmp_path, monkeypatch):
    """A body with a profile on disk, learning allowed."""
    body_dir = tmp_path / "self" / "body" / "testbot"
    body_dir.mkdir(parents=True)
    (body_dir / "profile.json").write_text(
        json.dumps(PROFILE), encoding="utf-8")
    monkeypatch.setattr(learn, "human_present_gate",
                        lambda: True)
    return body_dir


def _episode(skill="hand over a cup", success=True, miss=8,
             cmd=None, obs=None):
    return {"skill": skill,
            "command": {"joints": cmd or {"elbow": 90}},
            "observed": {"joints": obs or {"elbow": 87}},
            "success": success, "miss_mm": miss,
            "time_s": 4.2, "smoothness": 0.9}


def test_episode_recording_and_retrieval(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    entry = learn.record_episode("testbot", _episode(),
                                 base=tmp_path, switches=LEARN_ON)
    assert entry["id"] == 1
    assert entry["skill"] == "hand over a cup"
    rows = learn.episodes("testbot", base=tmp_path)
    assert len(rows) == 1 and rows[0]["success"] is True
    assert (tmp_path / "self" / "body" / "testbot" / "learned"
            / "episodes" / "episodes.jsonl").is_file()


def test_episode_recording_empty_is_refused(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    assert learn.record_episode("testbot", {}, base=tmp_path)[
        "ok"] is False
    assert learn.episodes("testbot", base=tmp_path) == []


def test_calibration_update_changes_predictions(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    before = learn.dynamics_predict(
        "testbot", {"joints": {"elbow": 90}}, base=tmp_path)
    assert before["predicted_joints"]["elbow"] == 90
    res = learn.update_calibration("testbot", {"elbow": -3.0},
                                   base=tmp_path, switches=LEARN_ON)
    assert res["ok"] is True
    assert learn.calibration_for("testbot", base=tmp_path)[
        "elbow"] == -3.0
    after = learn.dynamics_predict(
        "testbot", {"joints": {"elbow": 90}}, base=tmp_path)
    # Calibration aims 3 degrees the other way: 90 - 3 = 87.
    assert after["predicted_joints"]["elbow"] == 87.0


def test_calibration_refused_without_learning_gate(tmp_path,
                                                  monkeypatch):
    _setup(tmp_path, monkeypatch)
    # body_learning OFF.
    res = learn.update_calibration(
        "testbot", {"elbow": -3.0}, base=tmp_path,
        switches={"body_learning": False})
    assert res["ok"] is False
    assert learn.calibration_for("testbot", base=tmp_path) == {}
    # No human present.
    monkeypatch.setattr(learn, "human_present_gate",
                        lambda: False)
    res = learn.update_calibration("testbot", {"elbow": -3.0},
                                   base=tmp_path, switches=LEARN_ON)
    assert res["ok"] is False


def test_calibration_offset_clamped(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    res = learn.update_calibration("testbot", {"elbow": 45.0},
                                   base=tmp_path, switches=LEARN_ON)
    assert res["ok"] is True
    # One update may move an offset by at most 10 degrees.
    assert learn.calibration_for("testbot", base=tmp_path)[
        "elbow"] == 10.0


def test_dynamics_model_improves_with_episodes(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    first = learn.dynamics_predict(
        "testbot", {"joints": {"elbow": 90}}, base=tmp_path)
    assert first["model"] == "identity+profile"
    assert first["episodes_used"] == 0
    # The elbow really lands 3 degrees low, every time.
    for _ in range(5):
        learn.record_episode("testbot", _episode(), base=tmp_path,
                             switches=LEARN_ON)
    later = learn.dynamics_predict(
        "testbot", {"joints": {"elbow": 90}}, base=tmp_path)
    assert later["model"] == "learned"
    assert later["episodes_used"] == 5
    assert later["confidence"] > 0
    # Learned bias: prediction now lands near the real 87.
    assert abs(later["predicted_joints"]["elbow"] - 87) < 1.0


def test_dynamics_not_updated_when_learning_off(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    learn.record_episode("testbot", _episode(), base=tmp_path,
                         switches={"body_learning": False})
    # The episode is logged (the record), but the model did not learn.
    assert len(learn.episodes("testbot", base=tmp_path)) == 1
    pred = learn.dynamics_predict(
        "testbot", {"joints": {"elbow": 90}}, base=tmp_path)
    assert pred["episodes_used"] == 0


def test_dynamics_not_updated_when_control_off(tmp_path, monkeypatch):
    """V40.12 fix (B-3): learning never runs without control —
    body_learning ON but body_control OFF refuses the model
    update, even with a human present. The episode is still
    logged (the record of what happened); the model does not
    learn from it."""
    _setup(tmp_path, monkeypatch)
    learn.record_episode("testbot", _episode(), base=tmp_path,
                         switches={"body_control": False,
                                   "body_learning": True})
    assert len(learn.episodes("testbot", base=tmp_path)) == 1
    pred = learn.dynamics_predict(
        "testbot", {"joints": {"elbow": 90}}, base=tmp_path)
    assert pred["episodes_used"] == 0


def test_scorecard_math(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    # 12 tries: 9 successes in the last 10, misses 4..13 mm.
    for i in range(12):
        learn.record_episode(
            "testbot",
            _episode(success=(i not in (0, 1, 5)), miss=4 + i),
            base=tmp_path, switches=LEARN_ON)
    card = learn.scorecard("testbot", "hand over a cup",
                           base=tmp_path)
    assert card["tries"] == 12
    assert card["last_10"] == 10
    # Last 10 tries (i=2..11): only i=5 failed -> 9/10.
    assert card["success_rate"] == 0.9
    # Average miss over the last 10: (6..15) mean = 10.5.
    assert card["avg_miss_mm"] == 10.5
    assert card["avg_time_s"] == 4.2
    assert card["smoothness"] == 0.9


def test_scorecard_empty_skill(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    card = learn.scorecard("testbot", "never tried", base=tmp_path)
    assert card["tries"] == 0
    assert card["success_rate"] is None
    assert card["avg_miss_mm"] is None


def test_plain_words_notes_written_and_readable(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    learn.update_calibration("testbot", {"elbow": -3.0},
                             base=tmp_path, switches=LEARN_ON)
    notes = learn.plain_words_notes("testbot", base=tmp_path)
    assert "elbow" in notes
    assert "3" in notes and "low" in notes
    assert "aim" in notes
    path = (tmp_path / "self" / "body" / "testbot" / "learned"
            / "what-i-know.md")
    assert path.is_file()
    assert path.read_text(encoding="utf-8") == notes


def test_plain_words_notes_generated_from_calibration(tmp_path,
                                                     monkeypatch):
    _setup(tmp_path, monkeypatch)
    # Calibration written directly (no note appended): the notes
    # are still readable, generated from the table.
    cal = tmp_path / "self" / "body" / "testbot" / "learned"
    cal.mkdir(parents=True)
    (cal / "calibration.json").write_text(
        json.dumps({"elbow": -3.0}), encoding="utf-8")
    notes = learn.plain_words_notes("testbot", base=tmp_path)
    assert "elbow sits 3.0 degrees low" in notes


def test_demonstration_recording_stores_frames(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    frames = [{"at": 1.0, "joints": {"elbow": 90}},
              {"at": 1.5, "joints": {"elbow": 60}},
              {"at": 2.0, "joints": {"elbow": 30}}]
    res = learn.record_demonstration("testbot", "wave", frames,
                                     base=tmp_path, switches=LEARN_ON)
    assert res["ok"] is True
    assert res["frames"] == 3
    stored = json.loads(Path(res["path"]).read_text(
        encoding="utf-8"))
    assert stored["frame_count"] == 3
    assert stored["frames"][1]["joints"]["elbow"] == 60
    assert stored["frames"][0]["at"] == 1.0


def test_demonstration_refuses_out_of_limit_frame(tmp_path,
                                                  monkeypatch):
    _setup(tmp_path, monkeypatch)
    res = learn.record_demonstration(
        "testbot", "bad wave",
        [{"at": 1.0, "joints": {"elbow": 200}}],
        base=tmp_path, switches=LEARN_ON)
    assert res["ok"] is False
    assert "limit" in res["reason"]


def test_demonstration_refused_without_learning_gate(tmp_path,
                                                     monkeypatch):
    _setup(tmp_path, monkeypatch)
    res = learn.record_demonstration(
        "testbot", "wave",
        [{"at": 1.0, "joints": {"elbow": 90}}],
        base=tmp_path, switches={"body_learning": False})
    assert res["ok"] is False


def test_skills_lists_registered_skills_with_scorecards(tmp_path,
                                                        monkeypatch):
    _setup(tmp_path, monkeypatch)
    folder = (tmp_path / "self" / "body" / "testbot" / "learned"
              / "skills" / "hand_over_a_cup")
    folder.mkdir(parents=True)
    (folder / "skill.json").write_text(json.dumps(
        {"name": "hand over a cup", "source": "demonstration",
         "status": "active"}), encoding="utf-8")
    for _ in range(3):
        learn.record_episode("testbot", _episode(), base=tmp_path,
                             switches=LEARN_ON)
    found = learn.skills("testbot", base=tmp_path)
    assert len(found) == 1
    assert found[0]["name"] == "hand over a cup"
    assert found[0]["scorecard"]["tries"] == 3
    assert found[0]["scorecard"]["success_rate"] == 1.0


def test_learning_caps_are_half_profile(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    caps = learn.learning_caps(PROFILE)
    assert caps["max_tool_speed_mm_s"] == 50.0
    assert caps["max_grip_force_n"] == 2.5
    assert caps["max_joint_step_deg"] == 7.5
