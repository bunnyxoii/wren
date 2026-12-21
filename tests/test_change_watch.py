"""Change watch + reflection (Bunny Dec 18): notice unexpected
change mid-job and adapt instead of carrying the old plan —
goal/tool/environment/body/person/switch, own mistakes, plain
unknowns, body balance/position, graceful interruption resume,
remembering what matters, and reflecting to learn. Only real
gaps; working paths (failure replan, corrections, importance
judge, body safety) are exercised, not rebuilt.
Tmp dirs only; stub brains; no real body, no live self/.
"""

import sys
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from tools import body_safety as safety  # noqa: E402
from tools import body_task_learn as taskmod  # noqa: E402
from tools import change_watch as cw  # noqa: E402
from tools import connected_systems as conn  # noqa: E402
from tools import corrections as corr  # noqa: E402
from tools import forever_memory as fm  # noqa: E402
from tools import reflection as refl  # noqa: E402
from tools import standing_tasks as st  # noqa: E402
from tools import steps_engine as eng  # noqa: E402

ON = {"master": True, "network": True, "automation": True,
      "browser_control": True, "app_control": False,
      "background_jobs": True, "body_control": True,
      "body_learning": True, "keep_thinking": True}


def _dirs(tmp_path):
    jobs, runs, projs = (tmp_path / "jobs", tmp_path / "runs",
                         tmp_path / "projects")
    for d in (jobs, runs, projs):
        d.mkdir(parents=True)
    proj = projs / "shelf"
    proj.mkdir()
    (proj / "tasks.md").write_text("- [ ] build the shelf\n",
                                   encoding="utf-8")
    return jobs, runs, projs


def _job(steps):
    job = eng.new_job("shelf", 0, "build the shelf", steps)
    job["status"] = "approved"
    return job


def _run(job, tmp_path, executor, **kw):
    jobs, runs, projs = _dirs(tmp_path)
    kw.setdefault("switches", dict(ON))
    kw.setdefault("verify_fn",
                  lambda s, r, p, started_at=None: (True, "ok"))
    return eng.run_job(job, executor=executor, jobs_dir=jobs,
                       runs_dir=runs, projects_dir=projs,
                       today="2026-12-18",
                       permissions_base=tmp_path, **kw)


def _executor(calls, results=None):
    results = results or {}

    def run(step, project_dir, attempt=1):
        calls.append(step["text"])
        out = {"ok": True, "tool": step.get("tool"),
               "needs_you": False, "verified": True,
               "note": "did %s" % step["text"]}
        out.update(results.get(step["text"]) or {})
        return out
    return run


def _brain(reply):
    return lambda prompt: reply


# --- door: signals -------------------------------------------------

def test_signals_diff_switch_person_tool():
    sigs = cw.diff_snapshots(
        {"room": "kitchen", "tilt_deg": 2, "heartbeat_alive": True},
        {"room": "garage", "tilt_deg": 3, "heartbeat_alive": False},
        thresholds={"tilt_deg": 5})
    whats = [s["what"] for s in sigs]
    assert "room changed" in whats
    assert not any("tilt" in w for w in whats)  # wobble under limit
    hard = [s for s in sigs if s["severity"] == "hard"]
    assert hard and hard[0]["kind"] == "body_link"

    off = cw.switch_signals({"master": True, "automation": True},
                            {"master": True, "automation": False},
                            needed=["automation"])
    assert off[0]["severity"] == "hard"
    assert cw.person_signal("stop, don't move")["severity"] == "hard"
    assert cw.person_signal("actually do the other one")["kind"] \
        == "person"
    # Ordinary success notes never trigger.
    assert cw.tool_result_signals(
        {"text": "x"}, {"ok": True, "note": "wrote the file"}) == []
    sigs = cw.tool_result_signals(
        {"text": "x"},
        {"ok": True, "note": "already done by someone else"})
    assert sigs[0]["kind"] == "goal" and sigs[0]["severity"] == "hard"


def test_body_snapshot_off_means_cannot_use():
    class Link:
        def status(self):
            raise AssertionError("must not read a switched-off body")
    assert cw.body_snapshot(Link(), {}, {"body_control": False}) \
        == {"body_control": False}


