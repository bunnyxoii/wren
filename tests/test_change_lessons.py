"""Change-why learning (Bunny Dec 19): possibilities of why,
actions necessary, lesson held, remembered and recalled with
outcomes/durations, conversation topics in decisions, and
Wren's own initiative-gated suggestions. Tmp dirs only; stub
brains; no real body, no live self/."""

import json
import sys
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from tools import body_safety as safety  # noqa: E402
from tools import body_task_learn as taskmod  # noqa: E402
from tools import change_watch as cw  # noqa: E402
from tools import permissions as perms  # noqa: E402
from tools import standing_tasks as st  # noqa: E402
from tools import steps_engine as eng  # noqa: E402

ON = {"master": True, "network": True, "automation": True,
      "browser_control": True, "app_control": False,
      "background_jobs": True, "body_control": True,
      "body_learning": True, "keep_thinking": True,
      "initiative": True}

REPLY = (
    "DECISION: replan\n"
    "WHY: the shelf plan moved under me\n"
    "POSSIBILITIES:\n"
    "- Bunny changed the shelf colour; a new note would tell; "
    "likely\n"
    "  and it fits the blue paint mention\n"
    "- someone else edited the plan; the file stamp would "
    "tell; possible\n"
    "ACTIONS_NECESSARY:\n"
    "1. check the plan stamp\n"
    "2. write the blue step instead\n"
    "LESSON_TO_HOLD: check the stamp before writing shelf steps\n"
    "SUGGESTION: label the shelf boards\n"
    "STEPS:\n"
    "1. Write blue-step.txt (tool: write_file)")


def _seed_memories(base):
    self_dir = Path(base) / "self"
    self_dir.mkdir(parents=True, exist_ok=True)
    rows = [
        {"id": 1, "kind": "semantic", "status": "live",
         "text": "Bunny talked about the blue shelf and the "
                 "secretplankword",
         "topic": "blue shelf", "importance": 80,
         "created": "2026-12-18"},
        {"id": 2, "kind": "semantic", "status": "live",
         "text": "Bunny talked about garden tomatoes",
         "topic": "garden", "importance": 60,
         "created": "2026-12-18"},
        {"id": 3, "kind": "semantic", "status": "superseded",
         "text": "old blue shelf talk that must not enter",
         "topic": "blue shelf", "importance": 99,
         "created": "2026-12-18"},
    ]
    (self_dir / "memories.json").write_text(
        json.dumps({"schema_version": 1, "rows": rows,
                    "next_id": 4}), encoding="utf-8")


# --- parse + prompt -------------------------------------------------

def test_parse_possibilities_actions_lesson_suggestion():
    parsed = cw._parse_reply(REPLY)
    assert parsed["decision"] == "replan"
    assert len(parsed["possibilities"]) == 2
    assert "blue paint mention" in parsed["possibilities"][0]
    assert parsed["actions_necessary"] == [
        "check the plan stamp", "write the blue step instead"]
    assert parsed["lesson"].startswith("check the stamp")
    assert parsed["suggestion"] == "label the shelf boards"
    assert "blue-step" in parsed["steps_text"]


def test_old_reply_without_new_sections_still_works():
    v = cw.reassess(
        [cw.signal("environment", "the shop moved")],
        generate_fn=lambda p: "DECISION: continue\nWHY: fine")
    assert v["decision"] == "continue"
    assert v["possibilities"] == []
    assert v["actions_necessary"] == []
    assert v["lesson"] == "" and v["suggestion"] == ""


