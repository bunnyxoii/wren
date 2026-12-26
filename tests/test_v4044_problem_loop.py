from pathlib import Path
BASE = Path(__file__).resolve().parent.parent
from tools import problem_loop as pl
from tools import persona, awareness as aw
import random

JAR = "The jar lid is stuck and won't open, help me figure out how to open it"

def test_open_persist_and_tried(tmp_path):
    b = str(tmp_path)
    r = pl.observe_turn(JAR, base=b)
    assert r["action"] == "opened"
    r = pl.observe_turn("I tried twisting it with a towel, that didn't work, still stuck", base=b)
    assert r["action"] == "approach"
    probs = pl.open_problems(b)
    assert len(probs) == 1 and probs[0]["status"] == "active"
    assert probs[0]["approaches"] and "towel" in probs[0]["approaches"][0]["approach"]
    # append-only store exists, nothing deleted
    assert (Path(b) / "self" / "problem_solving.jsonl").exists()
    assert "jar" in pl.prompt_block(base=b).lower()

def test_park_preempt_and_resume_plain_words(tmp_path):
    b = str(tmp_path)
    pl.observe_turn(JAR, base=b)
    r = pl.observe_turn("Wait, my pills are more important, do that first and leave it for now", base=b)
    assert r["action"] == "parked"
    assert pl.open_problems(b)[0]["status"] == "parked"
    r = pl.observe_turn("Ok go back to that jar thing, where were we with it?", base=b)
    assert r["action"] == "resumed"
    assert pl.open_problems(b)[0]["status"] == "active"

def test_solved_and_moved_on_kept_not_deleted(tmp_path):
    b = str(tmp_path)
    pl.observe_turn(JAR, base=b)
    r = pl.observe_turn("That worked, got it open!", base=b)
    assert r["action"] == "solved"
    assert pl.open_problems(b) == []
    assert pl.current_problems(b)[0]["status"] == "solved"  # archived
    pid = pl.open_problem("the leaking tap", base=b)
    pl.record(pid, "moved_on", base=b, status="moved_on",
              reason="I decide to move on for now")
    assert pl.current_problems(b)[-1]["status"] == "moved_on"
    # a moved-on/parked problem can be resumed later by id record
    pl.record(pid, "resumed", base=b, status="active")
    assert pl.open_problems(b)[0]["problem_id"] == pid

def test_prioritize_need_active_parked(tmp_path):
    b = str(tmp_path)
    pl.open_problem("parked low thing", base=b, priority=10)
    pid = pl.open_problem("active jar", base=b, priority=50)
    pl.record(pl.current_problems(b)[0]["problem_id"], "parked",
              base=b, status="parked")
    ranked = pl.prioritize(pl.open_problems(b))
    assert ranked[0]["problem_id"] == pid  # active outranks parked
    r = pl.observe_turn("What should we do first, can you prioritize?", base=b)
    assert r["action"] == "priority" and r["problems"]

def test_loop_tick_different_way_until_decision(tmp_path):
    b = str(tmp_path)
    pl.open_problem("jar lid stuck", base=b)
    replies = iter([
        "APPROACH: run warm water over the lid\nDECISION: continue\nREASON: heat may loosen it",
        "APPROACH: park it, pills matter more\nDECISION: park\nREASON: more important thing first",
    ])
    brain = lambda p, f: {"words": next(replies)}
    r = pl.loop_tick(base=b, switches={"awareness": True, "keep_thinking": True}, brain_decide=brain)
    assert r["action"] == "continue"
    r = pl.loop_tick(base=b, switches={"awareness": True, "keep_thinking": True}, brain_decide=brain)
    assert r["action"] == "park"
    p = pl.open_problems(b)[0]
    assert p["status"] == "parked" and len(p["approaches"]) == 2
    # need/person present yields and parks, never drops
    pl.record(p["problem_id"], "resumed", base=b, status="active")
    r = pl.loop_tick(base=b, switches={}, brain_decide=brain, need=True)
    assert r["action"] == "yielded"
    assert pl.open_problems(b)[0]["status"] == "parked"

def test_switch_off_cannot_run_loop(tmp_path):
    b = str(tmp_path)
    pl.open_problem("jar lid stuck", base=b)
    brain = lambda p, f: {"words": "APPROACH: x\nDECISION: continue\nREASON: y"}
    for sw in ({"awareness": False}, {"keep_thinking": False}, {"master": False}):
        assert pl.loop_tick(base=b, switches=sw, brain_decide=brain) is None
    assert pl.open_problems(b)[0]["approaches"] == []

def test_awareness_problem_outranks_wandering_and_off(tmp_path):
    b = str(tmp_path)
    pl.open_problem("jar lid stuck", base=b)
    brain = lambda p, f: {"words": "APPROACH: tap the lid edge\nDECISION: continue\nREASON: breaks the seal"}
    loop = aw.AwarenessLoop(switches={"awareness": True, "keep_thinking": True},
                            base=b, brain_decide=brain, rng=random.Random(1))
    ep = loop.wander_tick(force=True)
    assert ep["kind"] == "problem_loop"
    loop2 = aw.AwarenessLoop(switches={"awareness": False}, base=b,
                             brain_decide=brain, rng=random.Random(1))
    assert loop2.wander_tick(force=True) is None

def test_kernel_and_parity_and_version():
    k = " ".join(persona.KERNEL_LINES).lower()
    assert "keep the loop running" in k
    assert "go back to it later" in k
    assert "prioritize" in k and "never" in k and "silently dropped" in k
    main = (BASE / "main.py").read_text()
    gui = (BASE / "gui" / "chat.py").read_text()
    assert "problem_loop" in main and "problem_loop" in gui
    assert 'VERSION = "Wren V40.' in main  # dynamic since V40.45

def test_stranger_does_not_open_problem(tmp_path):
    r = pl.observe_turn(JAR, is_owner=False, base=str(tmp_path))
    assert r["action"] == "none"
    assert pl.open_problems(str(tmp_path)) == []