def test_balance_and_drift():
    profile = {"safety": {"max_tilt_deg": 15}}
    assert cw.balance_signals({"tilt_deg": 40}, profile)[0][
        "severity"] == "hard"
    assert cw.balance_signals({"tilt_deg": 40}, {}) == []  # no
    # invented limit when the profile states none
    drift = cw.position_drift_signals({"elbow": 80},
                                      {"elbow": 40, "wrist": 0})
    assert drift[0]["kind"] == "body_sensor"
    unknown = cw.position_drift_signals({"elbow": 80},
                                        {"wrist": 0})
    assert unknown[0]["kind"] == "unknown"
    assert cw.position_drift_signals({"elbow": 80}, {}) == []


# --- brain decides, floor guards -----------------------------------

def test_reassess_guards():
    hard = [cw.signal("body_link", "heartbeat dead",
                      severity="hard")]
    v = cw.reassess(hard, generate_fn=_brain(
        "DECISION: continue\nWHY: I feel fine about it"))
    assert v["decision"] == "ask" and v["guarded"]
    v = cw.reassess([cw.person_signal("actually, wait")],
                    generate_fn=_brain(
                        "DECISION: continue\nWHY: nearly done"))
    assert v["decision"] == "ask"  # conversation wins
    v = cw.reassess(
        [cw.signal("environment", "the shop moved")],
        generate_fn=_brain(
            "DECISION: replan\nWHY: new way\nSTEPS:\n"
            "1. Buy a new shelf (tool: browser)"))
    assert v["decision"] == "ask" and "buy" in v["question"]
    # No brain: material change pauses, never carries stale plan.
    assert cw.reassess([cw.signal("goal", "the goal changed")]
                       )["decision"] == "ask"
    assert cw.reassess(
        [cw.signal("environment", "trivia", severity="low")]
    )["decision"] == "continue"


def test_mistake_and_unknown_never_continued_past():
    for kind in ("mistake", "unknown"):
        v = cw.reassess(
            [cw.signal(kind, "something", "detail")],
            generate_fn=_brain("DECISION: continue\nWHY: whatever"))
        assert v["decision"] == "ask"
    v = cw.reassess([cw.signal("mistake", "I wrote the wrong file")],
                    generate_fn=_brain(
                        "DECISION: replan\nWHY: my fault, fixing it\n"
                        "STEPS:\n1. Write the right file "
                        "(tool: write_file)"))
    assert v["decision"] == "replan"
    assert "my mistake" in v["announcement"].lower()


# --- steps engine integration --------------------------------------

def test_success_revealing_change_replans_and_supersedes(tmp_path):
    calls, announced = [], []
    job = _job([{"text": "Write plan.txt", "tool": "write_file"},
                {"text": "Write old-step.txt", "tool": "write_file"}])
    rep = _run(
        job, tmp_path,
        _executor(calls, {"Write plan.txt": {
            "goal_changed": "Bunny wants the blue shelf now"}}),
        reassess_fn=_brain(
            "DECISION: replan\nWHY: the goal moved, old step is "
            "stale\nSTEPS:\n1. Write blue-step.txt "
            "(tool: write_file)"),
        announce_fn=announced.append)
    assert calls == ["Write plan.txt", "Write blue-step.txt"]
    statuses = {s["text"]: s["status"] for s in job["steps"]}
    assert statuses["Write old-step.txt"] == "superseded"
    assert job["status"] == "done"
    assert rep["change_events"][0]["decision"] == "replan"
    assert announced and "goal" in announced[0]
    # Persisted on disk, reflection stored.
    loaded, err = eng.load_job(job["id"],
                               jobs_dir=tmp_path / "jobs")
    assert err is None and loaded["change_events"]
    assert job["reflection"]["did"]


def test_person_interruption_asks_then_resumes(tmp_path):
    calls = []
    job = _job([{"text": "Write a.txt", "tool": "write_file"},
                {"text": "Write b.txt", "tool": "write_file"}])
    state = {"interrupted": True}

    def change_fn(job_, step, phase):
        if state["interrupted"] and phase == "before" \
                and step["text"] == "Write b.txt":
            return [cw.person_signal(
                "actually wait, I need to tell you something")]
        return []
    _run(job, tmp_path, _executor(calls), change_fn=change_fn,
         reassess_fn=_brain(
             "DECISION: ask\nWHY: she is talking to me\n"
             "QUESTION: What did you want to tell me?"))
    assert calls == ["Write a.txt"]  # b never ran on stale plan
    assert job["status"] == "needs_you"
    assert "tell me" in job["stop_reason"]
    # Graceful resume: carry on from saved state, finish b.
    state["interrupted"] = False
    job2, err = eng.approve_plan(job)
    assert err is None
    jobs, runs, projs = (tmp_path / "jobs", tmp_path / "runs",
                         tmp_path / "projects")
    eng.run_job(job2, executor=_executor(calls), switches=dict(ON),
                verify_fn=lambda s, r, p, started_at=None:
                (True, "ok"),
                jobs_dir=jobs, runs_dir=runs, projects_dir=projs,
                today="2026-12-18", permissions_base=tmp_path,
                change_fn=change_fn)
    assert calls == ["Write a.txt", "Write b.txt"]
    assert job2["status"] == "done"


