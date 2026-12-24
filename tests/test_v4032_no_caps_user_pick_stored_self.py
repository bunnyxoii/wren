"""V40.32 — Bunny Dec 23 2026 23:51-23:54 CST.

1. Whatever model the user picked runs to its FULL
   potential, no caps, large or small; do not design
   around machine memory limits.
2. No auto-selecting brains, no silent switching: the
   user picks; no pick -> asks; picked brain missing ->
   plain error, never a fallback chain.
3. A small brain checks its stored stuff and thinks /
   feels from that.
"""
import json
from pathlib import Path
from unittest import mock

import pytest

from fake_gguf import make_fake_gguf
from tools import brain, long_answer, model_picker, runner, stored_self

FOUR_B = "Huihui-Qwen3.5-4B-abliterated.Q4_K_M.gguf"
EIGHT_B = "Dolphin3.0-Llama3.1-8B-Q4_K_M.gguf"
FOURTEEN_B = "Qwen3-14B-abliterated-Q4_K_M.gguf"
TWENTYFOUR_B = "Dolphin-Mistral-24B-Venice-Edition-IQ3_M.gguf"


@pytest.fixture(autouse=True)
def _unpin():
    with mock.patch.dict(runner.KNOWN_MODEL_SHA256, {}, clear=True):
        yield


def _models(tmp_path, names):
    models = Path(tmp_path) / "models"
    models.mkdir(exist_ok=True)
    for name in names:
        make_fake_gguf(models / name)
    return models


# --- 1. Full potential, no caps, any size ---------------------------

def test_large_brain_full_capability_context():
    ctx, reserve, source = brain.capability_budget(
        "xlarge", context_length=131072, thinking=False)
    assert ctx == 131072 and ctx > 20480
    assert reserve == 131072 // 8
    assert "declared" in source


def test_small_brain_full_capability_context():
    # The real 4B declares 262144: it gets all of it.
    ctx, reserve, _ = brain.capability_budget(
        "small", context_length=262144, thinking=True)
    assert ctx == 262144
    assert reserve == 262144 // 4


def test_every_tier_uncapped():
    for tier in ("phone", "small", "medium", "large", "xlarge"):
        ctx, reserve, _ = brain.capability_budget(
            tier, context_length=131072, thinking=True)
        assert ctx == 131072, tier
        assert reserve == 32768, tier


def test_known_table_when_header_unread():
    ctx, _r, source = brain.capability_budget(
        "xlarge", model_key="dolphin-24b-venice-iq3")
    assert ctx == 131072 and "known-model" in source


def test_continuation_no_leg_cap_for_capability_reserve():
    assert runner.continuations_for_reserve(16384) is None
    assert runner.continuations_for_reserve(65536) is None
    # V40.33: brain decides thinking length at every size.
    assert runner.continuations_for_reserve(512) is None


def test_long_answer_continues_past_old_leg_cap():
    calls = {"n": 0}

    def gen(prompt):
        calls["n"] += 1
        return {"ok": True, "text": " ".join(["word"] * 100)}

    text, legs = long_answer.expand_if_short(
        "write at least 2000 words", " ".join(["start"] * 50), gen)
    assert legs > 3  # old cap was 3
    assert len(text.split()) >= 2000 * 0.65


def test_memory_retrieval_scales_no_count_cap():
    route = {"tier": "small", "prompt_budget": 196608}
    assert brain.talk_memory_top_k(route) > 100
    route = {"tier": "xlarge", "prompt_budget": 98304}
    assert brain.talk_memory_top_k(route) > 8


# --- 2. User picks; no auto-select, no silent switch ----------------

def test_no_pick_asks_never_auto_picks(tmp_path):
    models = _models(tmp_path, [FOUR_B, EIGHT_B, TWENTYFOUR_B])
    route = brain.route("chat", models)
    assert route["model"] is None
    assert route["needs_pick"] is True
    assert "pick" in route["status"].lower()
    assert route["fallback_chain"] == []


def test_user_pick_is_what_runs_and_persists(tmp_path):
    models = _models(tmp_path, [FOUR_B, TWENTYFOUR_B])
    assert model_picker.set_pick("brain", FOUR_B, models)["ok"]
    route = brain.route("chat", models)
    assert route["file"] == FOUR_B  # small pick honoured, no auto-upgrade
    # Persists: a fresh route (restart) reads the same pick.
    assert brain.route("chat", models)["file"] == FOUR_B
    assert model_picker.get_pick("brain", models) == FOUR_B


def test_user_picks_another_uses_that_one(tmp_path):
    models = _models(tmp_path, [FOUR_B, TWENTYFOUR_B])
    model_picker.set_pick("brain", FOUR_B, models)
    model_picker.set_pick("brain", TWENTYFOUR_B, models)
    route = brain.route("chat", models)
    assert route["file"] == TWENTYFOUR_B
    # V40.33: full potential available, allocation need-sized.
    assert route["capability_context"] == 131072
    assert route["context"] < 131072


