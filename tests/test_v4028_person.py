"""Wren V40.28 Tier3 PERSON fixes.

Door finds it, brain explains it — for everything: a major
door result is explained by the brain in its own words by
default, and the canned wording is only the labelled
fallback when the brain is unavailable or drops a fact.
Room speaking is stop-think-decide: an ambiguous turn goes
to the brain, which decides speak-or-silent itself. The
guess-instead-of-ask prompt line is gone (ask plainly).
Change-watch and standing prompts name the owner
generically, never a hardcoded name. Guide steering is
consumed by the talk paths and Master OFF stops the guide
even when no switches dict is passed. Voice replies carry
the same live CAN list as typed chat. Money wording says
plainly that no payment executor is built yet.
"""

import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from tools import always_listening as almod  # noqa: E402
from tools import capabilities as capmod  # noqa: E402
from tools import change_watch as cwmod  # noqa: E402
from tools import persona as personamod  # noqa: E402
from tools import say_it as saymod  # noqa: E402
from tools import self_guide as guidemod  # noqa: E402
from tools import standing_tasks as stmod  # noqa: E402
from tools import voice as voicemod  # noqa: E402
from gui import chat as chatmod  # noqa: E402


# --- Door results: brain explains by default ---------------------

def test_door_result_brain_explains_in_own_words():
    out = saymod.explain_door_result(
        "what is 12 * 8?", "12 * 8 = 96",
        generate_fn=lambda prompt: {
            "ok": True, "text": "That comes to 96."})
    assert out["source"] == "brain"
    assert out["text"] == "That comes to 96."


def test_door_result_prompt_carries_facts_not_wording_to_repeat():
    seen = {}

    def _gen(prompt):
        seen["prompt"] = prompt
        return "Done — 3 reminders set."

    out = saymod.explain_door_result(
        "remind me", "Set 3 reminders.", generate_fn=_gen)
    assert out["source"] == "brain"
    assert "Set 3 reminders." in seen["prompt"]
    assert "in your own words" in seen["prompt"]


def test_door_result_no_brain_is_labelled_fallback():
    out = saymod.explain_door_result(
        "what is 12 * 8?", "12 * 8 = 96", generate_fn=None)
    assert out["source"] == "canned_fallback"
    assert out["text"].startswith(saymod.DOOR_FALLBACK_LABEL)
    assert "96" in out["text"]


def test_door_result_brain_dropping_a_fact_falls_back_labelled():
    out = saymod.explain_door_result(
        "how much?", "The total is $42.50.",
        generate_fn=lambda prompt: "All sorted for you.")
    assert out["source"] == "canned_fallback"
    assert "$42.50" in out["text"]
    assert out["text"].startswith(saymod.DOOR_FALLBACK_LABEL)


def test_door_result_brain_dropping_the_question_falls_back():
    out = saymod.explain_door_result(
        "pay her", "Send $20 to Violet?",
        generate_fn=lambda prompt: "Shall I send the $20?")
    # The amount survives and it still asks: the brain's words.
    assert out["source"] == "brain"
    out = saymod.explain_door_result(
        "pay her", "Send $20 to Violet?",
        generate_fn=lambda prompt: "Sending the $20 now.")
    assert out["source"] == "canned_fallback"


def test_door_result_long_exact_keeps_verbatim_under_lead_in():
    exact = "\n".join("row %d" % i for i in range(30))
    out = saymod.explain_door_result(
        "list them", exact,
        generate_fn=lambda prompt: "Here is the whole list:")
    assert out["source"] == "brain_lead_in"
    assert out["text"].startswith("Here is the whole list:")
    assert exact in out["text"]


def test_door_result_silence_stays_silence():
    out = saymod.explain_door_result(
        "just listen", "", generate_fn=lambda prompt: "Okay!")
    assert out == {"text": "", "source": "empty",
                   "brain_attempted": False}


