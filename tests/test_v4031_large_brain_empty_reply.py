"""V40.31 — larger brains first, 4B starter fallback, and
thinking brains never reply empty (Bunny, Dec 23 2026).

Local test that morning found: the 4B starter was
reasoner-only (a 4B-only weak machine had no main brain),
and a thinking brain at a low token cap spent every token
reasoning and replied empty. Bunny: main focus is larger
brains, the small starter is fallback only, and the GPU
test proves a very large brain runs right.

These tests prove the routing/reserve/continuation logic
with fake GGUFs and scripted server chunks. Live proof is
the local 4B run and the queued GPU large-brain test.
"""
import unittest
from pathlib import Path
from unittest import mock

import pytest

from fake_gguf import make_fake_gguf
from tools import brain, runner

HANDLE = {"port": 1,
          "server": {"path": "fake-server", "mode": "server"},
          "cmd": []}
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
    models.mkdir()
    for name in names:
        make_fake_gguf(models / name)
    return models


# --- 4B starter routing (weak-machine fallback) ---------------------

def test_4b_only_routes_as_main_brain(tmp_path):
    # V40.32 user-pick law: no pick -> asks; user picks 4B.
    from tools import model_picker
    models = _models(tmp_path, [FOUR_B])
    assert brain.route("chat", models)["model"] is None
    model_picker.set_pick("brain", FOUR_B, models)
    route = brain.route("chat", models)
    assert route["model"] == "qwen35-4b-abliterated"
    assert route["tier"] == "small"
    assert route["thinking"] is True
    # V40.33: full capability available, need-sized start.
    assert route["capability_context"] == 131072
    assert route["context"] == 4096
    assert route["output_reserve"] == 1024
    assert route["prompt_budget"] == route["context"] - route["output_reserve"]


def test_4b_only_decide_and_draft_route(tmp_path):
    from tools import model_picker
    models = _models(tmp_path, [FOUR_B])
    model_picker.set_pick("brain", FOUR_B, models)
    assert brain.route("decide", models)["model"] == \
        "qwen35-4b-abliterated"
    assert brain.route("draft", models)["model"] == \
        "qwen35-4b-abliterated"


def test_4b_never_outranks_larger_brain(tmp_path):
    # V40.32: no auto ranking either way — user's pick runs.
    from tools import model_picker
    models = _models(tmp_path, [FOUR_B, EIGHT_B])
    model_picker.set_pick("brain", FOUR_B, models)
    route = brain.route("chat", models)
    assert route["model"] == "qwen35-4b-abliterated"


def test_largest_brain_wins(tmp_path):
    from tools import model_picker
    models = _models(tmp_path, [FOUR_B, EIGHT_B, FOURTEEN_B,
                                TWENTYFOUR_B])
    model_picker.set_pick("brain", TWENTYFOUR_B, models)
    route = brain.route("chat", models)
    assert route["model"] == "dolphin-24b-venice-iq3"
    assert route["tier"] == "xlarge"
    # V40.33: 24B capability available (known-model table),
    # allocation need-sized until need grows it.
    assert route["capability_context"] == 131072
    assert route["context"] == 20480


def test_14b_thinking_brain_large_tier_reserve(tmp_path):
    from tools import model_picker
    models = _models(tmp_path, [FOURTEEN_B, EIGHT_B])
    model_picker.set_pick("brain", FOURTEEN_B, models)
    route = brain.route("chat", models)
    assert route["model"] == "qwen3-14b-abliterated"
    assert route["tier"] == "large"
    assert route["thinking"] is True
    # V40.33: capability available, need-sized start.
    assert route["capability_context"] == 131072
    assert route["context"] == 16384
    assert route["output_reserve"] == 2048


def test_xlarge_tier_for_20b_plus():
    assert brain.tier_for_parameters(24e9) == "xlarge"
    assert brain.tier_for_parameters(32e9) == "xlarge"
    assert brain.tier_for_parameters(14e9) == "large"
    assert brain.BUDGETS["xlarge"] == (20480, 1536)
    # A header declaring less context still ceilings the tier.
    tier, dropped, _ = brain.apply_header_ceiling("xlarge", 8192)
    assert dropped and tier == "medium"


def test_effective_reserve_floors_thinking_cap():
    route = {"output_reserve": 2048, "thinking": True}
    # The Dec 23 shape: a 120-token brief-reply cap.
    assert brain.effective_reserve(route, 120) == 512
    assert brain.effective_reserve(route, None) == 2048
    assert brain.effective_reserve(route, 900) == 900
    plain = {"output_reserve": 768, "thinking": False}
    assert brain.effective_reserve(plain, 120) == 120