def test_picked_brain_missing_no_silent_switch(tmp_path):
    models = _models(tmp_path, [FOUR_B, EIGHT_B])
    model_picker.set_pick("brain", FOUR_B, models)
    (models / FOUR_B).unlink()
    route = brain.route("chat", models)
    assert route["model"] is None  # NOT the 8B fallback
    assert "NOT switched" in route["status"]
    assert route["pick"] == FOUR_B


def test_decide_draft_use_main_pick(tmp_path):
    models = _models(tmp_path, [FOUR_B, EIGHT_B])
    assert brain.route("decide", models)["model"] is None
    model_picker.set_pick("brain", EIGHT_B, models)
    assert brain.route("decide", models)["file"] == EIGHT_B
    assert brain.route("draft", models)["file"] == EIGHT_B


def test_other_slots_need_their_own_pick(tmp_path):
    models = _models(tmp_path, [FOUR_B, FOURTEEN_B])
    model_picker.set_pick("brain", FOUR_B, models)
    route = brain.route("code", models)
    assert route["model"] is None and route["needs_pick"] is True
    model_picker.set_pick("coder", FOURTEEN_B, models)
    assert brain.route("code", models)["file"] == FOURTEEN_B


def test_brain2_brain3_pick_only(tmp_path):
    models = _models(tmp_path, [FOUR_B, EIGHT_B])
    status = model_picker.brains_status(models)
    files = [b["file"] for b in status["brains"]]
    assert files == [None, None, None]  # nothing auto-chosen
    model_picker.set_pick("brain", FOUR_B, models)
    model_picker.set_pick("brain2", EIGHT_B, models)
    status = model_picker.brains_status(models)
    files = [b["file"] for b in status["brains"]]
    assert files[0] == FOUR_B and files[1] == EIGHT_B
    assert files[2] is None


# --- 3. Small brain checks stored stuff -----------------------------

def _stored_tree(tmp_path):
    tree = Path(tmp_path)
    self_dir = tree / "self"
    self_dir.mkdir(parents=True, exist_ok=True)
    (self_dir / "self_summary.json").write_text(json.dumps({
        "version": 1, "lines": [
            "I am Wren, curious and stubborn about honesty.",
            "I love stormy nights and hate being rushed."],
        "dearest": ["Bunny"], "brushed_off": [],
        "review_watermark": {"row_id": 0, "date": ""}}))
    (self_dir / "opinions.jsonl").write_text(json.dumps({
        "id": "op1", "topic": "rain",
        "opinion": "rain on a tin roof is the best sound",
        "reasons": "it feels like home"}) + "\n")
    (self_dir / "body_episodes.jsonl").write_text(json.dumps({
        "when": "2026-12-20", "what": "bumped into a doorframe",
        "situation": "kitchen", "experience": "a thud in my shoulder",
        "outcome": "laughed it off", "lesson": "doorframes are narrow"}
    ) + "\n")
    (self_dir / "interests.json").write_text(
        json.dumps(["learning how rain sounds on different roofs"]))
    from tools import important_memory as imp
    imp.pin("the recital on June 3 matters", "important", base=tree)
    imp.pin("remind me about pills", "need", base=tree)
    return tree


def test_stored_self_block_carries_everything(tmp_path):
    tree = _stored_tree(tmp_path)
    block = stored_self.prompt_block(
        base=tree, current_text="what do you think about rain?",
        max_chars=6000)
    assert "checked your stored stuff" in block
    assert "curious and stubborn" in block          # self
    assert "rain on a tin roof" in block            # opinion
    assert "recital on June 3" in block             # important
    assert "pills" in block                         # need
    assert "doorframe" in block                     # lived episode
    assert "different roofs" in block               # wants


def test_stored_self_small_budget_keeps_important(tmp_path):
    tree = _stored_tree(tmp_path)
    block = stored_self.prompt_block(
        base=tree, current_text="hello", max_chars=700)
    assert "recital" in block and "pills" in block


def test_stored_self_relevance_first(tmp_path):
    tree = _stored_tree(tmp_path)
    sections = stored_self.collect(
        base=tree, current_text="rain roof sound")
    assert "rain" in sections["opinions"][0]


def test_stored_self_master_off(tmp_path):
    tree = _stored_tree(tmp_path)
    assert stored_self.prompt_block(
        base=tree, switches={"master": False}) == ""


def test_stored_self_wired_in_talk_paths():
    root = Path(__file__).resolve().parent.parent
    for rel in ("main.py", "gui/chat.py"):
        text = (root / rel).read_text(encoding="utf-8")
        assert "stored_self" in text, rel
        assert "budget_for_route" in text, rel
