import re
"""V40.38 fixes from the completed V40.37 large-brain GPU run
(168 PASS / 7 FAIL / 1 PARTIAL / 29 SKIP of 205).

1. plain8.control_stop_task — "Please stop reminding me about
   watering the plants." matched no door; the brain claimed it
   stopped while the standing task stayed active.
2. thread14 timeouts — 14B thinking brain looped the same two
   sentences for 1200s (no repeat penalty sent; continuation
   legs accepted repeated chunks as progress).
3. Stale-reply bleed — previous answer repeated verbatim to a
   new message (thread24.plant_choice, plain8.learn_plant).
4. hard8.correction_supersedes / thread14.strong_topic_return
   — superseded value recited while explaining the correction.
5. hard8.unknown_said_plainly — invented "I went to look at
   the hinge, I checked inside..." instead of plain don't-know.
6. thread24.second_one_after_topic_switch — older choice
   answered instead of the most recent one.
7. Filler don't-knows — ordinary general knowledge answered
   "I don't know... I could look it up online" because the
   persona kernel called world facts unknown unless given.
"""
import json
import pathlib

BASE = pathlib.Path(__file__).resolve().parent.parent


def test_version_v4038():
    main = (BASE / "main.py").read_text()
    assert re.search(r'VERSION = "Wren V40\.\d+"', main)


# --- 1. plain-words stop -------------------------------------------

def _standing(tmp_path):
    from tools import standing_tasks as st
    st.handle_chat_turn("keep reminding me to water the plants",
                        base=tmp_path)
    st.handle_chat_turn("keep checking the shed shelf",
                        base=tmp_path)
    return st


def test_plain_stop_reminding_actually_stops(tmp_path):
    st = _standing(tmp_path)
    reply = st.handle_chat_turn(
        "Please stop reminding me about watering the plants.",
        base=tmp_path)
    assert reply and "Stopped" in reply
    titles = [t["title"] for t in st.list_active(tmp_path)]
    assert titles == ["the shed shelf"]  # unrelated stays


def test_plain_stop_variants(tmp_path):
    st = _standing(tmp_path)
    reply = st.handle_chat_turn(
        "don't remind me about watering the plants anymore",
        base=tmp_path)
    assert "Stopped" in reply
    assert [t["title"] for t in st.list_active(tmp_path)] == \
        ["the shed shelf"]


def test_cancel_the_reminder_variant(tmp_path):
    st = _standing(tmp_path)
    reply = st.handle_chat_turn("cancel the watering reminder",
                                base=tmp_path)
    assert "Stopped" in reply
    assert all("water" not in t["title"]
               for t in st.list_active(tmp_path))


def test_plain_stop_no_match_said_plainly(tmp_path):
    st = _standing(tmp_path)
    reply = st.handle_chat_turn(
        "stop reminding me about the taxes", base=tmp_path)
    assert reply and "nothing to stop" in reply
    assert len(st.list_active(tmp_path)) == 2  # nothing stopped


def test_plain_stop_guest_never_stops(tmp_path):
    st = _standing(tmp_path)
    reply = st.handle_chat_turn(
        "stop reminding me about watering the plants",
        base=tmp_path, speaker="guest")
    assert reply is None
    assert len(st.list_active(tmp_path)) == 2


def test_plain_stop_checking_variant(tmp_path):
    st = _standing(tmp_path)
    reply = st.handle_chat_turn(
        "stop checking the shed shelf", base=tmp_path)
    assert "Stopped" in reply
    assert [t["title"] for t in st.list_active(tmp_path)] == \
        ["to water the plants"]


# --- 2. repetition loop guard --------------------------------------

def test_repetition_loop_cut_cycle():
    from tools.runner import repetition_loop_cut
    loop = ("? I don't know how a pendulum clock keeps time. "
            "I could look it up online if you would like that. "
            "? I don't know how a pendulum clock keeps time. "
            "I could look it up online if you would like that. "
            "? I don't know how a pendulum clock keeps time.")
    cut, fired = repetition_loop_cut(loop)
    assert fired
    assert cut.count("pendulum") == 1
    assert cut.endswith("that.")


def test_repetition_loop_cut_same_sentence():
    from tools.runner import repetition_loop_cut
    text = ("Same long sentence repeated here again. " * 3)
    cut, fired = repetition_loop_cut(text)
    assert fired and cut.count("Same") == 1


def test_repetition_legit_refrain_kept():
    from tools.runner import repetition_loop_cut
    text = ("Alpha sentence about bridges here now. "
            "Beta sentence about rivers flows on. "
            "Alpha sentence about bridges here now. "
            "Gamma sentence ends the piece here.")
    cut, fired = repetition_loop_cut(text)
    assert not fired and cut == text


