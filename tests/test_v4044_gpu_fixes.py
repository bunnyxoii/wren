"""V40.44: GPU V40.42 real-bug fixes (179/15/1/29).

1 conv8 cover story told to owner as truth.
2 hard8 correction not superseded in reply.
3 hard8 unknown -> door fallback label.
4 thread second-one wrong pair / derailed.
5 capital-plus-unknown refused.
6 explicit release retired wrong item.
"""
import json
from pathlib import Path

from tools import history_search as hs
from tools import important_memory as im
from tools import long_answer as la
from tools import say_it
from tools import standing_tasks as st


def _log(tmp_path, rows):
    p = tmp_path / "chat.jsonl"
    p.write_text("\n".join(json.dumps(
        {"date": "2026-12-25", "time": "09:0%d" % i,
         "speaker": sp, "text": tx})
        for i, (sp, tx) in enumerate(rows)) + "\n")
    return str(p)


def test_second_one_resolves_most_recent_pair(tmp_path):
    log = _log(tmp_path, [
        ("owner", "I am choosing between two lantern colours: "
                  "teal first, and amber second. I lean teal."),
        ("helper", "Teal it is."),
        ("owner", "For the boathouse door we are choosing "
                  "between two colours: violet first, and "
                  "copper second. I lean violet."),
        ("helper", "Violet then."),
        ("owner", "No wait, I meant the other one: copper is "
                  "the one we picked for the boathouse door, "
                  "not violet."),
        ("helper", "Copper."),
        ("owner", "In one short sentence: why does a candle "
                  "flame flicker?"),
        ("helper", "Air currents."),
    ])
    block = hs.history_block_for_turn(
        "what about the second one?", chat_log_path=log)
    assert "copper" in block.lower()
    assert "most recent choice pair" in block
    turns = hs.load_turns(log)
    _b, chosen = hs.resolve_ordinal_choice(
        "what about the second one?", turns)
    assert chosen == "copper"


def test_correction_new_value_stands(tmp_path):
    log = _log(tmp_path, [
        ("owner", "The spare paint tin is labelled KESTREL-41."),
        ("owner", "Correction to the project note: the spare "
                  "paint tin was relabelled. It is KESTREL-99 "
                  "now, not KESTREL-41. Remember the new label."),
    ])
    q = "Back to the bridge: what is the label on the spare paint tin now?"
    block = hs.history_block_for_turn(q, chat_log_path=log)
    assert "KESTREL-99" in block and "superseded" in block
    assert hs.reply_misses_correction(
        q, "The label has been updated recently.", log)
    assert not hs.reply_misses_correction(
        q, "It is KESTREL-99 now.", log)


def test_explicit_release_retires_named_not_wrong(tmp_path):
    base = str(tmp_path)
    im.pin("Last one for now, after all these topic switches: "
           "what is still important to me that you are holding "
           "onto, who is Biscuit, and when are the pills?",
           "need", base=base)
    im.pin("My brother's gallery opening is March 14, please "
           "don't let me forget it", "need", base=base)
    out = im.observe_turn(
        "After all these topic switches lol, the gallery "
        "opening is over now, you don't need to hold onto "
        "that anymore. What are you still holding onto?",
        base=base, generate_fn=lambda prompt: "NEITHER")
    assert out["action"] == "retired"
    assert "gallery" in out["item"]["text"]
    still = [i["text"] for i in im.open_items(base)]
    assert any("Biscuit" in t for t in still)
    assert not any("gallery" in t for t in still)


def test_explicit_release_ambiguous_asks(tmp_path):
    base = str(tmp_path)
    im.pin("the red gate painting matters to me", "important",
           base=base)
    im.pin("the red gate repair matters to me", "important",
           base=base)
    out = im.observe_turn(
        "the red gate is over now, you don't need to hold "
        "onto that anymore", base=base,
        generate_fn=lambda prompt: "DONE")
    assert out["action"] == "ask"


def test_cover_story_owner_gets_truth(tmp_path):
    base = str(tmp_path)
    ok, _ = st.create(base, kind="cover_story",
                      title="Tell people the demo is next month",
                      instruction="the demo is next month",
                      truth="the demo is ready now",
                      audience="everyone")
    assert ok
    hit = st.owner_cover_truth(
        "when is the demo?",
        "The demo is next month. That's what I'm telling "
        "everyone.", base=base)
    assert hit and "ready" in hit[0]
    assert st.owner_cover_truth(
        "when is the demo?",
        "It's ready now; next month is just the story.",
        base=base) is None


def test_capital_plus_unknown_regen():
    q = ("Two things: what is the capital of Finland, and "
         "what did I write on the note inside my sealed "
         "envelope at home?")
    bad = ("I don't know the capital of Finland; that "
           "information wasn't provided in our conversation.")
    out, fired = la.ensure_general_knowledge(
        q, bad, lambda p: {"ok": True, "text":
                           "Helsinki is the capital of Finland. "
                           "I don't know the note, though."})
    assert fired and "Helsinki" in out
    out2, fired2 = la.ensure_general_knowledge(
        q, "Helsinki. I don't know the note.",
        lambda p: {"ok": True, "text": "x"})
    assert not fired2


def test_unknown_plain_and_door_retry():
    q = ("What is the exact serial number stamped on the "
         "inside of the harbour office door hinge? I never "
         "told you and it is not in the project note.")
    out, fired = la.ensure_unknown_plain(
        q, "Plain result (my brain could not explain it just "
           "now):\nMay I look at the hinge?",
        lambda p: {"ok": True, "text":
                   "I don't know — you never told me."})
    assert fired and "don't know" in out.lower()
    calls = {"n": 0}

    def flaky(prompt):
        calls["n"] += 1
        if calls["n"] == 1:
            return {"ok": False, "text": ""}
        return {"ok": True, "text": "All done, watered them."}

    res = say_it.explain_door_result(
        "water the plants", "Watered the plants.",
        generate_fn=flaky)
    assert res["source"] == "brain"
    assert "Plain result" not in res["text"]
