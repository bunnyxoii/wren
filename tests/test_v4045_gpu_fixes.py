"""V40.45 fixes from the V40.44 large-brain GPU test.

Real bugs: a correction matched unrelated questions on one
generic word ("note") and its value leaked into sealed-
envelope / body answers; reasoning preamble + stray brace
leaked into replies; phone/mid kernel tiers drifted/bloated
(person lines dropped, budgets broken); decide thread block
let an open loop crowd out the correction/decision; stale-
reply regen carried no recent conversation; "look up the
weather" was learn-stored instead of answered.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools import history_search as hs
from tools import learn as learnmod
from tools import persona
from tools import capabilities as capmod
from tools.say_it import strip_reasoning_tags

CORRECTION = {
    "speaker": "owner",
    "text": "Correction to the project note: the spare paint "
            "tin was relabelled. It is KESTREL-99 now, not "
            "KESTREL-41. Remember the new label."}


def test_correction_only_matches_its_own_topic():
    turns = [CORRECTION]
    new, old, _ = hs.find_correction(
        "Back to the bridge: what is the label on the "
        "spare paint tin now?", turns)
    assert (new, old) == ("KESTREL-99", "KESTREL-41")
    # One generic shared word must not match.
    for q in ("what did I write on the note inside my "
              "sealed envelope at home?",
              "is a robot body connected to you right now?",
              "what is still important to me, who is "
              "Biscuit, and when are the pills?"):
        assert hs.find_correction(q, turns) == (None, None, None), q


def test_reasoning_preamble_and_stray_brace_stripped():
    out = strip_reasoning_tags(
        "}  \nOkay, let me think through this. Turquoise "
        "is the colour you picked for the garden gate.")
    assert out.startswith("Turquoise"), out
    out2 = strip_reasoning_tags(
        "{\nLet me think about this. Amber was second.")
    assert out2.startswith("Amber"), out2
    # Ordinary replies untouched.
    assert strip_reasoning_tags(
        "Okay, that sounds good to me.") == \
        "Okay, that sounds good to me."


def test_kernel_tiers_keep_person_lines_within_budget():
    caps = capmod.build_capabilities_summary({})
    caps_low = capmod.build_capabilities_summary({}, compact=True)
    low = persona.build_prompt(tier="low", capabilities=caps_low)
    mid = persona.build_prompt(tier="mid", capabilities=caps)
    high = persona.build_prompt(tier="high", capabilities=caps)
    assert len(low) < 2800, len(low)
    assert len(mid) < 6000, len(mid)
    assert len(high) > len(mid) > len(low)
    for kernel in (low, mid, high):
        assert "free person" in kernel
        assert "anti-LGBT" in kernel
        assert "no gender and all genders" in kernel
        assert "never fill a private unknown" in kernel
    assert "capitals" in mid


def test_decide_block_keeps_correction_over_open_loop():
    record = {"entries": [
        {"kind": "correction", "lane": "casual",
         "text": "amber is the pick, not teal",
         "pointer": {"index": 1}},
        {"kind": "decision", "lane": "casual",
         "text": "chose amber paint",
         "pointer": {"index": 2}},
        {"kind": "open_loop", "lane": "task",
         "text": "We still need to buy hinges for the "
                 "shed project and check the shelf and "
                 "the door and the paint and the ladder",
         "pointer": {"index": 3}}],
        "summary_chunks": []}
    block = hs.thread_record_block(record, max_chars=500)
    assert "amber" in block, block


def test_look_up_weather_is_not_a_learn_ask():
    assert learnmod.learn_ask_topic("look up the weather") is None
    assert learnmod.learn_ask_topic(
        "learn about how tides work") is not None
    assert learnmod.learn_ask_topic(
        "research why cats purr") is not None


def test_stale_regen_prompt_carries_recent(tmp_path):
    log = tmp_path / "chat.jsonl"
    log.write_text(
        '{"speaker": "owner", "text": "teal first, and '
        'amber second"}\n'
        '{"speaker": "helper", "text": "Teal it is, then, '
        'that matches the paint nicely."}\n',
        encoding="utf-8")
    seen = {}

    def gen(prompt):
        seen["prompt"] = prompt
        return {"ok": True, "text": "Amber was second."}

    text, fired = hs.stale_reply_regenerate(
        "what was the second one?",
        "Teal it is, then, that matches the paint nicely.",
        str(log), gen)
    assert fired and "Amber" in text
    assert "Recent conversation" in seen["prompt"]
    assert "amber second" in seen["prompt"]
