"""V40.50 own-reminders / bring-up battery (Bunny Dec 26
2026), shipped in the release: relevant important things
surface at the right moment, Wren may make its own
reminder, random appended lists still stripped, OFF
cannot."""
from tools import awareness as aw
from tools import important_memory as im
from tools import persona, tracker
from tools.say_it import strip_reasoning_tags as strip

ON = {"master": True, "awareness": True, "reminders": True,
      "keep_thinking": True}


def test_kernel_permits_bringup_and_own_reminder():
    text = "\n".join(persona.KERNEL_LINES)
    assert "bring up a relevant" in text
    assert "make a reminder" in text
    assert "never append reminder/agenda lists unasked" in text


def test_relevant_sentence_kept_list_stripped():
    kept = strip("The gate is turquoise. Oh — your pills "
                 "are due tonight, don't forget those.")
    assert "pills are due tonight" in kept
    assert strip("Reykjavik.\nReminders:\n  Due tomorrow "
                 "— call mum") == "Reykjavik."


def test_important_item_flagged_when_it_fits(tmp_path):
    im.pin("my sister's recital is June 3 and I don't want "
           "to miss it", "important", base=str(tmp_path))
    block = im.prompt_block(
        base=str(tmp_path),
        current_text="I'm planning June — anything I "
                     "shouldn't miss?")
    assert "recital" in block
    assert "fits what your person is talking about" in block
    quiet = im.prompt_block(base=str(tmp_path),
                            current_text="tell me about guitars")
    assert "recital" in quiet  # always held, never dropped
    assert "fits what your person" not in quiet


def test_self_reminder_stored_and_off_cannot(tmp_path):
    r = aw.make_self_reminder(
        "collect the pharmacy bag", "tomorrow morning",
        switches=ON, base=str(tmp_path),
        announce="I made myself a reminder about the "
                 "pharmacy bag tomorrow morning.")
    assert r["stored"]
    path = tracker.deadlines_path(
        "personal", str(tmp_path / "projects"))
    rows = tracker.parse_deadlines(path)["deadlines"]
    assert len(rows) == 1 and "pharmacy" in rows[0]["text"]
    off = aw.make_self_reminder(
        "collect the pharmacy bag", "tomorrow morning",
        switches={"master": True, "awareness": False,
                  "reminders": True},
        base=str(tmp_path))
    assert not off["stored"]
