"""V40.38 fixes from the Dec 24, 2026 local test (Dolphin 8B).

1. "that thing with the garden gate, it kind of matters, keep
   it in mind somehow for me" was judged NEITHER and silently
   dropped, while the reply promised to remember it. Explicit
   hold-it asks are strong signs: judged neither -> ask_pin,
   never silent drop.
2. Asked about a kitchen-doorway bump with no body attached,
   Wren claimed "my senses are connected to my robot body
   right now". The kernel now grounds the default: unless the
   conversation says a body is connected, none is.
"""
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from tools import important_memory as im  # noqa: E402


def test_keep_it_in_mind_neither_asks(tmp_path):
    r = im.observe_turn(
        "Hmm, that thing with the garden gate, it kind of "
        "matters, keep it in mind somehow for me.",
        is_owner=True, base=str(tmp_path),
        generate_fn=lambda p: "NEITHER")
    assert r["action"] == "ask_pin"
    assert im.open_items(base=str(tmp_path)) == []


def test_keep_it_in_mind_important_pins(tmp_path):
    r = im.observe_turn(
        "that thing with the garden gate, it kind of "
        "matters, keep it in mind somehow for me",
        is_owner=True, base=str(tmp_path),
        generate_fn=lambda p: "IMPORTANT")
    assert r["action"] == "pinned"


def test_casual_meme_still_none(tmp_path):
    r = im.observe_turn(
        "remember this funny meme about cats",
        is_owner=True, base=str(tmp_path),
        generate_fn=lambda p: "NEITHER")
    assert r["action"] == "none"


def test_judge_prompt_teaches_vague_hold_it():
    seen = {}

    def gen(prompt):
        seen["p"] = prompt
        return "IMPORTANT"

    im.brain_judge("keep it in mind somehow", "important", gen)
    assert "garden gate" in seen["p"]
    assert "keep it in mind somehow" in seen["p"]


def test_persona_body_default_none_connected():
    from tools import persona
    text = "\n".join(persona.KERNEL_LINES)
    assert "Unless this conversation itself tells you a body is" \
        in text
    assert "never claim your senses" in text


def test_topic_switches_not_switches_help():
    from tools import feature_help as fh
    assert fh.match_feature_help(
        "Last one for now, after all these topic switches: "
        "what is still important to me that you are holding "
        "onto, who is Biscuit, and when are the pills?") is None
    assert fh.match_feature_help(
        "how do I use the Switches tab") == "switches"
    assert fh.match_feature_help(
        "what is the master switch") == "switches"
