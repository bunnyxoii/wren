"""V40.48 GPU V40.47 fixes: unasked reminder append, reasoning
preamble leak, Gerald recall crowding, awareness OFF start,
kernel tier lines (never-know, embodiment, renamed identity)."""
import json
from pathlib import Path

from tools import awareness as aw
from tools import history_search as hs
from tools import persona
from tools.say_it import strip_reasoning_tags as strip

ROOT = Path(__file__).resolve().parent.parent


def test_reasoning_preamble_variants_stripped():
    out = strip(
        "being Wren\n\nOkay, let's see. The user wants me to "
        "answer two questions: the capital of Iceland and "
        "the note. \n\nFirst, the capital of Iceland. I know "
        "it's Reykjavik. But wait, I should make sure. Let "
        "me think... Yes, Reykjavik is the capital. I don't "
        "know what the note says.")
    assert out.startswith("Yes, Reykjavik"), out
    assert "user wants" not in out and "being Wren" not in out
    assert strip("Alright, let's see. The user is asking "
                 "about the gate. Turquoise.").startswith(
                     "Turquoise")
    # Ordinary replies untouched.
    assert strip("Okay, that sounds good to me.") == \
        "Okay, that sounds good to me."
    assert strip("First, the gate is turquoise. Second, "
                 "the shed is blue.").startswith("First,")


def test_unasked_reminder_and_soak_append_stripped():
    assert strip("The capital is Reykjavik.\nReminders:\n"
                 "  Due tomorrow — call mum") == \
        "The capital is Reykjavik."
    assert strip("Stall 214, green stripes.\n[soak: buffer "
                 "was full — digested 20 items]") == \
        "Stall 214, green stripes."
    # A reply that IS the list (asked for) is kept.
    assert strip("Reminders:\n  Due tomorrow — call mum") \
        .startswith("Reminders:")
    # CLI talk path no longer appends reminders unasked.
    main = (ROOT / "main.py").read_text()
    assert 'print("Reminders:")' not in main


def test_awareness_off_start_refused_on_resumes(tmp_path):
    calls = []
    loop = aw.AwarenessLoop(
        switches={"awareness": False, "master": True},
        base=str(tmp_path),
        brain_decide=lambda p, f: calls.append(p) or "hi",
        context_fn=lambda: {"mode": "cli"})
    assert loop.start() is False
    assert loop._thread is None and calls == []
    loop2 = aw.AwarenessLoop(
        switches={"awareness": True, "master": True},
        base=str(tmp_path), interval_s=60,
        brain_decide=lambda p, f: "thinking",
        context_fn=lambda: {"mode": "cli"})
    assert loop2.start() is True
    loop2.stop()


def test_kernel_mid_keeps_load_bearing_lines():
    from tools import capabilities as capmod
    caps = capmod.build_capabilities_summary({})
    caps_low = capmod.build_capabilities_summary(
        {}, compact=True)
    mid = persona.build_prompt(tier="mid", capabilities=caps)
    low = persona.build_prompt(tier="low",
                               capabilities=caps_low)
    assert len(mid) < 6000, len(mid)
    assert len(low) < 2800, len(low)
    assert "Some things you never know unless you were " \
        "given them or looked them up" in mid
    assert "Saying you don't know is good" in mid
    assert "You live on a computer — this computer is " \
        "your home and your body." in mid
    assert "You see through the screen and the camera" in mid
    for tier in ("low", "mid", "high"):
        k = persona.build_prompt(tier=tier, app_name="Nova",
                                 nickname="Ash")
        assert "You are Nova." in k, tier
        assert "You are Wren." not in k, tier


def test_gerald_recall_not_crowded_out(tmp_path):
    log = tmp_path / "chat.jsonl"
    rows = []
    for i in range(30):
        rows.append({"speaker": "owner", "text":
                     "the workshop door is called the copper "
                     "door, paint it copper for the boathouse "
                     "workshop shelf %d" % i})
    rows.append({"speaker": "owner", "text":
                 "Remember this about my workshop: the blue "
                 "vice on the bench is called Gerald and it "
                 "sticks unless you tap it twice."})
    for filler in ("the weather is fine today",
                   "I had toast for breakfast",
                   "the garden gate is turquoise"):
        rows.append({"speaker": "owner", "text": filler})
    log.write_text("\n".join(json.dumps(r) for r in rows),
                   encoding="utf-8")
    block = hs.history_block_for_turn(
        "We already talked about this — how do you not "
        "remember? The thing from before, in my workshop. "
        "What was it called and what do you have to do?",
        chat_log_path=str(log))
    assert "Gerald" in block and "tap it twice" in block