def test_prompt_asks_possibilities_and_uses_past(tmp_path):
    sig = [cw.signal("environment", "shelf file moved",
                     "stamp changed")]
    lesson = cw.remember_change(
        tmp_path, sig,
        {"decision": "replan", "why": "moved",
         "possibilities": ["Bunny moved the shelf file; stamp "
                           "would tell; likely"],
         "actions_necessary": ["check the stamp"],
         "lesson": "stamp first"},
        goal="build the shelf", switches=ON)
    cw.record_outcome(tmp_path, lesson["id"], "job ended done",
                      worked=True, duration_s=125, switches=ON,
                      actual_why="Bunny moved the shelf file")
    past = cw.recall_similar(tmp_path, sig, goal="build the shelf",
                             switches=ON)
    prompt = cw.reassess_prompt(
        sig, goal="build the shelf", past_lessons=past,
        conversation_topics=[{"topic": "blue shelf",
                              "text": "talked blue shelf",
                              "created": "2026-12-18"}],
        switches=ON)
    for phrase in ("possibilities of WHY", "more than one",
                   "evidence would tell", "how sure",
                   "never invent facts", "ACTIONS_NECESSARY",
                   "LESSON_TO_HOLD", "SUGGESTION",
                   "Possibilities held then", "stamp first",
                   "actual why: Bunny moved the shelf file",
                   "How long it took before: about 2 minutes",
                   "do not repeat what failed",
                   "What you and the owner talked about",
                   "talked blue shelf"):
        assert phrase in prompt, phrase
    # Suggestion is initiative-gated in the prompt itself.
    off = cw.reassess_prompt(sig, switches=dict(ON,
                                                initiative=False))
    assert "SUGGESTION:" not in off


def test_safety_floor_unchanged_with_possibilities():
    v = cw.reassess(
        [cw.signal("body_link", "heartbeat dead",
                   severity="hard")],
        generate_fn=lambda p: (
            "DECISION: continue\nWHY: push on\n"
            "POSSIBILITIES:\n- link glitch; heartbeat would "
            "tell; possible\nLESSON_TO_HOLD: stop on dead link"),
        switches=ON)
    assert v["decision"] == "ask" and v["guarded"]
    assert v["possibilities"] and v["lesson"]


# --- store / recall / outcome ---------------------------------------

def test_store_dedupe_and_goal_separation(tmp_path):
    sig = [cw.signal("goal", "the goal changed", "blue now")]
    verdict = {"decision": "replan", "why": "blue",
               "possibilities": ["colour changed; note tells; "
                                 "likely"],
               "actions_necessary": ["write blue"],
               "lesson": "check colour"}
    first = cw.remember_change(tmp_path, sig, verdict,
                               goal="build the shelf",
                               switches=ON)
    again = cw.remember_change(
        tmp_path, sig, dict(verdict, lesson="check colour first"),
        goal="build the shelf", switches=ON)
    other = cw.remember_change(tmp_path, sig, verdict,
                               goal="paint the fence", switches=ON)
    assert first["id"] == again["id"] != other["id"]
    assert again["seen_count"] == 2
    assert again["lesson"] == "check colour first"
    store = json.loads(
        (tmp_path / "self" / "change_lessons.json").read_text())
    assert len(store["lessons"]) == 2


def test_recall_ranking_kind_and_tokens(tmp_path):
    cw.remember_change(
        tmp_path,
        [cw.signal("environment", "shelf bracket moved",
                   "wall bracket shifted")],
        {"decision": "replan", "lesson": "shelf bracket lesson"},
        goal="build the shelf", switches=ON)
    cw.remember_change(
        tmp_path,
        [cw.signal("environment", "garden hose moved")],
        {"decision": "continue", "lesson": "hose lesson"},
        goal="water garden", switches=ON)
    cw.remember_change(
        tmp_path, [cw.person_signal("actually wait")],
        {"decision": "ask", "lesson": "listen first"},
        goal="build the shelf", switches=ON)
    recalled = cw.recall_similar(
        tmp_path,
        [cw.signal("environment", "shelf bracket changed",
                   "bracket shifted again")],
        goal="build the shelf", switches=ON)
    assert recalled[0]["lesson"] == "shelf bracket lesson"
    assert recalled[0]["recall_score"] > recalled[-1][
        "recall_score"]


