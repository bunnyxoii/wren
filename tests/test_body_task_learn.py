"""Learn a new task by trying it (V40.13, tools/body_task_learn.py).

Bunny's order, Dec 9 2026: when Wren meets a task it has never
done — a glass into the dishwasher — it looks up how people do
it, tries it, checks whether it worked, and tries again until
it gets it right, then remembers the working way.

Everything here uses tmp dirs and a stub link or a
FakeBodyLink: no test moves a real body, and no test touches
the real self/.
"""

import copy
import json
import sys
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from tools import body_link as bl
from tools import body_profile as bp
from tools import body_safety as safety
from tools import body_learn as learnmod
from tools import body_task_learn as taskmod

ON = {"master": True, "body_control": True, "body_learning": True}
BODY = "xlerobot"


@pytest.fixture(autouse=True)
def _gates(tmp_path, monkeypatch):
    # Safety-event logging derives its root from BODY_DIR — point
    # it at a fake tree so test runs never touch the real self/.
    monkeypatch.setattr(bp, "BODY_DIR", tmp_path / "self" / "body")
    # A human is present and watching, in both gates.
    monkeypatch.setattr(safety, "human_present_gate", lambda: True)
    monkeypatch.setattr(learnmod, "human_present_gate", lambda: True)


class _StubLink:
    """A body link that always takes the command."""

    def __init__(self):
        self.sent = []

    def send_command(self, command):
        self.sent.append(dict(command))
        return {"ok": True, "reason": "Command sent.",
                "command": command}


class _RefusingLink:
    """A body link that refuses the first N commands."""

    def __init__(self, refuse_first=1):
        self.sent = []
        self._refuse = refuse_first

    def send_command(self, command):
        self.sent.append(dict(command))
        if self._refuse > 0:
            self._refuse -= 1
            return {"ok": False, "reason": "over the limit",
                    "command": None}
        return {"ok": True, "reason": "Command sent.",
                "command": command}


def _cup_steps():
    """The how-to for a glass into the dishwasher: three
    movements, each a body command."""
    return [
        {"note": "pick up the glass",
         "command": {"kind": "joint", "joint": "elbow",
                     "target_deg": 80, "speed_deg_s": 30}},
        {"note": "move over the dishwasher rack",
         "command": {"kind": "joint", "joint": "elbow",
                     "target_deg": 70, "speed_deg_s": 30}},
        {"note": "set the glass down in the rack",
         "command": {"kind": "joint", "joint": "elbow",
                     "target_deg": 60, "speed_deg_s": 30}},
    ]


def _cup_check(outcomes):
    """A check that reports the cup's state, one outcome per
    try: (ok, detail). The last outcome repeats."""
    seen = {"n": 0}

    def check():
        i = seen["n"]
        seen["n"] += 1
        ok, detail = outcomes[min(i, len(outcomes) - 1)]
        return {"ok": ok, "detail": detail}

    return check


def _adjust_slot(attempt, detail, steps):
    """Try a different slot: lower and steadier — a small
    change, inside one safe step."""
    nxt = [dict(s) for s in steps]
    cmd = dict(nxt[-1].get("command") or {})
    cmd["target_deg"] = 55
    nxt[-1]["command"] = cmd
    nxt[-1]["note"] = ("set the glass down in the next slot, "
                       "lower and steadier")
    return nxt


# --- the cup ------------------------------------------------------------


def test_learn_new_task_retries_until_cup_stands(tmp_path):
    """The cup falls over twice, then stands straight — Wren
    tries again with a different slot and remembers the way
    that worked, on the real FakeBodyLink."""
    link = bl.FakeBodyLink(switches=ON, base=tmp_path)
    assert link.attach(copy.deepcopy(
        bp.KNOWN_BODIES["xlerobot"]))["ok"] is True
    check = _cup_check([
        (False, "the cup fell over"),
        (False, "the cup fell over again"),
        (True, "the cup stands straight up and does not move"),
    ])
    result = taskmod.learn_new_task(
        BODY, "put a glass in the dishwasher",
        steps=_cup_steps(), link=link, check=check,
        adjust=_adjust_slot, base=tmp_path, switches=ON)
    assert result["ok"] is True
    assert result["attempts"] == 3
    assert [t["detail"] for t in result["tried"]] == [
        "the cup fell over",
        "the cup fell over again",
        "the cup stands straight up and does not move",
    ]
    # The working steps are saved as a skill, and the scorecard
    # (from the episodes) shows the tries.
    saved = taskmod.skill_steps(
        BODY, "put a glass in the dishwasher", base=tmp_path)
    assert len(saved) == 3
    assert saved[-1]["command"]["target_deg"] == 55
    card = learnmod.scorecard(
        BODY, "put a glass in the dishwasher", base=tmp_path)
    assert card["tries"] == 3
    assert card["success_rate"] == 0.33
    assert taskmod.learned_tasks(BODY, base=tmp_path)[0]["name"] == \
        "put a glass in the dishwasher"
    # A plain-words note says what was learned.
    notes = learnmod.plain_words_notes(BODY, base=tmp_path)
    assert "put a glass in the dishwasher" in notes


def test_learn_first_try_success(tmp_path):
    """When the first try works, it is saved at once."""
    link = _StubLink()
    check = _cup_check([(True, "the cup stands straight up")])
    result = taskmod.learn_new_task(
        BODY, "put a glass in the dishwasher",
        steps=_cup_steps(), link=link, check=check,
        base=tmp_path, switches=ON)
    assert result["ok"] is True
    assert result["attempts"] == 1
    assert len(link.sent) == 3


# --- gates and refusals ---------------------------------------------------


