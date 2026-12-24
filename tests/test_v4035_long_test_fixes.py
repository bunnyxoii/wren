"""V40.35 long-test fixes (Dec 24, 2026, Dolphin 8B live).

1. Casual music opinion talk must not be hijacked by the
   music-listening door ("what kind of music do you like").
2. Strong important/need signs judged NEITHER must ask,
   never silently drop ("remind me about my pills, I need
   that" in a mixed casual+need turn).
3. Recall cue naming a topic absent from earlier turns
   returns explicit not-found, no candidates to invent from
   (invented boat name).
"""
import json
from tools import music_listen, important_memory as im
from tools import history_search as hs


def test_music_opinion_not_listen():
    assert music_listen.parse_listen_request(
        "Let's talk music instead. I love industrial stuff. "
        "What kind of music do you find yourself drawn to, "
        "in your own opinion?") is None
    assert music_listen.parse_listen_request(
        "what kind of music do you like?") is None


def test_music_playing_still_listen():
    assert music_listen.parse_listen_request(
        "what kind of music is this?") == ("describe", None)
    assert music_listen.parse_listen_request(
        "what's this song like?") == ("describe", None)


def test_strong_need_neither_asks(tmp_path):
    r = im.observe_turn(
        "Cooking question: how long do I boil an egg? And can "
        "you make sure you remind me about my pills in the "
        "morning, I need that.",
        is_owner=True, base=str(tmp_path),
        generate_fn=lambda p: "NEITHER")
    assert r["action"] == "ask_pin"
    assert im.open_items(base=str(tmp_path)) == []


def test_casual_neither_still_none(tmp_path):
    r = im.observe_turn(
        "remember this funny meme about cats",
        is_owner=True, base=str(tmp_path),
        generate_fn=lambda p: "NEITHER")
    assert r["action"] == "none"


def test_recall_absent_topic_not_found(tmp_path):
    log = tmp_path / "chat.jsonl"
    rows = [
        {"date": "2026-12-24", "time": "13:05", "speaker": "owner",
         "text": "my sister's recital on June 3 matters to me"},
        {"date": "2026-12-24", "time": "13:25", "speaker": "helper",
         "text": "June 3 recital, I will remember"},
    ]
    log.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    out = hs.history_block_for_turn(
        "What was the name of my boat again? We talked about "
        "it before, right?", chat_log_path=str(log))
    assert "NO record" in out
    assert "Never invent" in out


def test_recall_present_topic_still_found(tmp_path):
    log = tmp_path / "chat.jsonl"
    rows = [
        {"date": "2026-12-24", "time": "13:05", "speaker": "owner",
         "text": "my sister's recital on June 3 matters to me"},
    ]
    log.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    out = hs.history_block_for_turn(
        "We already talked about this, the recital in June",
        chat_log_path=str(log))
    assert "recital" in out
    assert "NO record" not in out


def test_find_yourself_not_a_chore():
    from tools import chores
    assert chores.parse_chore(
        "What kind of music do you find yourself drawn to, "
        "in your own opinion?") == (None, None)
    assert chores.parse_chore(
        "can you find the report")[0] == "find"