def test_outcome_learning_confirms_possibility_and_duration(
        tmp_path):
    sig = [cw.signal("environment", "file moved")]
    lesson = cw.remember_change(
        tmp_path, sig,
        {"decision": "replan",
         "possibilities": [
             "Bunny renamed the file; stamp would tell; likely",
             "disk error ate the file; log would tell; "
             "unlikely"],
         "actions_necessary": ["check stamp"],
         "lesson": "check stamp"},
        goal="write report", switches=ON)
    cw.record_outcome(tmp_path, lesson["id"], "first try failed",
                      worked=False, duration_s=60, switches=ON)
    row = cw.record_outcome(
        tmp_path, lesson["fingerprint"], "job ended done",
        worked=True, duration_s=180, switches=ON,
        actual_why="Bunny renamed the file herself")
    assert row["confirmed_possibility"].startswith(
        "Bunny renamed")
    assert [o["worked"] for o in row["outcomes"]] == [False, True]
    assert row["durations_s"] == [60.0, 180.0]
    assert cw.format_duration(125) == "about 2 minutes"
    prompt = cw.reassess_prompt(sig, goal="write report",
                                past_lessons=[row], switches=ON)
    assert "Possibility that turned out right" in prompt
    assert "median of 2 recorded" in prompt
    assert "did not work" in prompt


def test_master_off_no_store_no_recall_no_suggestion(tmp_path):
    off = {"master": False, "initiative": True}
    sig = [cw.signal("environment", "shelf moved")]
    assert cw.remember_change(tmp_path, sig, {"decision": "ask"},
                              goal="shelf", switches=off) is None
    assert not (tmp_path / "self"
                / "change_lessons.json").exists()
    _seed_memories(tmp_path)
    assert cw.recall_similar(tmp_path, sig, switches=off) == []
    assert cw.recall_conversation_topics(
        tmp_path, sig, goal="blue shelf", switches=off) == []
    assert cw.make_own_suggestion(
        tmp_path, "tidy the shelf", switches=off) is None
    v = cw.reassess(
        sig, switches=off,
        generate_fn=lambda p: "DECISION: continue\nWHY: w\n"
                              "SUGGESTION: tidy")
    assert v["suggestion"] == ""


def test_conversation_topics_recall_live_only(tmp_path):
    _seed_memories(tmp_path)
    topics = cw.recall_conversation_topics(
        tmp_path, [cw.signal("goal", "the goal changed",
                             "blue shelf now")],
        goal="build the blue shelf", switches=ON)
    assert topics and topics[0]["topic"] == "blue shelf"
    assert "secretplankword" in topics[0]["text"]
    assert all("must not enter" not in t["text"] for t in topics)


def test_own_suggestion_gated_labelled_never_runs(tmp_path):
    assert cw.make_own_suggestion(
        tmp_path, "tidy labels",
        switches=dict(ON, initiative=False)) is None
    made = cw.make_own_suggestion(
        tmp_path, "buy a label maker", why="labels keep falling",
        switches=ON)
    assert made["needs_yes"] is True
    assert "My own idea" in made["announcement"]
    assert "not something you asked for" in made["announcement"]
    assert "I have not done it" in made["announcement"]
    reviews = perms.list_reviews(tmp_path)
    assert any("label maker" in str(r) for r in reviews)


# --- steps engine integration ---------------------------------------

def _dirs(tmp_path):
    jobs, runs, projs = (tmp_path / "jobs", tmp_path / "runs",
                         tmp_path / "projects")
    for d in (jobs, runs, projs):
        d.mkdir(parents=True, exist_ok=True)
    proj = projs / "shelf"
    proj.mkdir(exist_ok=True)
    (proj / "tasks.md").write_text("- [ ] build the shelf\n",
                                   encoding="utf-8")
    return jobs, runs, projs