def test_switch_flipped_off_mid_job_pauses(tmp_path):
    calls = []
    job = _job([{"text": "Write a.txt", "tool": "write_file"},
                {"text": "Write b.txt", "tool": "write_file"}])
    flips = iter([dict(ON), dict(ON, automation=False),
                  dict(ON, automation=False)])
    _run(job, tmp_path, _executor(calls),
         switches_fn=lambda: next(flips),
         reassess_fn=_brain(
             "DECISION: continue\nWHY: keep going anyway"))
    # OFF means cannot use — brain cannot talk past it.
    assert calls == ["Write a.txt"]
    assert job["status"] == "needs_you"


def test_own_mistake_fixed_and_lesson_filed(tmp_path):
    calls = []
    job = _job([{"text": "Write report.txt", "tool": "write_file"},
                {"text": "Write summary.txt", "tool": "write_file"}])
    _run(job, tmp_path,
         _executor(calls, {"Write report.txt": {
             "mistake": "I wrote last week's numbers"}}),
         reassess_fn=_brain(
             "DECISION: replan\nWHY: that was mine, I will fix "
             "the numbers first\nSTEPS:\n"
             "1. Write corrected-report.txt (tool: write_file)"))
    assert calls == ["Write report.txt",
                     "Write corrected-report.txt"]
    lessons = corr.lessons_for("steps-shelf", base=tmp_path)
    assert "mistake" in str(lessons).lower()


def test_unknown_asks_plainly(tmp_path):
    calls = []
    job = _job([{"text": "Write a.txt", "tool": "write_file"},
                {"text": "Write b.txt", "tool": "write_file"}])
    _run(job, tmp_path,
         _executor(calls, {"Write a.txt": {
             "unknown": "whether the shelf is oak or pine"}}),
         reassess_fn=_brain(
             "DECISION: ask\nWHY: I do not know the wood and "
             "will not invent it\nQUESTION: Is the shelf oak "
             "or pine?"))
    assert calls == ["Write a.txt"]
    assert job["status"] == "needs_you"
    assert "oak or pine" in job["stop_reason"]
    assert "do not know" in job["change_announcements"][0]


def test_goal_already_met_stops(tmp_path):
    calls = []
    job = _job([{"text": "Write a.txt", "tool": "write_file"},
                {"text": "Write b.txt", "tool": "write_file"}])
    _run(job, tmp_path,
         _executor(calls, {"Write a.txt": {
             "note": "already done — the shelf is built"}}),
         reassess_fn=_brain(
             "DECISION: stop\nWHY: it is already built"))
    assert calls == ["Write a.txt"]
    assert job["status"] == "done"
    assert job["steps"][1]["status"] == "superseded"


# --- keep-thinking change ------------------------------------------

def test_keep_round_change_parks_instead_of_stale_topic(tmp_path):
    base = str(tmp_path)
    st.create_keep(base=base, topic="the gate latch", switches=ON)
    result = st.run_keep_round(
        base=base, switches=ON,
        generate_fn=_brain(
            "DECISION: ask\nWHY: the gate was replaced\n"
            "QUESTION: The gate is new — still think about "
            "the latch?"),
        change_fn=lambda task: [cw.signal(
            "goal", "the goal changed", "gate replaced")])
    assert result["status"] == "needs_you"
    assert "gate" in result["announcement"]
    assert st.list_keep(base)[0]["parked_reason"]


# --- body ----------------------------------------------------------

@pytest.fixture(autouse=True)
def _human_present(monkeypatch):
    monkeypatch.setattr(safety, "human_present_gate", lambda: True)


