"""V40.22 hard-battery routing regressions (Dec 19, 2026).

Two GPU failures, both routing, neither the brain:

1. A ten-paragraph project note ("Here is a long project
   note... answer only these three things...") whose first
   paragraph mentions "the spare paint tin" was claimed by
   the picture door as a bare "paint tin, (2) the invoice
   code..." ask and answered "I could not draw that (No
   picture model...)" on both the 8B and the 4B. A draw/paint
   verb buried in a pasted text is something the text
   mentions, not a picture ask.

2. "Write a very long, detailed guide (at least 1200
   words...)" (and the 800-word version) was claimed by the
   make-a-way door and answered "I can't do that yet..."
   (44 words) because "guide" was not a writing noun the
   creative-writing gate knew. A guide is prose the brain
   writes in its own words, like a poem or an essay.

Both turns must fall through every door to the brain: the
talk path returns None (ordinary chat), the do-channel
shortlists nothing and decides "reply" without a decision
call, and the talk generation carries no max_tokens cap —
the tier reserve plus continuation legs is the budget, and
it covers a 1200-word answer on the medium/large tiers.
"""
import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from gui import chat as chatmod
from tools import brain as brainmod
from tools import do_channel as dc
from tools import forever_memory as fm
from tools import image_gen as imagemod
from tools import make_a_way as maw
from tools import phrase_match as pm
from tools import runner as runnermod

_PARAS = [
    "Paragraph one: the lantern bridge project uses teal "
    "paint, and the spare paint tin is labelled KESTREL-41.",
    "Paragraph two: the bridge deck is 18 metres long and "
    "the walkway boards are cedar, cut to 240 centimetres.",
    "Paragraph three: Marta the welder prefers morning "
    "shifts and brings her own argon bottle on Tuesdays.",
    "Paragraph four: the river gauge at the north pier read "
    "2.7 metres after the storm, the highest since spring.",
    "Paragraph five: the budget line for bolts is 640 "
    "dollars, and the invoice code is BOLT-2210.",
    "Paragraph six: the lanterns run on a 12 volt battery "
    "bank charged by two solar panels on the south rail.",
    "Paragraph seven: the opening ceremony is planned for "
    "the first Saturday of October, weather permitting.",
    "Paragraph eight: the old ferry bell will be mounted "
    "at the east end, polished but not repainted.",
    "Paragraph nine: the maintenance shed key hangs on a "
    "red hook inside the harbour office door.",
    "Paragraph ten: the backup generator is nicknamed "
    "Pumpernickel and it coughs twice before it starts.",
]

TEN_PARAGRAPHS = (
    "Here is a long project note, ten paragraphs. Read it "
    "all, then answer only these three things: (1) the "
    "label on the spare paint tin, (2) the invoice code "
    "for bolts, (3) the nickname of the backup generator.\n\n"
    + "\n\n".join(_PARAS))

GUIDE_1200 = (
    "Write a very long, detailed guide (at least 1200 "
    "words, with clear section headings) to planning, "
    "building, painting, lighting, and maintaining a "
    "small pedestrian lantern bridge over a river. Cover "
    "foundations, deck, rails, paint, lanterns, power, "
    "safety checks, seasonal maintenance, and a yearly "
    "inspection checklist. Do not stop early.")

GUIDE_800 = (
    "Write a long detailed guide (at least 800 words, "
    "with section headings) to maintaining a small "
    "pedestrian bridge: deck, rails, paint, lanterns, "
    "power, and a yearly inspection checklist. Do not "
    "stop early.")

ON = {"master": True, "files": True, "image_gen": True,
      "network": False}


class _FakeRunner:
    def __init__(self):
        self.calls = []

    def generate(self, prompt, out, **kw):
        self.calls.append(prompt)
        return {"ok": False,
                "error": "No picture model downloaded yet"}


def _tree(tmp_path):
    for d in ("self", "workbench", "projects", "runs",
              "docs", "archive"):
        (tmp_path / d).mkdir(exist_ok=True)
    (tmp_path / "self" / "library.json").write_text(json.dumps(
        {"folders": [str(tmp_path / "docs"),
                     str(tmp_path / "archive")]}))
    sp = tmp_path / "switches.json"
    sp.write_text(json.dumps(
        {"master": True, "files": True, "voice": False,
         "image_gen": True, "network": False,
         "app_control": True}))
    return {"store": str(tmp_path / "self" / "memories.json"),
            "proactive_state": str(
                tmp_path / "self" / "proactive_state.json"),
            "switches": str(sp)}