def _run_job(job, tmp_path, calls, brain):
    jobs, runs, projs = _dirs(tmp_path)

    def executor(step, project_dir, attempt=1):
        calls.append(step["text"])
        out = {"ok": True, "tool": step.get("tool"),
               "needs_you": False, "verified": True,
               "note": "did %s" % step["text"]}
        if step["text"] == "Write plan.txt":
            out["goal_changed"] = "Bunny wants the blue shelf now"
        return out

    return eng.run_job(
        job, executor=executor, switches=dict(ON),
        verify_fn=lambda s, r, p, started_at=None: (True, "ok"),
        jobs_dir=jobs, runs_dir=runs, projects_dir=projs,
        today="2026-12-19", permissions_base=tmp_path,
        reassess_fn=brain)


def _job():
    job = eng.new_job(
        "shelf", 0, "build the shelf",
        [{"text": "Write plan.txt", "tool": "write_file"},
         {"text": "Write old-step.txt", "tool": "write_file"}])
    job["status"] = "approved"
    return job


def test_steps_forbidden_held_actions_never_become_steps(
        tmp_path):
    _seed_memories(tmp_path)
    calls, prompts = [], []

    def brain(prompt):
        prompts.append(prompt)
        if "POSSIBILITIES" in prompt:
            return (
                "DECISION: replan\nWHY: goal moved\n"
                "POSSIBILITIES:\n- colour changed; note tells; "
                "likely\n- plan edited; stamp tells; possible\n"
                "ACTIONS_NECESSARY:\n- delete the old shelf file\n"
                "- buy blue paint\n"
                "LESSON_TO_HOLD: never delete shelf files "
                "without asking\n"
                "SUGGESTION: buy a label maker\n"
                "STEPS:\n1. Write blue-step.txt "
                "(tool: write_file)")
        return ("WHAT_I_DID: wrote\nOUTCOME: done\nWHY: goal "
                "moved\nBETTER: check first\nNEXT_TIME: check\n"
                "UNKNOWN: nothing")

    job = _job()
    _run_job(job, tmp_path, calls, brain)
    # Only the safe replan step ran — held forbidden actions,
    # lesson and suggestion never became steps.
    assert calls == ["Write plan.txt", "Write blue-step.txt"]
    assert job["status"] == "done"
    assert job["duration_s"] >= 0
    event = job["change_events"][0]
    assert event["possibilities"] and event["lesson_id"]
    assert event["actions_necessary"][0].startswith("delete")
    assert event["suggestion"] == "buy a label maker"
    assert event["conversation_topics"] == ["blue shelf"]
    assert any("secretplankword" in p for p in prompts)
    store_text = (tmp_path / "self"
                  / "change_lessons.json").read_text()
    # Conversation text is not copied into the lessons store.
    assert "secretplankword" not in store_text
    lesson = json.loads(store_text)["lessons"][0]
    assert lesson["outcomes"][-1]["worked"] is True
    assert lesson["outcomes"][-1]["duration_s"] is not None
    assert "job ended done" in lesson["outcomes"][-1]["outcome"]


def test_steps_second_similar_job_prompt_holds_lesson(tmp_path):
    _seed_memories(tmp_path)
    calls = []

    def brain1(prompt):
        if "POSSIBILITIES" in prompt:
            return REPLY
        return "WHAT_I_DID: x\nOUTCOME: y\nWHY: z\nBETTER: b\n" \
               "NEXT_TIME: n\nUNKNOWN: nothing"

    _run_job(_job(), tmp_path, calls, brain1)
    prompts = []

    def brain2(prompt):
        prompts.append(prompt)
        if "POSSIBILITIES" in prompt:
            return ("DECISION: continue\nWHY: held lesson says "
                    "the blue step is right\n"
                    "POSSIBILITIES:\n- colour changed again; "
                    "note tells; likely\n"
                    "ACTIONS_NECESSARY:\n- carry on\n"
                    "LESSON_TO_HOLD: check the stamp before "
                    "writing shelf steps")
        return "WHAT_I_DID: x\nOUTCOME: y\nWHY: z\nBETTER: b\n" \
               "NEXT_TIME: n\nUNKNOWN: nothing"

    job2 = _job()
    _run_job(job2, tmp_path, calls, brain2)
    reassess_prompts = [p for p in prompts
                        if "POSSIBILITIES" in p]
    assert reassess_prompts
    held = reassess_prompts[0]
    assert "check the stamp before writing shelf steps" in held
    assert "Bunny changed the shelf colour" in held
    assert "job ended done" in held
    assert "How long it took before" in held
    assert job2["change_events"][0]["past_lesson_ids"]