class _BodyLink:
    def __init__(self, tilt_after=None, drift=False):
        self.sent = []
        self.positions_map = {"elbow": 0}
        self.tilt = 0
        self.tilt_after = tilt_after
        self.drift = drift

    def send_command(self, command):
        self.sent.append(dict(command))
        if command.get("kind") == "joint":
            target = command.get("target_deg") or 0
            self.positions_map["elbow"] = \
                target - 40 if self.drift else target
        if self.tilt_after is not None and len(self.sent) >= 1:
            self.tilt = self.tilt_after
        return {"ok": True, "reason": "sent", "command": command}

    def status(self):
        return {"attached": True, "heartbeat_alive": True,
                "link_dead": False, "battery_percent": 90,
                "estop_clear": True}

    def positions(self):
        return dict(self.positions_map)

    def sensor_readings(self):
        return {"imu": self.tilt}


_PROFILE = {"name": "testbody",
            "sensors": [{"type": "imu", "where": "torso"}],
            "safety": {"max_tilt_deg": 15,
                       "sensor_thresholds": {"sensor:imu@torso": 100}}}
_STEPS = [{"note": "reach", "command": {
              "kind": "joint", "joint": "elbow", "target_deg": 80}},
          {"note": "lift", "command": {
              "kind": "joint", "joint": "elbow", "target_deg": 70}}]


def test_body_tilt_hard_pauses_movement(tmp_path):
    link = _BodyLink(tilt_after=40)
    result = taskmod.learn_new_task(
        "testbody", "lift the cup", steps=list(_STEPS), link=link,
        check=lambda: {"ok": True, "detail": "cup up"},
        base=tmp_path, switches=dict(ON), profile=_PROFILE,
        generate_fn=_brain("DECISION: continue\nWHY: push on"))
    assert result["ok"] is False and result["paused_for_change"]
    assert len(link.sent) == 1  # second movement never sent
    assert result["reflection"] is not None


def test_body_drift_replans_via_adjust(tmp_path):
    link = _BodyLink(drift=True)
    adjusted = []

    def adjust(attempt, detail, remaining):
        adjusted.append(detail)
        link.drift = False
        return [{"note": "reach slower", "command": {
            "kind": "joint", "joint": "elbow", "target_deg": 75}}]
    result = taskmod.learn_new_task(
        "testbody", "lift the cup", steps=list(_STEPS), link=link,
        check=lambda: {"ok": True, "detail": "cup up"},
        adjust=adjust, base=tmp_path, switches=dict(ON),
        profile=_PROFILE,
        generate_fn=_brain(
            "DECISION: replan\nWHY: elbow is not where I told "
            "it, the plan picture is stale\nSTEPS:\n"
            "1. Reach slower (tool: brain)"))
    assert adjusted and result["ok"] is True


def test_body_person_stop(tmp_path):
    link = _BodyLink()
    result = taskmod.learn_new_task(
        "testbody", "lift the cup", steps=list(_STEPS), link=link,
        check=lambda: {"ok": True, "detail": "cup up"},
        base=tmp_path, switches=dict(ON), profile=_PROFILE,
        change_fn=lambda task, step, phase: [
            cw.person_signal("stop, don't move")],
        generate_fn=_brain("DECISION: continue\nWHY: nearly"))
    assert result["paused_for_change"] and len(link.sent) == 1


# --- remembering what matters --------------------------------------

def test_what_matters_is_remembered():
    assert fm.judge_importance(
        "The spare key is under the blue pot") is not None
    assert fm.judge_importance(
        "I am allergic to peanuts") >= 80
    assert fm.judge_importance(
        "I promised Violet I would finish the song") >= 70
    assert fm.judge_importance("The sky is blue today.") is None


# --- reflection learning loop --------------------------------------

def test_reflection_all_reasons_and_lesson(tmp_path):
    row = refl.reflect(
        kind="steps-shelf", goal="build the shelf",
        did=["measure (done)", "cut (failed: wrong length)"],
        expected="shelf built", actual="cut too short", ok=False,
        facts=["my mistake: read 120 as 102",
               "the wall moved the bracket line"],
        generate_fn=_brain(
            "WHAT_I_DID: measured then cut\n"
            "OUTCOME: wanted a shelf, got a short board\n"
            "WHY: mine — misread the tape; world — bracket "
            "line moved; unknown — whether the saw drifted\n"
            "BETTER: re-measure after marking\n"
            "NEXT_TIME: read the tape twice before cutting\n"
            "UNKNOWN: whether the saw drifted"),
        base=tmp_path, switches=dict(ON))
    assert row["brain_used"] and row["lesson_filed"]
    assert "unknown" in row["why"]
    assert "read the tape twice" in str(corr.lessons_for(
        "steps-shelf", base=tmp_path))
    assert refl.recent(base=tmp_path, kind="steps-shelf")