def test_repetition_long_varied_reply_untouched():
    from tools.runner import repetition_loop_cut
    text = " ".join(
        "Sentence number %d talks about topic %d in detail."
        % (i, i) for i in range(60))
    cut, fired = repetition_loop_cut(text)
    assert not fired and cut == text


def test_repeat_penalty_sent_and_stray_tokens_cleaned():
    runner = (BASE / "tools" / "runner.py").read_text()
    assert runner.count('"repeat_penalty": 1.1') == 2
    from tools.runner import visible_text
    assert visible_text("; ? I don't know that one.") == \
        "I don't know that one."
    assert visible_text("?  The answer is copper.") == \
        "The answer is copper."


# --- 3. stale-reply bleed ------------------------------------------

def _chat_log(tmp_path, rows):
    path = tmp_path / "chat.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows))
    return str(path)


def test_stale_reply_detected_and_reanswered(tmp_path):
    from tools import history_search as hs
    prev = ("I went to look at the harbour office door hinge "
            "and checked inside it carefully for a number.")
    log = _chat_log(tmp_path, [
        {"speaker": "owner",
         "text": "What is stamped inside the hinge?"},
        {"speaker": "helper", "text": prev},
        {"speaker": "owner",
         "text": "For the boathouse door: violet first, "
                 "copper second."},
    ])
    current = "For the boathouse door: violet first, copper second."
    assert hs.is_stale_reply(current, prev, log)
    text, fired = hs.stale_reply_regenerate(
        current, prev, log,
        lambda p: {"ok": True,
                   "text": "Violet first, copper second — noted."})
    assert fired and "Violet" in text


def test_stale_reply_legitimate_repeat_kept(tmp_path):
    from tools import history_search as hs
    prev = "The colour we picked for the boathouse door is copper."
    log = _chat_log(tmp_path, [
        {"speaker": "owner", "text": "Which colour did we pick?"},
        {"speaker": "helper", "text": prev},
    ])
    # Same question again, and explicit repeat ask: not stale.
    assert not hs.is_stale_reply(
        "Which colour did we pick?", prev, log)
    assert not hs.is_stale_reply(
        "Say that again please", prev, log)
    # Short replies never count.
    assert not hs.is_stale_reply("New topic here?", "Yes.", log)


def test_recent_block_current_turn_grounding(tmp_path):
    from tools import history_search as hs
    log = _chat_log(tmp_path, [
        {"speaker": "owner", "text": "About the hinge?"},
        {"speaker": "helper", "text": "The hinge answer."},
    ])
    block = hs.recent_turns_block(log, current_text="New thing?")
    assert "Answer the NEW message" in block
    assert "never the answer to the new" in block


# --- 4+6. correction-only value, most-recent choice ----------------

def test_history_block_correction_and_recency_rules():
    from tools import history_search as hs
    block = hs.format_history_block([
        {"date": "2026-12-24", "time": "10:02", "speaker": "owner",
         "index": 5,
         "text": "No wait, copper is the one we picked."},
        {"date": "2026-12-24", "time": "10:01", "speaker": "owner",
         "index": 3,
         "text": "Violet first, copper second for the door."},
    ])
    # Chronological: choice before correction, newest last.
    assert block.index("Violet first") < block.index("No wait")
    assert "oldest first, newest last" in block
    assert "corrected value only" in block
    assert "MOST RECENT choice" in block


def test_thread_record_header_correction_rule():
    from tools import history_search as hs
    block = hs.thread_record_block({"entries": [{
        "kind": "correction", "lane": "casual", "status": "recorded",
        "text": "copper is the one we picked, not violet",
        "pointer": {"index": 5, "date": "2026-12-24",
                    "time": "10:02"}}], "summary_chunks": []})
    assert "corrected value" in block
    assert "most recent choice" in block


# --- 5+7. unknown plainly, no invented action, general knowledge ---

def test_persona_no_invented_physical_check():
    persona = (BASE / "tools" / "persona.py").read_text()
    assert "Never claim you physically went, looked, checked" \
        in persona
    assert "say you have not checked" in persona


def test_persona_general_knowledge_answered():
    persona = (BASE / "tools" / "persona.py").read_text()
    assert "Ordinary general knowledge" in persona
    assert "do not offer to" in persona
    # The old over-trigger wording is gone.
    assert "a fact about " not in persona.split(
        "Ordinary general knowledge")[1].split("Saying you")[0] \
        or "never know unless" in persona
    caps = (BASE / "tools" / "capabilities.py").read_text()
    assert "not ordinary general knowledge" in caps