# --- standing tasks --------------------------------------------------

def test_standing_change_held_and_outcome(tmp_path):
    base = str(tmp_path)
    st.create_keep(base=base, topic="the gate latch",
                   switches=ON)
    result = st.run_keep_round(
        base=base, switches=ON,
        generate_fn=lambda p: (
            "DECISION: ask\nWHY: gate replaced\n"
            "POSSIBILITIES:\n- new gate fitted; photo tells; "
            "likely\n- latch renamed; list tells; possible\n"
            "ACTIONS_NECESSARY:\n- buy a new latch\n"
            "LESSON_TO_HOLD: check the gate before latch work\n"
            "SUGGESTION: photograph the gate\n"
            "QUESTION: The gate is new — still think latch?"),
        change_fn=lambda task: [cw.signal(
            "goal", "the goal changed", "gate replaced")])
    assert result["status"] == "needs_you"
    assert result["possibilities"] and result["change_lesson_id"]
    assert result["suggestion"] == "photograph the gate"
    task = st.list_keep(base)[0]
    history = " ".join(h.get("what") or ""
                       for h in task.get("history") or [])
    assert "check the gate before latch work" in history
    assert result["change_lesson_id"] in history
    # Forbidden held action never became the next step.
    assert "buy" not in (task.get("next_step") or "")
    lesson = cw.recent_change_lessons(base, switches=ON)[0]
    assert lesson["outcomes"][-1]["worked"] is None
    assert lesson["outcomes"][-1]["duration_s"] is not None


def test_review_proposals_own_suggestion_with_memory(tmp_path):
    _seed_memories(tmp_path)
    sig = [cw.signal("environment", "shelf file moved")]
    lesson = cw.remember_change(
        tmp_path, sig,
        {"decision": "replan", "lesson": "stamp first",
         "possibilities": ["file renamed; stamp tells; likely"]},
        goal="build the shelf", switches=ON)
    cw.record_outcome(tmp_path, lesson["id"], "job ended done",
                      worked=True, duration_s=300, switches=ON)
    prompts = []

    def brain(prompt):
        prompts.append(prompt)
        return "SUGGEST: label the shelf boards | boards keep " \
               "getting mixed up"

    out = st.review_proposals(str(tmp_path), generate_fn=brain,
                              switches=ON)
    assert len(out) == 1 and out[0]["task"] is None
    assert "My own idea" in out[0]["announcement"]
    assert "I have not done it" in out[0]["announcement"]
    assert st.list_active(str(tmp_path)) == []
    assert "secretplankword" in prompts[0]
    assert "stamp first" in prompts[0]
    assert "about 5 minutes" in prompts[0]
    # Initiative OFF: no own thinking pass at all.
    called = []
    out = st.review_proposals(
        str(tmp_path),
        generate_fn=lambda p: called.append(p) or "SUGGEST: x | y",
        switches=dict(ON, initiative=False))
    assert out == [] and called == []


# --- body ------------------------------------------------------------

@pytest.fixture(autouse=True)
def _human_present(monkeypatch):
    monkeypatch.setattr(safety, "human_present_gate", lambda: True)


class _BodyLink:
    def __init__(self, drift=False):
        self.sent = []
        self.positions_map = {"elbow": 0}
        self.drift = drift

    def send_command(self, command):
        self.sent.append(dict(command))
        if command.get("kind") == "joint":
            target = command.get("target_deg") or 0
            self.positions_map["elbow"] = \
                target - 40 if self.drift else target
        return {"ok": True, "reason": "sent", "command": command}

    def status(self):
        return {"attached": True, "heartbeat_alive": True,
                "link_dead": False, "battery_percent": 90,
                "estop_clear": True}

    def positions(self):
        return dict(self.positions_map)

    def sensor_readings(self):
        return {"imu": 0}