def test_learn_refused_when_learning_off(tmp_path):
    """body_learning OFF: nothing is tried, nothing is saved."""
    link = _StubLink()
    check = _cup_check([(True, "the cup stands straight up")])
    result = taskmod.learn_new_task(
        BODY, "put a glass in the dishwasher",
        steps=_cup_steps(), link=link, check=check,
        base=tmp_path,
        switches={"master": True, "body_control": True,
                  "body_learning": False})
    assert result["ok"] is False
    assert result["attempts"] == 0
    assert link.sent == []
    assert taskmod.skill_steps(
        BODY, "put a glass in the dishwasher", base=tmp_path) == []


def test_learn_refused_when_no_human_present(tmp_path, monkeypatch):
    """No human watching: learning never runs."""
    monkeypatch.setattr(safety, "human_present_gate", lambda: False)
    monkeypatch.setattr(learnmod, "human_present_gate", lambda: False)
    link = _StubLink()
    check = _cup_check([(True, "the cup stands straight up")])
    result = taskmod.learn_new_task(
        BODY, "put a glass in the dishwasher",
        steps=_cup_steps(), link=link, check=check,
        base=tmp_path, switches=ON)
    assert result["ok"] is False
    assert "no human present" in result["reason"]
    assert link.sent == []


def test_learn_refused_without_steps_or_research(tmp_path):
    """No steps and research finds nothing: it asks to be
    taught instead of inventing steps."""
    link = _StubLink()
    check = _cup_check([(True, "the cup stands straight up")])
    result = taskmod.learn_new_task(
        BODY, "put a glass in the dishwasher",
        link=link, check=check, base=tmp_path, switches=ON,
        research_fn=lambda q: {"ok": False, "results": []})
    assert result["ok"] is False
    assert "teach me" in result["reason"]
    assert link.sent == []


def test_learn_refused_without_a_check(tmp_path):
    """No way to tell whether it worked: no learning."""
    link = _StubLink()
    result = taskmod.learn_new_task(
        BODY, "put a glass in the dishwasher",
        steps=_cup_steps(), link=link, check=None,
        base=tmp_path, switches=ON)
    assert result["ok"] is False
    assert "check" in result["reason"]
    assert link.sent == []


def test_learn_research_text_without_movements_refused(tmp_path):
    """Research returns the how-to as text, with no movements:
    it says plainly the steps still need to be turned into
    movements, instead of pretending to try."""
    link = _StubLink()
    check = _cup_check([(True, "the cup stands straight up")])

    def research_steps(query):
        assert "dishwasher" in query
        return {"ok": True, "results": [
            {"title": "How to load a dishwasher",
             "snippet": "Place glasses upside down in the top rack.",
             "source": "example"}]}

    result = taskmod.learn_new_task(
        BODY, "put a glass in the dishwasher",
        link=link, check=check, base=tmp_path, switches=ON,
        research_fn=research_steps)
    assert result["ok"] is False
    assert "turned into movements" in result["reason"]
    assert result["attempts"] == 0
    assert link.sent == []


# --- retry and failure ----------------------------------------------------


def test_learn_gives_up_after_max_attempts(tmp_path):
    """The cup keeps falling: after the limit it says so
    plainly, keeps the tries on file, and saves no skill."""
    link = _StubLink()
    check = _cup_check([(False, "the cup fell over")])
    result = taskmod.learn_new_task(
        BODY, "put a glass in the dishwasher",
        steps=_cup_steps(), link=link, check=check,
        adjust=_adjust_slot, max_attempts=3,
        base=tmp_path, switches=ON)
    assert result["ok"] is False
    assert result["attempts"] == 3
    assert "3 times" in result["reason"]
    assert taskmod.skill_steps(
        BODY, "put a glass in the dishwasher", base=tmp_path) == []
    # The tries are on file as episodes.
    rows = learnmod.episodes(
        BODY, skill="put a glass in the dishwasher", base=tmp_path)
    assert len(rows) == 3
    assert all(r["success"] is False for r in rows)


def test_learn_step_refused_by_body_then_retries(tmp_path):
    """The body refuses the first movement (over a limit): the
    attempt is logged, the approach changes, and it learns."""
    link = _RefusingLink(refuse_first=1)
    check = _cup_check([
        (True, "the cup stands straight up and does not move"),
    ])
    result = taskmod.learn_new_task(
        BODY, "put a glass in the dishwasher",
        steps=_cup_steps(), link=link, check=check,
        adjust=_adjust_slot, base=tmp_path, switches=ON)
    assert result["ok"] is True
    assert result["attempts"] == 2
    assert "over the limit" in result["tried"][0]["detail"]
    # 1 refused step, then a home plus 3 steps on the retry.
    assert len(link.sent) == 5


def test_learn_adjust_returning_none_stops(tmp_path):
    """When the adjuster has no more ideas, it stops and says
    what was tried."""
    link = _StubLink()
    check = _cup_check([(False, "the cup fell over")])
    result = taskmod.learn_new_task(
        BODY, "put a glass in the dishwasher",
        steps=_cup_steps(), link=link, check=check,
        adjust=lambda a, d, s: None, max_attempts=5,
        base=tmp_path, switches=ON)
    assert result["ok"] is False
    assert result["attempts"] == 1
    assert "teach me what to change" in result["reason"]


def test_learn_bad_task_name_refused(tmp_path):
    link = _StubLink()
    check = _cup_check([(True, "fine")])
    result = taskmod.learn_new_task(
        BODY, "", steps=_cup_steps(), link=link, check=check,
        base=tmp_path, switches=ON)
    assert result["ok"] is False
    assert link.sent == []


def test_skill_steps_empty_when_not_learned(tmp_path):
    assert taskmod.skill_steps(BODY, "never learned",
                               base=tmp_path) == []
    assert taskmod.learned_tasks(BODY, base=tmp_path) == []