def test_door_result_with_brain_no_model_is_labelled_canned():
    class _Brain:
        @staticmethod
        def route(task):
            return {"model": None}

        @staticmethod
        def generate(task, prompt, **kw):
            raise AssertionError("no model, no generation")

    out = saymod.explain_door_result_with_brain(
        "what is 12 * 8?", "12 * 8 = 96", _Brain)
    assert out["source"] == "canned_fallback"
    assert out["brain_attempted"] is False
    assert out["text"] == "12 * 8 = 96"


def _chat_paths(tmp_path):
    d = tmp_path / "wren"
    d.mkdir()
    return {
        "store": str(d / "memories.json"),
        "corrections": str(d / "corrections.json"),
        "people": str(d / "people.json"),
        "profile": str(d / "profile.json"),
        "switches": str(d / "switches.json"),
        "soak_state": str(d / "soak-state.json"),
        "chat_log": str(d / "chat.jsonl"),
        "last_cited": str(d / "last_cited.json"),
        "curiosities": str(d / "curiosities.json"),
        "processed": str(d / "processed.json"),
    }


def test_gui_door_turn_brain_explains(monkeypatch, tmp_path):
    monkeypatch.setattr(chatmod.brain, "route",
                        lambda task, **kw: {"model": "fake-1b"})
    monkeypatch.setattr(
        chatmod.brain, "generate",
        lambda task, prompt, **kw: {
            "ok": True, "text": "That comes to 96, easy."})
    result = chatmod.chat_turn("what is 12 * 8?",
                               _chat_paths(tmp_path),
                               explain_doors=True)
    assert result["ok"] is True
    assert result["reply"] == "That comes to 96, easy."
    assert result["reply_source"] == "brain"
    assert result["rule_only"] is False


def test_gui_door_turn_no_brain_labelled_fallback(monkeypatch,
                                                  tmp_path):
    monkeypatch.setattr(chatmod.brain, "route",
                        lambda task, **kw: {"model": None})
    result = chatmod.chat_turn("what is 12 * 8?",
                               _chat_paths(tmp_path),
                               explain_doors=True)
    assert result["ok"] is True
    assert "96" in result["reply"]
    assert result["reply_source"] == "canned_fallback"
    assert result["rule_only"] is True


# --- Room speaking: stop, think, decide --------------------------

_AMBIGUOUS = {"speaking": False, "silent": True,
              "importance": "medium", "is_owner": True,
              "addressee": "uncertain"}


def test_room_ambiguous_brain_decides_to_speak():
    seen = {}

    def _gen(prompt):
        seen["prompt"] = prompt
        return "SPEAK"

    out = almod.decide_speaking(
        {}, "I wonder what time it is", _AMBIGUOUS,
        generate_fn=_gen)
    assert out["speak"] is True
    assert out["source"] == "brain"
    assert out["ambiguous"] is True
    assert "Stop, think, and decide" in seen["prompt"]
    assert "never answers a TV" in seen["prompt"]


def test_room_ambiguous_brain_decides_silence():
    out = almod.decide_speaking(
        {}, "I wonder what time it is", _AMBIGUOUS,
        generate_fn=lambda prompt: "SILENT")
    assert out["speak"] is False
    assert out["source"] == "brain"
    # Brain silence itself is a decision too.
    out = almod.decide_speaking(
        {}, "I wonder what time it is", _AMBIGUOUS,
        generate_fn=lambda prompt: "")
    assert out["speak"] is False
    assert out["source"] == "brain"


def test_room_ambiguous_no_brain_rule_fallback_labelled():
    out = almod.decide_speaking(
        {}, "I wonder what time it is", _AMBIGUOUS)
    assert out["speak"] is False  # quiet room rule
    assert out["source"] == "rule_fallback"
    out = almod.decide_speaking(
        {}, "I wonder", _AMBIGUOUS,
        generate_fn=lambda prompt: "banana")
    assert out["source"] == "rule_fallback"


def test_room_clear_cases_never_wait_on_brain():
    def _boom(prompt):
        raise AssertionError("clear case must not ask the brain")

    out = almod.decide_speaking(
        {}, "hello", dict(_AMBIGUOUS, addressee="not for Wren"),
        generate_fn=_boom)
    assert out["speak"] is False
    assert out["source"] == "rule"
    out = almod.decide_speaking(
        {}, "Wren, hi", dict(_AMBIGUOUS, addressee="for Wren"),
        generate_fn=_boom)
    assert out["speak"] is True
    assert out["source"] == "rule"


