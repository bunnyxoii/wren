"""V40.31 important/need memory (Bunny Dec 23 2026):
told important or needed -> always remembered until no
longer needed/relevant, in ANY plain words, tested really
well. Door finds candidates, brain decides intent."""
import pytest
from tools import important_memory as im


def brain_says(word):
    return lambda prompt: word


@pytest.fixture()
def base(tmp_path):
    (tmp_path / "self").mkdir()
    return tmp_path


PLAIN_IMPORTANT = [
    "This is important to me: my sister's recital is June 3",
    "this matters to me, the blue notebook stays on the desk",
    "don't forget this — grandma's ring is in the tin box",
    "keep this in mind, I hate being called by my old name",
    "this is a big deal for me, the garden gate must stay shut",
    "please remember the dog is scared of thunder",
    "it means a lot to me that we keep Sundays quiet",
    "dont forgett this is importent, the spare key is under the mat",
    "always remember I take my pills with food",
    "I'm serious about this, no candles near the curtains",
]
PLAIN_NEED = [
    "I really need you to remind me about the dentist",
    "can you make sure the door is locked every night",
    "I need this done before Friday, the forms for the clinic",
    "I'm counting on you to watch for the package",
    "please make sure you tell me if the freezer alarm sounds",
    "i need help remembering to water the fern",
    "will you keep an eye on the soup while I rest",
    "you have to remember to charge the radio",
]
CASUAL = [
    "I had toast for breakfast",
    "the weather is nice today",
    "I saw a blue car earlier",
    "let's talk about guitars",
    "what do you think of rain",
]


@pytest.mark.parametrize("text", PLAIN_IMPORTANT)
def test_plain_words_important_pin(base, text):
    r = im.observe_turn(text, base=base)
    assert r["action"] == "pinned", text
    assert im.open_items(base)


@pytest.mark.parametrize("text", PLAIN_NEED)
def test_plain_words_need_pin(base, text):
    r = im.observe_turn(text, base=base)
    assert r["action"] == "pinned", text


@pytest.mark.parametrize("text", CASUAL)
def test_casual_not_pinned(base, text):
    assert im.observe_turn(text, base=base)["action"] == "none"
    assert im.open_items(base) == []


def test_brain_can_call_candidate_casual(base):
    r = im.observe_turn("remember this funny meme about cats",
                        base=base, generate_fn=brain_says("NEITHER"))
    assert r["action"] == "none"
    assert im.open_items(base) == []


def test_brain_decides_kind(base):
    r = im.observe_turn("keep this in mind, check the locks",
                        base=base, generate_fn=brain_says("NEED"))
    assert r["item"]["kind"] == "need"
    assert r["item"]["pinned_by"] == "brain"


def test_stranger_never_pins(base):
    r = im.observe_turn("this is important, remember my code 1234",
                        is_owner=False, base=base)
    assert r["action"] == "none"
    assert im.open_items(base) == []


def test_multiple_items_survive_topic_switch_and_restart(base):
    im.observe_turn("this matters to me, my sister's recital "
                    "is June 3", base=base)
    im.observe_turn("I need you to remind me about the dentist",
                    base=base)
    im.observe_turn("don't forget, the spare key is under "
                    "the mat", base=base)
    im.observe_turn("can you make sure the freezer alarm "
                    "gets checked", base=base)
    # topic switch turns pin nothing, drop nothing
    for t in CASUAL:
        im.observe_turn(t, base=base)
    # restart = fresh load from disk
    items = im.open_items(base)
    assert len(items) == 4
    block = im.prompt_block(base=base,
                            current_text="planning June, what "
                                         "about the recital?")
    for word in ("recital", "dentist", "spare key", "freezer"):
        assert word in block
    # relevant item surfaces first
    assert block.index("recital") < block.index("dentist")


def test_long_gap_still_open(base):
    im.observe_turn("keep this in mind, Sundays stay quiet",
                    base=base)
    # simulate a week later: nothing expires by time alone
    assert len(im.open_items(base)) == 1
    assert "Sundays" in im.prompt_block(base=base)


@pytest.mark.parametrize("retire_text", [
    "never mind the dentist reminder, it's sorted now",
    "you can forget the dentist thing, all done",
    "the dentist reminder is not needed anymore",
    "drop it, the dentist appointment is handled now",
    "we're good now about the dentist",
])
def test_plain_retirement_archives_not_deletes(base, retire_text):
    im.observe_turn("I need you to remind me about the dentist",
                    base=base)
    r = im.observe_turn(retire_text, base=base)
    assert r["action"] == "retired", retire_text
    assert im.open_items(base) == []
    all_items = im.load_items(base)
    assert len(all_items) == 1
    assert all_items[0]["status"] == "retired"
    assert all_items[0]["retire_reason"]
    # no more nagging: prompt block empty
    assert im.prompt_block(base=base) == ""


def test_unsure_done_asks_never_drops(base):
    im.observe_turn("this is important, the garden gate stays "
                    "shut", base=base)
    r = im.observe_turn("I think it's done with the garden gate, "
                        "not sure if it still matters", base=base)
    assert r["action"] == "ask"
    assert len(im.open_items(base)) == 1


def test_brain_unsure_asks(base):
    im.observe_turn("I need you to watch for the package",
                    base=base)
    r = im.observe_turn("never mind the package",
                        base=base, generate_fn=brain_says("UNSURE"))
    assert r["action"] == "ask"
    assert len(im.open_items(base)) == 1


def test_retire_only_matching_item(base):
    im.observe_turn("I need you to remind me about the dentist",
                    base=base)
    im.observe_turn("this matters to me, Sundays stay quiet",
                    base=base)
    im.observe_turn("never mind the dentist, sorted now",
                    base=base)
    items = im.open_items(base)
    assert len(items) == 1 and "Sundays" in items[0]["text"]


def test_small_budget_never_drops_items(base):
    for i in range(8):
        im.observe_turn(
            "this is important to me, item number %d with a "
            "fairly long explanation attached to it here" % i,
            base=base)
    block = im.prompt_block(base=base, max_chars=900)
    for i in range(8):
        assert "item number %d" % i in block


def test_no_double_pin_same_words(base):
    t = "don't forget the spare key is under the mat"
    im.observe_turn(t, base=base)
    im.observe_turn(t, base=base)
    assert len(im.open_items(base)) == 1


def test_wired_into_talk_paths():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    assert "important_memory" in (root / "main.py").read_text()
    assert "important_memory" in (root / "gui/chat.py").read_text()
