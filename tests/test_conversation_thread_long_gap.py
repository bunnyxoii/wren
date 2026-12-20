"""Whole-conversation thread, held across time (Dec 19, 2026).

Bunny: "the way we have a back and forth conversation and you
can remember all of what we are talking about for the whole
conversation and don't start giving some default answer....
We need to make sure Wren can do that" — "We don't want it to
just answer from the model or models without actually knowing
what we are talking about even if it's an hour or a day after
the conversation started... Really make sure of that!"

The gap these tests pin: the recent-turns block carries only
the last few turns, and the full-history look-back only fired
on past-tense questions or named people/projects. A follow-up
after a topic switch ("what about the second one?"), a
correction ("no wait, I meant the other one"), or returning
to a subject the next day reached the brain with no thread —
so the model guessed or defaulted. Door finds the exact
turns; the brain explains in its own words. Nothing here
asserts a canned reply.
"""
import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from tools import history_search as hs  # noqa: E402


def _log(tmp_path, rows):
    path = tmp_path / "chat.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows),
                    encoding="utf-8")
    return path


def _thread_rows():
    """A choice, a correction, then a long topic switch."""
    rows = [
        {"date": "2026-12-19", "time": "21:04",
         "speaker": "owner",
         "text": "For the shed door we are choosing: teal "
                 "first, amber second. I lean teal."},
        {"date": "2026-12-19", "time": "21:05",
         "speaker": "helper",
         "text": "Teal first, amber second — noted."},
        {"date": "2026-12-19", "time": "21:06",
         "speaker": "owner",
         "text": "No wait, I meant the other one: amber is "
                 "the one we picked for the shed door."},
    ]
    # Topic switch: enough filler to push the choice well
    # outside the recent-turns window.
    for i in range(14):
        rows.append({
            "date": "2026-12-19", "time": "21:%02d" % (10 + i),
            "speaker": "owner" if i % 2 == 0 else "helper",
            "text": "Filler turn %d about cedar boards and "
                    "solar panels." % i})
    return rows


def test_referential_followups_trigger_the_look_back():
    for text in ("what about the second one?",
                 "and the other one?",
                 "back to the shed door",
                 "no wait, I meant the other one",
                 "what did we pick again?",
                 "actually make it blue instead"):
        assert hs.should_search_history(text), text
    # Ordinary chat with no thread reference does not fire.
    for text in ("hello", "one day I will fly",
                 "actually the sky is nice today"):
        assert not hs.should_search_history(text), text


def test_second_one_after_topic_switch_finds_the_thread(tmp_path):
    log = _log(tmp_path, _thread_rows())
    block = hs.history_block_for_turn(
        "what about the second one we picked for the shed door?",
        chat_log_path=log)
    assert "amber second" in block
    assert "exact words" in block
    # The brain is told to answer from the conversation, and
    # that a correction stands over what it corrected.
    assert "not from general knowledge" in block
    assert "correction is what stands" in block


def test_next_day_return_answers_from_the_conversation(tmp_path):
    rows = _thread_rows()
    rows.append({"date": "2026-12-20", "time": "09:12",
                 "speaker": "owner",
                 "text": "Morning. The shed door colour we "
                         "picked — remind me which one?"})
    log = _log(tmp_path, rows)
    block = hs.history_block_for_turn(
        "Morning. The shed door colour we picked — "
        "remind me which one?",
        chat_log_path=log)
    # The correction (amber, picked) is in the exact turns
    # handed to the brain, with its date and time.
    assert "amber is the one we picked" in block
    assert "2026-12-19 21:06" in block


def test_strong_topic_return_without_past_wording(tmp_path):
    # No past word, no name, no referential phrase — just
    # returning to the subject. Two shared content words
    # (shed, door) pull the older exact turns in.
    log = _log(tmp_path, _thread_rows())
    block = hs.history_block_for_turn(
        "Is amber right for the shed door?",
        chat_log_path=log)
    assert "amber" in block
    assert "exact words" in block


def test_weak_one_word_overlap_pulls_nothing(tmp_path):
    # Ordinary chat sharing one short word with old turns
    # must not drag stale context into the prompt.
    log = _log(tmp_path, _thread_rows())
    assert hs.history_block_for_turn(
        "I saw a door today", chat_log_path=log) == ""
    assert hs.history_block_for_turn(
        "hello there", chat_log_path=log) == ""


def test_recent_block_shows_the_time_gap(tmp_path):
    rows = [
        {"date": "2026-12-19", "time": "22:40",
         "speaker": "owner",
         "text": "We picked amber for the shed door."},
        {"date": "2026-12-20", "time": "09:12",
         "speaker": "helper",
         "text": "Amber it is."},
    ]
    log = _log(tmp_path, rows)
    block = hs.recent_turns_block(log, current_text="morning")
    assert "[2026-12-19 22:40]" in block
    assert "[2026-12-20 09:12]" in block
    assert "default answer" in block


def test_chat_rows_carry_time_of_day(tmp_path):
    from gui import chat as chatmod
    log = tmp_path / "runs" / "chat.jsonl"
    assert chatmod.log_chat_row("owner", "hello thread",
                                chat_log_path=str(log))
    row = json.loads(log.read_text(encoding="utf-8").strip())
    assert row["date"] and row["time"]
    assert len(row["time"]) == 5 and row["time"][2] == ":"