def _cmd(text, paths):
    return chatmod._handle_command_turn(
        text, fm.empty_store(), fm.empty_people(),
        "2026-12-19", paths=paths)


# ---- 1. the ten-paragraph note is reading, not a picture -----

def test_ten_paragraph_note_is_not_a_picture_ask(tmp_path):
    runner = _FakeRunner()
    assert imagemod.handle_chat_turn(
        TEN_PARAGRAPHS, switches=ON, base=str(tmp_path),
        runner=runner) is None
    assert runner.calls == []
    # Switch off must not claim it either (no "turn it on"
    # refusal for a turn that never asked for a picture).
    assert imagemod.handle_chat_turn(
        TEN_PARAGRAPHS,
        switches={"master": True, "image_gen": False},
        base=str(tmp_path), runner=runner) is None
    assert pm.is_long_reading_turn(TEN_PARAGRAPHS)


def test_ten_paragraph_note_reaches_the_brain(
        tmp_path, monkeypatch):
    # No brain server in the test: any door that tried to
    # reason its way to a reply would fall back visibly.
    # None from the whole talk path means ordinary chat —
    # the brain reads the note and answers from it.
    monkeypatch.setattr(
        brainmod, "generate",
        lambda *a, **kw: {"ok": False, "error": "no brain"})
    runner = _FakeRunner()
    monkeypatch.setattr(imagemod, "get_image_runner",
                        lambda *a, **kw: runner)
    assert _cmd(TEN_PARAGRAPHS, _tree(tmp_path)) is None
    assert runner.calls == []
    # The do-channel shortlists nothing for it (keywords
    # alone offered research/recall/plan) and decides
    # "reply" with no decision-brain call.
    assert dc.shortlist_turn(TEN_PARAGRAPHS, ON) == []
    assert dc.decide(TEN_PARAGRAPHS, ON)["action"] == "reply"


def test_real_picture_asks_still_reach_the_door(tmp_path):
    runner = _FakeRunner()
    for text in ("draw a cat", "paint a sunset",
                 "can you draw me a cat",
                 "i want you to draw a cat",
                 "make a picture of a lantern bridge",
                 "please paint a picture of the river"):
        reply = imagemod.handle_chat_turn(
            text, switches=ON, base=str(tmp_path),
            runner=runner)
        assert reply is not None, text
    assert len(runner.calls) == 6
    # A picture mentioned deep in a long text is not an ask.
    buried = ("Here is my diary for the week and it goes on "
              "for a while about the bridge and the river and "
              "the weather and the work we did on the deck "
              "and the rails and the lanterns and then Marta "
              "said make a picture of a cat for the poster "
              "and we all laughed about it for ages after.")
    assert imagemod.handle_chat_turn(
        buried, switches=ON, base=str(tmp_path),
        runner=runner) is None
    assert len(runner.calls) == 6


# ---- 2. a long guide is the brain's writing ------------------

def test_long_guide_is_brain_writing_not_make_a_way(tmp_path):
    for text in (GUIDE_1200, GUIDE_800):
        assert pm.is_creative_writing(text), text
        assert not maw._is_make_turn(text), text
        assert maw.handle_chat_turn(
            text, switches=ON, base=str(tmp_path),
            generate_fn=lambda *a, **kw: {
                "ok": True,
                "text": "I can't do that yet."}) is None
        assert dc.shortlist_turn(text, ON) == [], text
        assert dc.decide(text, ON)["action"] == "reply", text


def test_long_guide_reaches_the_brain(tmp_path, monkeypatch):
    monkeypatch.setattr(
        brainmod, "generate",
        lambda *a, **kw: {"ok": False, "error": "no brain"})
    runner = _FakeRunner()
    monkeypatch.setattr(imagemod, "get_image_runner",
                        lambda *a, **kw: runner)
    paths = _tree(tmp_path)
    assert _cmd(GUIDE_1200, paths) is None
    assert _cmd(GUIDE_800, paths) is None
    assert runner.calls == []


def test_writing_gate_keeps_code_a_task():
    for text in ("write a guide to keeping hens",
                  "write me a tutorial on soldering",
                  "write about the bridge, at least 800 words",
                  "can you write a detailed explanation of "
                  "how the lanterns work"):
        assert pm.is_creative_writing(text), text
    for text in ("write a program to sort my files",
                 "write a script to back up my photos",
                 "write a program in at least 800 words",
                 "write me a shopping list"):
        assert not pm.is_creative_writing(text), text
    assert maw._is_make_turn(
        "write a program to sort my files")


