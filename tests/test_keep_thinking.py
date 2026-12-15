"""Keep thinking / keep working (V40.20, Bunny Dec 14 ~23:55):
no step limit, no round limit — think a piece, do other
things, come back and think more, until solved or she stops it.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools import standing_tasks as st  # noqa: E402
from tools import steps_engine as eng  # noqa: E402

ON = {"master": True, "keep_thinking": True}


def _brain(replies):
    it = iter(replies)
    return lambda prompt: next(it)


def test_chat_door_create_list_stop(tmp_path):
    base = str(tmp_path)
    reply = st.handle_chat_turn(
        "keep thinking about how to fix the gate latch",
        base=base, switches=ON)
    assert "no limit" in reply
    keeps = st.list_keep(base)
    assert len(keeps) == 1 and keeps[0]["kind"] == "keep_thinking"
    listing = st.handle_chat_turn(
        "what are you still thinking about?", base=base, switches=ON)
    assert "gate latch" in listing and "0 rounds" in listing
    stopped = st.handle_chat_turn(
        "stop thinking about the gate latch", base=base, switches=ON)
    assert "Stopped thinking" in stopped
    assert st.list_keep(base) == []
    # Progress/history never deleted.
    assert st.list_all(base)[0]["status"] == "stopped"


def test_keep_working_and_until_solved(tmp_path):
    base = str(tmp_path)
    reply = st.handle_chat_turn(
        "keep working on the song arrangement until it is solved",
        base=base, switches=ON)
    assert reply and "working on" in reply
    task = st.list_keep(base)[0]
    assert task["kind"] == "keep_working"
    assert task["end_condition"] == "it is solved"


def test_rounds_progress_rotation_and_restart(tmp_path):
    base = str(tmp_path)
    st.create_keep(base=base, topic="topic alpha", switches=ON)
    st.create_keep(base=base, topic="topic beta", switches=ON)
    gen = _brain([
        "FIGURED: alpha part one\nSTILL: alpha rest\nNEXT: alpha next\nSTATUS: continue",
        "FIGURED: beta part one\nSTILL: beta rest\nNEXT: beta next\nSTATUS: continue",
        "FIGURED: alpha part two\nSTILL: less\nNEXT: finish alpha\nSTATUS: continue",
    ])
    r1 = st.run_keep_round(base=base, generate_fn=gen, switches=ON)
    r2 = st.run_keep_round(base=base, generate_fn=gen, switches=ON)
    # Rotation: alpha, then beta (interleaving), then alpha again.
    assert r1["task"]["title"] == "topic alpha"
    assert r2["task"]["title"] == "topic beta"
    r3 = st.run_keep_round(base=base, generate_fn=gen, switches=ON)
    assert r3["task"]["title"] == "topic alpha" and r3["rounds"] == 2
    # Restart = fresh read from disk; progress survives.
    alpha = [t for t in st.list_keep(base)
             if t["title"] == "topic alpha"][0]
    assert alpha["figured_out"] == ["alpha part one", "alpha part two"]
    assert alpha["next_step"] == "finish alpha"


def test_no_round_limit_many_rounds(tmp_path):
    base = str(tmp_path)
    st.create_keep(base=base, topic="a hard problem", switches=ON)
    for i in range(30):
        r = st.run_keep_round(
            base=base, switches=ON,
            generate_fn=lambda p, i=i: (
                "FIGURED: piece %d\nSTILL: more\nNEXT: next piece\n"
                "STATUS: continue" % i))
        assert r and r["rounds"] == i + 1
    assert st.list_keep(base)[0]["rounds"] == 30


def test_solved_completes_and_announces(tmp_path):
    base = str(tmp_path)
    st.create_keep(base=base, topic="the riddle", switches=ON)
    r = st.run_keep_round(
        base=base, switches=ON,
        generate_fn=lambda p: ("FIGURED: the answer is 42\n"
                               "STILL: nothing\nNEXT: tell Bunny\n"
                               "STATUS: solved"))
    assert r["status"] == "solved" and "finished thinking" in r["announcement"]
    assert st.list_keep(base) == []
    assert st.list_all(base)[0]["status"] == "done"


def test_needs_info_parks_others_continue(tmp_path):
    base = str(tmp_path)
    st.create_keep(base=base, topic="needs a fact", switches=ON)
    st.create_keep(base=base, topic="other topic", switches=ON)
    gen = _brain([
        "FIGURED: stuck\nSTILL: the fact\nNEXT: ask\n"
        "STATUS: needs_info\nQUESTION: What colour is the gate?",
        "FIGURED: other progress\nSTILL: more\nNEXT: go on\nSTATUS: continue",
    ])
    r1 = st.run_keep_round(base=base, generate_fn=gen, switches=ON)
    assert r1["status"] == "needs_info" and "parked" in r1["announcement"]
    r2 = st.run_keep_round(base=base, generate_fn=gen, switches=ON)
    assert r2["task"]["title"] == "other topic"
    # Saying keep thinking again unparks it.
    st.handle_chat_turn("keep thinking about needs a fact",
                        base=base, switches=ON)
    parked = [t for t in st.list_keep(base)
              if t["title"] == "needs a fact"][0]
    assert not parked["parked_reason"]


def test_needs_info_research_when_web_on(tmp_path):
    base = str(tmp_path)
    st.create_keep(base=base, topic="look it up topic", switches=ON)
    sw = dict(ON, web=True, network=True)
    r = st.run_keep_round(
        base=base, switches=sw,
        generate_fn=lambda p: ("FIGURED: stuck\nSTILL: fact\nNEXT: look\n"
                               "STATUS: needs_info\nQUESTION: gate colour?"),
        research_fn=lambda q: "the gate is green")
    assert r["status"] == "continue"
    assert "Looked up" in st.list_keep(base)[0]["figured_out"][-1]


def test_money_next_step_parks_needs_you(tmp_path):
    base = str(tmp_path)
    st.create_keep(base=base, topic="buying plan", switches=ON)
    r = st.run_keep_round(
        base=base, switches=ON,
        generate_fn=lambda p: ("FIGURED: a plan\nSTILL: buying\n"
                               "NEXT: buy the part online\nSTATUS: continue"))
    assert r["status"] == "needs_you"
    assert st.list_keep(base)[0]["parked_reason"]


def test_switch_off_and_master_off_block(tmp_path):
    base = str(tmp_path)
    reply = st.handle_chat_turn(
        "keep thinking about x", base=base,
        switches={"master": True, "keep_thinking": False})
    assert "switch is OFF" in reply and st.list_keep(base) == []
    reply = st.handle_chat_turn(
        "keep thinking about x", base=base,
        switches={"master": False, "keep_thinking": True})
    assert "Master switch is OFF" in reply and st.list_keep(base) == []
    st.create_keep(base=base, topic="x", switches=ON)
    assert st.run_keep_round(
        base=base, generate_fn=lambda p: "FIGURED: y\nSTATUS: continue",
        switches={"master": False, "keep_thinking": True}) is None
    assert st.list_keep(base)[0]["rounds"] == 0


def test_busy_chat_wins_round_waits(tmp_path):
    base = str(tmp_path)
    st.create_keep(base=base, topic="interrupted topic", switches=ON)
    assert st.run_keep_round(
        base=base, generate_fn=lambda p: "FIGURED: y\nSTATUS: continue",
        switches=ON, busy_fn=lambda: True) is None
    assert st.list_keep(base)[0]["rounds"] == 0
    # Quiet again: the round resumes.
    r = st.run_keep_round(
        base=base, generate_fn=lambda p: "FIGURED: y\nSTATUS: continue",
        switches=ON, busy_fn=lambda: False)
    assert r["rounds"] == 1


def test_self_started_needs_initiative(tmp_path):
    base = str(tmp_path)
    ok, msg = st.create_keep(base=base, topic="own idea",
                             origin="self", switches=ON)
    assert not ok and "initiative" in msg
    ok, task = st.create_keep(
        base=base, topic="own idea", origin="self",
        switches=dict(ON, initiative=True))
    assert ok and task["origin"] == "self"


def test_guest_cannot_create(tmp_path):
    base = str(tmp_path)
    assert st.handle_chat_turn(
        "keep thinking about secrets", base=base,
        speaker="guest", switches=ON) is None
    assert st.list_keep(base) == []


def test_job_over_ten_steps_completes(tmp_path):
    # Cap removal at the engine level: 25 steps all run.
    steps, trimmed = eng.parse_plan_text(
        "\n".join("%d. Step %d (tool: brain)" % (i, i)
                  for i in range(1, 26)))
    assert len(steps) == 25 and trimmed is False


def test_stop_matches_full_long_topic(tmp_path):
    sw = {"master": True, "keep_thinking": True}
    topic = ("how to arrange a tiny studio so drums, synth "
             "and vocals each get their own corner")
    st.handle_chat_turn("keep thinking about " + topic,
                        base=tmp_path, switches=sw)
    out = st.handle_chat_turn("stop thinking about " + topic,
                              base=tmp_path, switches=sw)
    assert "Stopped" in out
    assert st.list_keep(tmp_path) == []


def test_empty_brain_reply_parks_plainly(tmp_path):
    sw = {"master": True, "keep_thinking": True}
    st.handle_chat_turn("keep thinking about the roof",
                        base=tmp_path, switches=sw)
    r = st.run_keep_round(base=tmp_path,
                          generate_fn=lambda p: "",
                          switches=sw)
    assert r["status"] == "needs_you"
    assert "no brain" in r["announcement"]
    assert st.list_keep(tmp_path)[0]["parked_reason"]


def test_think_trace_not_filed_as_progress(tmp_path):
    sw = {"master": True, "keep_thinking": True}
    st.handle_chat_turn("keep thinking about the roof",
                        base=tmp_path, switches=sw)
    reply = ("<think>secret reasoning here</think>\n"
             "The north slope sheds water fastest.\n"
             "NEXT: check the flashing\nSTATUS: continue")
    r = st.run_keep_round(base=tmp_path,
                          generate_fn=lambda p: reply, switches=sw)
    assert "secret reasoning" not in r["figured"]
    assert "north slope" in r["figured"]
