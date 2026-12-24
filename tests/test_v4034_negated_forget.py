"""V40.34: negated-forget = remember-request, never retirement.
Bug Dec 24 2026 local test: "my sister's recital on June 3
matters a lot to me, please don't let me forget it" was read
as retire ("forget it" inside it) and never pinned."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools import important_memory as im

REMEMBER = [
    "my sister's recital on June 3 matters a lot to me, please don't let me forget it",
    "please dont let me forget the appointment",
    "don't let me forget the rent is due friday",
    "do not let me forget this",
    "never let me forget this",
    "please don't forget my birthday",
    "dont forget the tickets",
    "make sure I don't forget the pills",
    "make sure we dont forget the meeting",
    "help me remember the keys are in the blue bowl",
    "help me remmember this address",
    "remind me so I don't forget the call",
    "keep me from forgetting the anniversary",
    "don't let me lose track of the deadline",
    "promise you'll remind me about the recital",
]
RETIRE = [
    "forget it",
    "never mind the pills, that's sorted",
    "you can forget that now",
    "forget about it",
    "that's done, drop it",
    "not needed anymore",
]

def test_remember_requests_are_not_retire():
    for t in REMEMBER:
        assert im.candidate(t) in ("important", "need"), t

def test_exact_bug_phrasing_pins(tmp_path):
    r = im.observe_turn(REMEMBER[0], is_owner=True, base=str(tmp_path))
    assert r["action"] == "pinned", r
    items = im.open_items(str(tmp_path))
    assert len(items) == 1 and "June 3" in items[0]["text"]

def test_dont_without_apostrophe_pins(tmp_path):
    r = im.observe_turn("please dont let me forget the appointment",
                        is_owner=True, base=str(tmp_path))
    assert r["action"] == "pinned", r

def test_true_retirement_still_retires(tmp_path):
    im.observe_turn("this matters to me, don't let me forget the recital",
                    is_owner=True, base=str(tmp_path))
    assert len(im.open_items(str(tmp_path))) == 1
    r = im.observe_turn("never mind the recital, you can forget that now",
                        is_owner=True, base=str(tmp_path))
    assert r["action"] == "retired", r
    assert im.open_items(str(tmp_path)) == []
    # archived, never deleted
    assert im.load_items(str(tmp_path))[0]["status"] == "retired"

def test_retire_family_candidates():
    for t in RETIRE:
        assert im.candidate(t) == "retire", t

def test_casual_not_pinned():
    assert im.candidate("nice weather today") is None

def test_stranger_never_pins(tmp_path):
    r = im.observe_turn(REMEMBER[0], is_owner=False, base=str(tmp_path))
    assert r["action"] == "none"
    assert im.open_items(str(tmp_path)) == []