def test_is_thinking_model_names():
    assert brain.is_thinking_model("qwen35-4b-abliterated")
    assert brain.is_thinking_model(None, "Huihui-Qwen3-32B.gguf")
    assert brain.is_thinking_model(None, "DeepSeek-R1-14B.gguf")
    assert not brain.is_thinking_model(
        "dolphin-8b", "Dolphin3.0-Llama3.1-8B-Q4_K_M.gguf")


# --- empty-reply continuation (runner) ------------------------------

def _chunk(text, stop_type="eos", truncated=False):
    return {"ok": True, "text": text, "truncated": truncated,
            "stop_type": stop_type, "model_output_tokens": 10,
            "elapsed_seconds": 0.5}


class FakePost:
    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.prompts = []
        self.reserves = []

    def __call__(self, port, prompt, output_reserve, temperature,
                 timeout_s, grammar=None):
        self.prompts.append(prompt)
        self.reserves.append(output_reserve)
        if not self.chunks:
            return _chunk("And the rest.")
        return self.chunks.pop(0)


class ThinkOnlyContinuationTestCase(unittest.TestCase):
    def _run(self, chunks, reserve=120, context=4096):
        fake = FakePost(chunks)
        with mock.patch("tools.runner._post_completion", fake):
            out = runner.generate_on_server(
                HANDLE, "What do you think of the rain?",
                context=context, output_reserve=reserve)
        return out, fake

    def test_think_only_eos_continues_into_answer(self):
        out, fake = self._run([
            _chunk("<think>Rain means the garden drinks.</think>"),
            _chunk("I like the rain — the garden drinks."),
        ])
        self.assertTrue(out["ok"])
        self.assertEqual(out["answer_legs"], 1)
        self.assertFalse(out["think_only"])
        self.assertIn("I like the rain",
                      runner.visible_text(out["text"]))
        # The answer leg prefilled the closed think block and
        # got real reply room, not the starved 120 cap.
        self.assertIn("</think>", fake.prompts[1])
        self.assertGreaterEqual(fake.reserves[1], 512)

    def test_unclosed_think_at_cap_answers_after_legs(self):
        out, fake = self._run([
            _chunk("<think>still thinking", stop_type="limit",
                   truncated=True),
            _chunk("more thinking, no answer yet",
                   stop_type="limit", truncated=True),
        ], reserve=512)
        # Continuation legs may keep thinking; once they run
        # out the answer leg still speaks (fake then answers).
        self.assertTrue(out["ok"])
        self.assertTrue(runner.visible_text(out["text"]))

    def test_still_think_only_is_honest_not_faked(self):
        # V40.32: no answer-leg cap — it keeps trying until
        # the brain repeats itself (no progress), then honest.
        out, fake = self._run([
            _chunk("<think>one</think>"),
            _chunk("<think>one</think>"),
            _chunk("<think>one</think>"),
        ])
        self.assertTrue(out["think_only"])
        self.assertEqual(runner.visible_text(out["text"]), "")
        self.assertNotIn("ran out of room", out["text"])

    def test_visible_reply_unchanged_no_answer_leg(self):
        out, fake = self._run([_chunk("Rain is fine by me.")])
        self.assertEqual(out["answer_legs"], 0)
        self.assertEqual(len(fake.prompts), 1)

    def test_helpers(self):
        self.assertTrue(runner.is_think_only("<think>x"))
        self.assertTrue(runner.is_think_only("<think>x</think> "))
        self.assertFalse(runner.is_think_only("<think>x</think> hi"))
        self.assertEqual(runner.visible_text("<think>x</think> hi"),
                         "hi")
        self.assertTrue(runner.close_think_block(
            "<think>x").endswith("</think>\n"))
        self.assertEqual(runner.answer_reserve(120, 4096), 512)
        self.assertEqual(runner.answer_reserve(2048, 16384), 2048)
        self.assertEqual(runner.answer_reserve(3072, 4096), 2048)


class ThinkOnlyStreamTestCase(unittest.TestCase):
    def test_stream_think_only_speaks_after_answer_leg(self):
        legs = [
            ["<think>", "rain ", "thoughts", "</think>"],
            ["I like ", "the rain."],
        ]
        spoken = []

        def fake_stream(port, prompt, reserve, temperature,
                        on_delta, timeout_s=None, grammar=None):
            for delta in legs.pop(0):
                on_delta(delta)
            return {"ok": True, "text": "", "truncated": False,
                    "stop_type": "eos", "model_output_tokens": 5,
                    "elapsed_seconds": 0.1}

        with mock.patch("tools.runner._post_completion_stream",
                        fake_stream):
            out = runner.generate_on_server_stream(
                HANDLE, "Rain?", context=4096, output_reserve=120,
                on_sentence=lambda s, j: spoken.append(s))
        self.assertTrue(out["ok"], out)
        self.assertIn("I like the rain.", out["text"])
        self.assertEqual(out["answer_legs"], 1)
        self.assertTrue(any("rain" in s for s in spoken))
        self.assertFalse(any("thoughts" in s for s in spoken))