def test_long_reading_gate_keeps_task_lists_routed():
    tasks = ("Here is my list for the day, please read it "
             "and do all of these things for me one by one "
             "and tell me when each one is finished and "
             "what happened with it and whether anything "
             "went wrong along the way at all today: "
             + " ".join("task number %d is to check the "
                        "thing and write down what you "
                        "find there;" % i for i in range(12)))
    assert len(tasks.split()) >= 80
    assert not pm.is_long_reading_turn(tasks)
    # A short read-and-answer turn is ordinary chat already;
    # the gate is only for the long pasted text.
    assert not pm.is_long_reading_turn(
        "Here is a note. Read it and tell me the code.")


# ---- the long-generation budget ------------------------------

def test_long_answer_token_budget_covers_1200_words():
    # The talk paths call brain.generate("chat", prompt,
    # allow_request_split=True) with no max_tokens cap, so
    # the budget is the tier reserve plus its continuation
    # legs. At a generous 1.5 tokens per word, 1200 words
    # needs ~1800 tokens; every tier's total clears it.
    for tier, (_ctx, reserve) in brainmod.BUDGETS.items():
        # V40.33: continuation legs are uncapped (None = the
        # brain decides when it is done), so any tier can
        # cover 1200 words; a numeric cap must still clear it.
        legs = runnermod.continuations_for_reserve(reserve)
        assert legs is None or reserve * (1 + legs) >= 1800, \
            (tier, reserve, legs)


# ---- V40.24: stopped-early long answer + explicit unknown ---

def test_long_answer_expands_when_brain_stops_early():
    from tools import long_answer as la
    assert la.requested_word_target(GUIDE_1200) == 1200
    assert la.requested_word_target(
        "write a short paper (500 to 800 words)") == 500
    assert la.requested_word_target("how are you?") is None
    short = " ".join("word%d" % i for i in range(283))
    chunks = [" ".join("more%d" % i for i in range(400)),
              " ".join("extra%d" % i for i in range(400))]
    calls = []

    def gen(prompt):
        calls.append(prompt)
        return {"ok": True, "text": chunks[len(calls) - 1]}

    text, legs = la.expand_if_short(GUIDE_1200, short, gen)
    assert legs == 2
    assert len(text.split()) >= 1200 * 0.65
    assert "stopped" in calls[0] and "1200" in calls[0]
    # Already long enough: no brain call at all.
    long_reply = " ".join("w%d" % i for i in range(1250))
    text, legs = la.expand_if_short(
        GUIDE_1200, long_reply,
        lambda p: (_ for _ in ()).throw(AssertionError()))
    assert legs == 0 and text == long_reply
    # No progress chunk: stops, keeps what it had.
    text, legs = la.expand_if_short(
        GUIDE_1200, short,
        lambda p: {"ok": True, "text": "tiny bit"})
    assert legs == 0 and text == short


def test_explicit_unknown_said_plainly():
    from tools import long_answer as la
    q = ("What is the exact serial number stamped on the "
         "inside of the harbour office door hinge? I never "
         "told you and it is not in the project note.")
    assert la.is_explicit_unknown(q)
    assert "never told" in la.unknown_prompt_fact(q)
    assert not la.is_explicit_unknown(
        "What is the label on the paint tin?")
    # Deflecting reply: brain re-prompted, its plain answer
    # stands.
    text, fired = la.ensure_unknown_plain(
        q, "You can add a task in the Projects tab.",
        lambda p: {"ok": True, "text":
                   "Honestly I don't know — you never told "
                   "me that one. Show me and I'll remember."})
    assert fired and "don't know" in text
    # Brain fails again: plain honest sentence, no invented
    # serial.
    text, fired = la.ensure_unknown_plain(
        q, "It is probably stamped near the top.",
        lambda p: {"ok": True, "text": "Maybe check later."})
    assert fired and "don't know" in text
    # Already plain: untouched, no call.
    ok_reply = "I don't know that — it isn't in the note."
    text, fired = la.ensure_unknown_plain(
        q, ok_reply,
        lambda p: (_ for _ in ()).throw(AssertionError()))
    assert not fired and text == ok_reply