# --- Ask, do not guess the meaning -------------------------------

def test_no_guess_instead_of_ask_prompt_line():
    summary = capmod.build_capabilities_summary({"master": True})
    answer = capmod.capabilities_answer({"master": True})
    for text in (summary, answer, capmod.WHEN_TO_USE):
        assert "best guess" not in text
        assert "instead of asking" not in text
    assert "ask them plainly what they mean instead of guessing" \
        in summary
    assert "I ask you plainly what you mean instead of guessing" \
        in answer


# --- Owner generic in change-watch / standing prompts ------------

def test_change_watch_prompt_names_owner_generically():
    prompt = cwmod.reassess_prompt(
        [{"kind": "goal_changed", "what": "the shelf moved"}],
        goal="tidy", switches={"master": True,
                                "initiative": True})
    assert "Bunny" not in prompt
    assert "the owner" in prompt
    assert "the owner's side" in prompt


def test_standing_prompts_name_owner_generically():
    block = stmod.standing_block(base="/nonexistent-tree")
    assert "Bunny" not in block
    prompt = stmod._keep_prompt(
        {"instruction": "the fence", "rounds": 1})
    assert "Bunny" not in prompt
    assert "the owner asked you to keep thinking" in prompt
    assert "Bunny" not in stmod._PROPOSAL_PROMPT
    assert "the owner" in stmod._PROPOSAL_PROMPT
    assert "Bunny" not in stmod._END_LINE


# --- Guide steering consumed + Master OFF ------------------------

def test_steering_block_consumes_all_steering():
    block = guidemod.steering_block({
        "tone": "short", "swearing": False,
        "dearest": ["Violet"],
        "recent_actions": ["sent a note for owner — ok"],
        "inject": True, "inject_text": "I keep it brief.",
        "situation": "not repeated here"})
    assert "I do not swear" in block
    assert "Violet" in block
    assert "sent a note" in block
    assert "I keep it brief." in block
    assert "not repeated here" not in block
    assert guidemod.steering_block({}) == ""
    assert "swearing is part of my voice" in \
        guidemod.steering_block({"swearing": True})


def test_guide_master_off_string_false_and_dict():
    summary = {"lines": ["I swear freely"], "dearest": ["Violet"]}
    for switches in ({"master": False}, {"master": "false"},
                     {"master": "off"}):
        out = guidemod.steer("who are you", summary=summary,
                             switches=switches, voice=[])
        assert out["swearing"] is None
        assert out["dearest"] == []
        assert out["inject"] is False
        assert guidemod.steering_block(out) == ""


def test_guide_master_off_read_from_file(monkeypatch):
    # No switches dict passed: the guide reads the file
    # itself, and Master OFF there stops it (the old import
    # named a module that does not exist, so this never
    # fired).
    from gui import switches_info
    monkeypatch.setattr(switches_info, "read_switches",
                        lambda path=None: {"master": False})
    assert guidemod._guide_off(None) is True
    assert guidemod.injection_block("who are you") == ""
    monkeypatch.setattr(switches_info, "read_switches",
                        lambda path=None: {"master": True})
    assert guidemod._guide_off(None) is False


# --- Voice parity CAN list ---------------------------------------

def test_voice_live_capabilities_matches_chat_summary():
    caps = voicemod._live_capabilities()
    assert caps
    assert ("What you can also do right now" in caps
            or "No switch is on" in caps
            or "Master switch is OFF" in caps)
    # The same builder typed chat uses, switches read live.
    assert "Anything not listed above" in caps


# --- Money: honest not-built executor ----------------------------

def test_money_wording_says_no_executor_built():
    summary = capmod.build_capabilities_summary({"master": True})
    answer = capmod.capabilities_answer({"master": True})
    for text in (summary, answer, personamod.CAPABILITIES):
        assert "no payment executor is built yet" in text
        assert "never claim it moved" in text
    assert "only verifies and records" in summary
