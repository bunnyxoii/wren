"""V40.40 local test 3 fixes (Dec 24, 2026, Dolphin 8B live).

1. Mixed-turn plain stop: "You can stop reminding me to water
   the fern now, that's done. I still need the gallery held
   onto" matched no door and a task-plan door hijacked it.
2. Retirement: "the gallery opening is over now, you don't
   need to hold onto that anymore" pinned as a fresh need.
3. History block refused general knowledge not in turns.
4. Backup chatter rode inside talk replies (stdout).
"""
from pathlib import Path

from tools import important_memory as im
from tools import standing_tasks as st
from tools.history_search import format_history_block

BASE = Path(__file__).resolve().parent.parent


def test_mixed_turn_stop_reminding(tmp_path):
    ok, task = st.create(
        tmp_path, kind="remind", title="water the fern",
        instruction="remind me to water the fern every morning")
    assert ok, task
    reply = st.handle_chat_turn(
        "You can stop reminding me to water the fern now, "
        "that's done. I still need the gallery opening held "
        "onto though.", base=tmp_path)
    assert reply is not None
    assert st.list_active(tmp_path) == [] or all(
        t.get("title") != "water the fern"
        for t in st.list_active(tmp_path))


def test_retire_dont_need_to_hold_onto():
    assert im.candidate(
        "After all these topic switches lol, the gallery "
        "opening is over now, you don't need to hold onto "
        "that anymore. What are you still holding onto for "
        "me?") == "retire"


def test_remember_plea_still_not_retire():
    assert im.candidate(
        "please don't let me forget it") == "important"


def test_history_block_general_knowledge_carveout():
    block = format_history_block([{
        "speaker": "owner", "date": "2026-12-24", "time": "",
        "text": "my shed is locked", "index": 1}])
    assert "general knowledge" in block
    assert "answer what you know" in block


def test_backup_chatter_on_stderr():
    main = (BASE / "main.py").read_text(encoding="utf-8")
    assert 'file=sys.stderr)' in main
    assert "Backed up the owner's work" in main


def test_persona_capitals_are_known_general_facts():
    from tools.persona import KERNEL_LINES
    text = " ".join(KERNEL_LINES)
    assert "capitals and geography" in text
    assert "specific name, code" not in text


def test_explicit_release_judged_neither_retires(tmp_path):
    im.pin("gallery opening March 21", "important",
           base=tmp_path)
    out = im.observe_turn(
        "the gallery opening is over now, you don't need "
        "to hold onto that anymore",
        base=tmp_path,
        generate_fn=lambda prompt: "NEITHER")
    assert out["action"] == "retired"  # V40.42: explicit release + match executes
