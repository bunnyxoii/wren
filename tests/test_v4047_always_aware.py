"""V40.47 always-aware audit (Bunny Dec 26: brain always
thinking/aware, stops to listen/answer, returns to
thinking/learning/growing, yields, OFF cannot run).

Gaps found: GUI loop had no conversation check (never
yielded, could interrupt); OFF at startup or switched OFF
killed the thread for good (ON never resumed); CLI tick
had no brain (hollow); parked thoughts were lost;
keep-thinking OFF still wandered. Fixes in shared
tools/awareness.py + GUI/CLI wiring parity only.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools import awareness as aw


def _loop(tmp_path, switches, brain=None, active=None):
    return aw.AwarenessLoop(
        switches_fn=lambda: switches, base=str(tmp_path),
        brain_decide=brain or (lambda p, f: "SILENCE"),
        conversation_active_fn=active, interval_s=0.05,
        idle_interval_s=0.05)


def test_off_cannot_read_or_think(tmp_path):
    calls = []
    loop = _loop(tmp_path, {"awareness": False},
                 brain=lambda p, f: calls.append(p) or "hi")
    assert loop.tick() is None
    assert loop.wander_tick(force=True) is None
    assert calls == []
    assert aw.prompt_block(base=str(tmp_path),
                           switches={"awareness": False}) == ""


def test_yields_to_conversation_then_returns(tmp_path):
    calls = []
    state = {"active": True}
    loop = _loop(tmp_path, {"awareness": True},
                 brain=lambda p, f: calls.append(p) or "a thought",
                 active=lambda: state["active"])
    out = loop.tick()
    assert out["outcome"] == "yielded" and calls == []
    state["active"] = False
    out = loop.tick(force=True)
    assert calls and out["thought"] == "a thought"


def test_supervisor_off_then_on_resumes(tmp_path):
    switches = {"awareness": False}
    calls = []
    loop = _loop(tmp_path, switches,
                 brain=lambda p, f: calls.append(p) or "SILENCE")
    # V40.48: OFF refuses to start at all (cannot run);
    # turning ON + start() (GUI tick does this) resumes.
    assert loop.start() is False
    time.sleep(0.25)
    assert calls == []
    switches["awareness"] = True
    assert loop.start() is True
    deadline = time.time() + 3
    while time.time() < deadline and not calls:
        time.sleep(0.05)
    loop.stop()
    assert calls  # ON again: returns to thinking


def test_keep_thinking_off_stops_wandering(tmp_path):
    calls = []
    loop = _loop(tmp_path,
                 {"awareness": True, "keep_thinking": False},
                 brain=lambda p, f: calls.append(p) or "x")
    assert loop.wander_tick(force=True) is None
    assert calls == []


def test_wandering_learns_opinion_and_parks(tmp_path):
    def brain(prompt, facts):
        return ("TOPIC_KIND: people\nTOPIC: neighbours\n"
                "THOUGHT: Mrs Lee checks on everyone.\n"
                "OPINION: checking on people matters\n"
                "REASONS: she does it every week\nSHARE: yes")
    state = {"active": False}
    loop = _loop(tmp_path, {"awareness": True}, brain=brain,
                 active=lambda: state["active"])
    ep = loop.wander_tick(force=True)
    assert ep["outcome"] == "speak"
    ops = aw.current_opinions(str(tmp_path))
    assert ops and "checking on people" in ops[-1]["opinion"]
    # Parked while conversation active at decision time:
    # force wander with active flipping on during brain leg.
    def brain2(prompt, facts):
        state["active"] = True
        return brain(prompt, facts)
    loop.brain_decide = brain2
    loop._last_wander = 0
    ep = loop.wander_tick(force=True)
    assert ep["outcome"] == "parked"
    block = aw.prompt_block(base=str(tmp_path),
                            switches={"awareness": True})
    assert "parked while you stopped to listen" in block


def test_wiring_parity():
    base = Path(__file__).resolve().parent.parent
    gui = (base / "gui" / "app.py").read_text()
    main = (base / "main.py").read_text()
    assert "conversation_active_fn=lambda: self._heartbeat_busy()" in gui
    assert "_aware_decide" in main and "_atexit.register" in main