_PROFILE = {"name": "testbody",
            "sensors": [{"type": "imu", "where": "torso"}],
            "safety": {"max_tilt_deg": 15,
                       "sensor_thresholds": {"sensor:imu@torso": 100}}}
_STEPS = [{"note": "reach", "command": {
              "kind": "joint", "joint": "elbow", "target_deg": 80}},
          {"note": "lift", "command": {
              "kind": "joint", "joint": "elbow", "target_deg": 70}}]


def test_body_change_lesson_outcome_and_duration(tmp_path):
    link = _BodyLink(drift=True)

    def adjust(attempt, detail, remaining):
        link.drift = False
        return [{"note": "reach slower", "command": {
            "kind": "joint", "joint": "elbow", "target_deg": 75}}]

    result = taskmod.learn_new_task(
        "testbody", "lift the cup", steps=list(_STEPS), link=link,
        check=lambda: {"ok": True, "detail": "cup up"},
        adjust=adjust, base=tmp_path, switches=dict(ON),
        profile=_PROFILE,
        generate_fn=lambda p: (
            "DECISION: replan\nWHY: elbow not where told\n"
            "POSSIBILITIES:\n- joint slipped; position tells; "
            "likely\n- sensor misread; re-read tells; possible\n"
            "ACTIONS_NECESSARY:\n- delete the cup\n"
            "LESSON_TO_HOLD: reach slower when elbow drifts\n"
            "STEPS:\n1. Reach slower (tool: brain)"))
    assert result["ok"] is True
    assert result["possibilities"] and result["change_lesson_ids"]
    assert result["duration_s"] >= 0
    # Held forbidden action never became a movement.
    assert all(c.get("kind") in ("joint", "home")
               for c in link.sent)
    lesson = cw.recent_change_lessons(tmp_path, switches=ON)[0]
    outcomes = [o["outcome"] for o in lesson["outcomes"]]
    assert any("replanned the movements" in o for o in outcomes)
    assert lesson["outcomes"][-1]["worked"] is True
    assert lesson["outcomes"][-1]["duration_s"] is not None


def test_long_input_and_long_reply_handling(tmp_path):
    """GPU hard-test shape, locally: 10-paragraph input and a
    very long brain reply must not crash or balloon the store."""
    paragraphs = "\n\n".join(
        "Paragraph %d about the shelf bracket, the blue paint, "
        "the stamp, and what changed in the workshop. " % i * 20
        for i in range(10))
    sig = [cw.signal("environment", "shelf bracket moved",
                     paragraphs)]
    long_reply = (
        "DECISION: ask\nWHY: " + "thinking it through. " * 500
        + "\nPOSSIBILITIES:\n"
        + "\n".join("- possibility %d; evidence would tell; "
                    "possible" % i for i in range(50))
        + "\nACTIONS_NECESSARY:\n"
        + "\n".join("- action %d" % i for i in range(50))
        + "\nLESSON_TO_HOLD: " + "hold this. " * 200
        + "\nQUESTION: Which shelf did you mean?")
    v = cw.reassess(sig, goal=paragraphs,
                    generate_fn=lambda p: long_reply, switches=ON)
    assert v["decision"] == "ask"
    assert len(v["possibilities"]) <= 8
    assert len(v["actions_necessary"]) <= 8
    assert len(v["announcement"]) <= 600
    lesson = cw.remember_change(tmp_path, sig, v,
                                goal=paragraphs, switches=ON)
    assert lesson and len(lesson["goal"]) <= 300
    recalled = cw.recall_similar(tmp_path, sig, goal=paragraphs,
                                 switches=ON)
    assert recalled and recalled[0]["id"] == lesson["id"]
