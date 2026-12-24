"""V40.33 — Bunny Dec 24 2026 02:22 CST clarification:
"the brain doesn't have to use its full potential and always
be full it can use what it needs and not use what it doesn't
need to whenever however it chooses and decides"

Full potential AVAILABLE, no caps; actual use need-based
and brain-decided. Short chat must not allocate the full
declared context; long/needed context grows beyond old caps
up to capability; thinking stops when the brain decides and
continues when it needs more; retrieval as relevant/needed.
"""
import json
from pathlib import Path
from unittest import mock

import pytest

from fake_gguf import make_fake_gguf
from tools import brain, model_picker, runner, stored_self

FOUR_B = "Huihui-Qwen3.5-4B-abliterated.Q4_K_M.gguf"
TWENTYFOUR_B = "Dolphin-Mistral-24B-Venice-Edition-IQ3_M.gguf"


@pytest.fixture(autouse=True)
def _unpin():
    with mock.patch.dict(runner.KNOWN_MODEL_SHA256, {}, clear=True):
        yield


def _route(cap=262144, tier="small", thinking=True):
    ctx, reserve = brain.initial_budget(tier, cap, thinking)
    cap_ctx, cap_reserve, _ = brain.capability_budget(
        tier, context_length=cap, thinking=thinking)
    return {"tier": tier, "thinking": thinking, "context": ctx,
            "output_reserve": reserve,
            "capability_context": cap_ctx,
            "capability_reserve": cap_reserve,
            "prompt_budget": ctx - reserve}


def test_ceiling_available_no_caps():
    ctx, reserve, source = brain.capability_budget(
        "small", context_length=262144, thinking=True)
    assert ctx == 262144 and reserve == 65536
    assert "declared" in source


def test_short_chat_does_not_allocate_full_declared():
    r = _route()
    assert r["context"] < 262144
    sized = brain.need_sized_route(r, prompt="hi, how are you?")
    assert sized["context"] == r["context"]  # small need, small use
    assert sized["context"] <= 8192
    assert sized["capability_context"] == 262144  # still available
    assert "need-sized" in sized["allocation_source"]


def test_long_need_grows_beyond_old_caps_up_to_capability():
    r = _route()
    big = "word " * 60000  # ~75k tokens of actual need
    sized = brain.need_sized_route(r, prompt=big)
    assert sized["context"] > 20480  # beyond every old tier cap
    assert sized["context"] <= 262144
    huge = "word " * 400000
    sized2 = brain.need_sized_route(r, prompt=huge)
    assert sized2["context"] == 262144  # grows to full potential


def test_explicit_output_need_grows_reserve_not_forced():
    r = _route()
    assert brain.effective_reserve(r, None) == r["output_reserve"]
    assert brain.effective_reserve(r, 20000) == 20000
    assert brain.effective_reserve(r, 10 ** 9) == 65536  # ceiling


def test_thinking_continuation_brain_decides_no_leg_cap():
    for reserve in (128, 512, 768, 1024, 4096, 65536, None):
        assert runner.continuations_for_reserve(reserve) is None


def test_picked_route_need_sized_ceiling_kept(tmp_path):
    models = Path(tmp_path) / "models"
    models.mkdir()
    make_fake_gguf(models / TWENTYFOUR_B)
    assert model_picker.set_pick("brain", TWENTYFOUR_B, models)["ok"]
    route = brain.route("chat", models)
    assert route["file"] == TWENTYFOUR_B
    assert route["capability_context"] == 131072
    assert route["context"] < 131072  # not force-full
    sized = brain.need_sized_route(route, prompt="hello")
    assert sized["context"] == route["context"]


