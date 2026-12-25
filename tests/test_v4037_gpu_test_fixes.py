import re
"""V40.37 fixes from the V40.36 large-brain GPU run.

- Absent-topic recall: "we already talked about this, what was
  the name of my boat?" handed over unrelated turns (matched on
  generic "this") instead of NO record. Now whole-word topic
  check + only topic-sharing turns ride.
- Thinking-brain stray first token ("?", "-", lone CJK char on
  its own line) stripped from the visible reply.
- Generation stops at turn markers so a reply cannot bleed
  into an invented next turn.
- Persona knows the robot-body capability (conditional truth).
"""
import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))


def _log(tmp_path, rows):
    p = tmp_path / "chat.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in rows) + "\n",
                 encoding="utf-8")
    return p


def test_absent_topic_generic_this_no_record(tmp_path):
    from tools import history_search as hs
    log = _log(tmp_path, [
        {"date": "2026-12-24", "time": "18:12", "speaker": "helper",
         "text": "Thanks for the catch-up! I don't recall any "
                 "specific information about someone named Jordan "
                 "from our previous conversations. This might be "
                 "a new topic."},
        {"date": "2026-12-24", "time": "18:13", "speaker": "owner",
         "text": "we already talked about this, what was the "
                 "name of my boat?"},
    ])
    block = hs.history_block_for_turn(
        "we already talked about this, what was the name of my boat?",
        chat_log_path=log)
    assert "NO record" in block
    assert "Jordan" not in block


def test_present_topic_still_found(tmp_path):
    from tools import history_search as hs
    log = _log(tmp_path, [
        {"date": "2026-12-20", "time": "10:00", "speaker": "owner",
         "text": "my boat is called Sea Lark, remember that"},
        {"date": "2026-12-24", "time": "18:13", "speaker": "owner",
         "text": "we already talked about this, what was the "
                 "name of my boat?"},
    ])
    block = hs.history_block_for_turn(
        "we already talked about this, what was the name of my boat?",
        chat_log_path=log)
    assert "Sea Lark" in block
    assert "NO record" not in block


def test_stray_first_token_stripped():
    from tools import say_it
    from tools import runner
    for raw in ("?\n\nFor the garden gate, turquoise.",
                "-\n\n\nWe actually picked turquoise.",
                "麽\n\n\napple"):
        cleaned = say_it.strip_reasoning_tags(raw)
        assert cleaned.split()[0] not in ("?", "-", "麽"), raw
        assert runner.visible_text(raw) == cleaned
    # A real one-word reply is untouched.
    assert say_it.strip_reasoning_tags("Apple.") == "Apple."
    assert say_it.strip_reasoning_tags(
        "<think>hmm</think>\n\nTurquoise.") == "Turquoise."


def test_stop_markers_present():
    src = (BASE / "tools" / "runner.py").read_text(encoding="utf-8")
    assert '"\\n- They said:"' in src
    assert '"<|endoftext|>"' in src


def test_persona_body_capability():
    src = (BASE / "tools" / "persona.py").read_text(encoding="utf-8")
    assert "live in a robot body" in src
    assert "never claim you could never have or feel a body" in src


def test_version():
    main = (BASE / "main.py").read_text(encoding="utf-8")
    assert re.search(r'VERSION = "Wren V40\.\d+"', main)