def test_reflection_no_brain_invents_nothing(tmp_path):
    row = refl.reflect(kind="x", goal="g", did=["did a thing"],
                       expected="e", actual="a", ok=False,
                       base=tmp_path, switches=dict(ON))
    assert row["brain_used"] is False
    assert "beyond the recorded facts" in row["unknown"]
    assert row["next_time"] == "" and not row["lesson_filed"]
    # Master OFF: nothing stored.
    assert refl.reflect(kind="x", goal="g", base=tmp_path,
                        switches={"master": False}) is None


def test_prompts_check_every_angle():
    prompt = cw.reassess_prompt(
        [cw.signal("environment", "x")], goal="g")
    for angle in ("the owner's side", "future-you",
                  "opposite explanation", "missing"):
        assert angle in prompt
    seen = []
    refl.reflect(kind="x", goal="g", ok=True,
                 generate_fn=lambda p: seen.append(p) or
                 "WHAT_I_DID: d\nOUTCOME: o\nWHY: w\n"
                 "BETTER: b\nNEXT_TIME: n\nUNKNOWN: nothing",
                 switches=dict(ON))
    assert "every angle" in seen[0]


def test_connected_system_learns_and_knows_unknowns(tmp_path):
    conn.learn_connection(
        "greenhouse", kind="sensors and vents",
        capabilities=["read temperature", "open vents"],
        limits={"max_temp_c": 35}, switch="body_control",
        base=tmp_path)
    assert conn.observe("greenhouse", {"temp_c": 21},
                        base=tmp_path) == []  # first sight = learn
    sigs = conn.observe("greenhouse", {"temp_c": 31},
                        base=tmp_path)
    assert sigs and "temp_c" in sigs[0]["what"]
    conn.record_control("greenhouse", "read temperature", True,
                        "21C", base=tmp_path)
    block = conn.model_block("greenhouse", switches=dict(ON),
                             base=tmp_path)
    assert "never tried: open vents" in block
    assert "1 worked" in block
    # OFF means cannot use, plainly.
    off = conn.model_block("greenhouse",
                           switches={"body_control": False},
                           base=tmp_path)
    assert "cannot use" in off
    # Biometric prints are never stored.
    conn.learn_connection("cam", limits={"face_template": "x",
                                         "max_zoom": 4},
                          base=tmp_path)
    assert "face_template" not in conn.get("cam", tmp_path)["limits"]


def test_memory_scaling_simulated_years(tmp_path):
    """10-20 years simulated: incremental save, hot load, FTS
    cold search; originals never deleted."""
    import time as _time
    from tools import memory_sqlite as msql
    n = 12000
    rows = [{"id": i + 1, "kind": "semantic",
             "status": "live" if i % 5 else "superseded",
             "text": "Memory %d about the shelf and garden" % i,
             "topic": "shelf", "importance": 55 + i % 40,
             "confidence": 70, "created": "2030-01-01",
             "source": "owner turn"} for i in range(n)]
    rows[7]["text"] = "the needle xyzzy memory"
    rows[7]["status"] = "superseded"
    store = {"schema_version": 1, "rows": rows, "next_id": n + 1,
             "imported_from_memory_json": False}
    db = tmp_path / "memories.db"
    t0 = _time.time()
    msql.save_store(db, store)
    first = _time.time() - t0
    rows[0] = dict(rows[0], text="one changed memory")
    t0 = _time.time()
    msql.save_store(db, store)
    second = _time.time() - t0
    assert second < first / 2, (first, second)
    loaded = msql.load_store(db)
    assert len(loaded["rows"]) == n  # nothing deleted
    hot, total = msql.load_hot_store(db, hot_limit=100)
    assert total == n and len(hot["rows"]) == 100
    assert all(r["status"] == "live" for r in hot["rows"])
    store2 = fm.load_memories(db)
    found = fm.search_cold(store2, "needle xyzzy")
    assert found and "xyzzy" in found[0]["row"]["text"]