def test_need_based_retrieval_relevant_first_compact(tmp_path):
    tree = Path(tmp_path)
    (tree / "self").mkdir()
    (tree / "self" / "opinions.jsonl").write_text("\n".join(
        json.dumps({"id": "op%d" % i, "topic": "topic%d" % i,
                    "opinion": "filler opinion %d " % i + "x" * 120,
                    "reasons": "none"}) for i in range(60)) + "\n" +
        json.dumps({"id": "rain", "topic": "rain",
                    "opinion": "rain on a tin roof is the best sound",
                    "reasons": "it feels like home"}) + "\n")
    from tools import important_memory as imp
    imp.pin("the recital on June 3 matters", "important", base=tree)
    route = _route()
    budget = stored_self.budget_for_route(route)
    assert budget < 8000  # compact, not ceiling-sized
    block = stored_self.prompt_block(
        base=tree, current_text="what about rain on a roof?",
        max_chars=budget)
    assert "rain on a tin roof" in block       # relevant pulled
    assert "recital on June 3" in block        # important kept
    assert len(block) <= budget + 600          # bulk not dragged in
    assert block.count("filler opinion") < 20


def test_old_force_full_route_shrinks_then_grows_on_need():
    old = {"tier": "small", "thinking": True, "context": 262144,
           "output_reserve": 65536, "capability_context": 262144,
           "capability_reserve": 65536}
    small = brain.need_sized_route(old, prompt="hi")
    assert small["context"] <= 8192
    big = brain.need_sized_route(old, prompt="word " * 60000)
    assert big["context"] > 20480


def test_brain_decides_memory_keeping_not_forced_all(tmp_path):
    # Bunny Dec 24 02:29: Wren decides how much it needs to
    # think of and keep in memory; not forced to have it all,
    # can have as much as it needs.
    tree = Path(tmp_path)
    (tree / "self").mkdir()
    (tree / "self" / "opinions.jsonl").write_text(json.dumps({
        "id": "op1", "topic": "rain",
        "opinion": "rain on a tin roof is the best sound",
        "reasons": "it feels like home"}) + "\n")
    block = stored_self.prompt_block(
        base=tree, current_text="rain?", max_chars=3000)
    assert "You decide how much of this to keep in mind" in block
    assert "not forced to hold it all" in block
    assert "can have as much as you need" in block
    # And allocation follows need, not the ceiling.
    r = _route()
    assert brain.need_sized_route(r, prompt="hi")["context"] < 262144
    assert brain.need_sized_route(
        r, prompt="word " * 400000)["context"] == 262144


# --- Plain-language recall cues (Bunny Dec 24 02:30-02:31) ---

def test_recall_cues_many_plain_phrasings():
    from tools import history_search as hs
    cues = [
        "we talked about this", "we already talked about this",
        "we talked about this already", "how do you not remember",
        "you know, the thing from before", "remember when we did that?",
        "I told you about the shed", "we alredy talkd about this",
        "how do u not rember", "does that ring a bell?",
        "come on, you know this one", "think back a bit",
        "that thing we went over", "did you forget already?",
        "what did we decide about that", "look through your memory",
    ]
    for c in cues:
        assert hs.is_recall_cue(c), c
        assert hs.should_search_history(c), c


def test_recall_casual_negatives_no_memory_dump():
    from tools import history_search as hs
    for c in ["hi, how are you?", "let's talk about cats",
              "tell me a joke", "what's the weather like?",
              "I will remember to buy milk", "talk to you later"]:
        assert not hs.is_recall_cue(c), c


def test_recall_cue_finds_older_turn_after_topic_switch(tmp_path):
    from tools import history_search as hs
    log = Path(tmp_path) / "chat.jsonl"
    rows = [
        {"date": "2026-12-20", "time": "10:00", "speaker": "owner",
         "text": "the shed roof leaks over the workbench"},
        {"date": "2026-12-20", "time": "10:01", "speaker": "wren",
         "text": "we decided to patch the shed roof with tar paper"},
    ] + [{"date": "2026-12-21", "time": "11:0%d" % i,
          "speaker": "owner", "text": "cooking chat %d" % i}
         for i in range(6)]
    log.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    # Restart = fresh read of the log; cue with topic, and cue
    # with no topic words at all.
    block = hs.history_block_for_turn(
        "we already talked about this — the shed thing",
        chat_log_path=log)
    assert "tar paper" in block
    assert "look through your" in block and "other memory" in block
    assert "ask for a hint" in block
    block2 = hs.history_block_for_turn(
        "how do you not remember?", chat_log_path=log)
    assert "ask for a hint" in block2  # honest not-found path
    assert "as an AI" in block2  # told never to say it
