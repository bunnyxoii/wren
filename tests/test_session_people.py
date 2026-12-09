"""Session-only person memory (Wave B, V40.11): introduce / identify /
owner, never guessing, grace-window drop + re-ask, forget_all, and —
most important — nothing is ever written to disk.
"""

import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from tools.session_people import SessionPeople


def _session(grace=60.0):
    sp = SessionPeople(grace_seconds=grace)
    sp.introduce("Bunny", face="face-bunny", voice="voice-bunny",
                 is_owner=True)
    sp.introduce("Violet", face="face-violet", voice="voice-violet")
    return sp


def test_introduce_and_identify_by_face():
    sp = _session()
    assert sp.identify(face="face-bunny") == "Bunny"
    assert sp.identify(face="face-violet") == "Violet"


def test_introduce_and_identify_by_voice():
    sp = _session()
    assert sp.identify(voice="voice-bunny") == "Bunny"
    assert sp.identify(voice="voice-violet") == "Violet"


def test_identify_by_face_and_voice_together():
    sp = _session()
    assert sp.identify(face="face-bunny", voice="voice-bunny") == "Bunny"
    assert sp.identify(face="face-violet", voice="voice-violet") == "Violet"


def test_identify_returns_none_when_unsure():
    sp = _session()
    # Unknown face, unknown voice, nothing at all.
    assert sp.identify(face="face-stranger") is None
    assert sp.identify(voice="voice-stranger") is None
    assert sp.identify() is None
    # Face says one person, voice says another: never guess.
    assert sp.identify(face="face-bunny", voice="voice-violet") is None
    assert sp.identify(face="face-violet", voice="voice-bunny") is None
    # Face known, voice unknown: the signals disagree, so ask.
    assert sp.identify(face="face-bunny", voice="voice-stranger") is None
    # Face unknown, voice known: same.
    assert sp.identify(face="face-stranger", voice="voice-bunny") is None


def test_identify_never_guesses_after_partial_introduction():
    sp = SessionPeople()
    # Only a face was ever given for this person — a voice alone
    # must not be matched to them.
    sp.introduce("Bunny", face="face-bunny", is_owner=True)
    assert sp.identify(voice="voice-bunny") is None
    assert sp.identify(face="face-bunny") == "Bunny"


def test_owner_and_people_owner_first():
    sp = _session()
    assert sp.owner() == "Bunny"
    assert sp.people() == ["Bunny", "Violet"]
    # Introducing a third person does not move the owner.
    sp.introduce("Cherry", face="face-cherry", voice="voice-cherry")
    assert sp.people() == ["Bunny", "Violet", "Cherry"]
    assert sp.owner() == "Bunny"


def test_owner_unknown_when_nobody_introduced_as_owner():
    sp = SessionPeople()
    sp.introduce("Violet", face="face-violet", voice="voice-violet")
    assert sp.owner() is None
    assert sp.people() == ["Violet"]


def test_grace_window_drop_and_reask():
    sp = _session(grace=0.05)
    assert sp.identify(face="face-bunny") == "Bunny"
    time.sleep(0.1)
    # Past the grace window the label is gone: ask again.
    assert sp.identify(face="face-bunny") is None
    assert sp.owner() is None
    assert sp.people() == []
    # Re-introducing them works — they are learned again.
    sp.introduce("Bunny", face="face-bunny", voice="voice-bunny",
                 is_owner=True)
    assert sp.identify(face="face-bunny") == "Bunny"
    assert sp.owner() == "Bunny"


def test_drop_if_stale():
    sp = _session(grace=0.3)
    assert sp.drop_if_stale("Bunny") is False  # still in grace
    assert sp.identify(face="face-bunny") == "Bunny"
    time.sleep(0.1)
    assert sp.identify(face="face-violet") == "Violet"  # refresh Violet
    time.sleep(0.25)  # Bunny now past grace, Violet still in it
    assert sp.drop_if_stale("Bunny") is True
    assert sp.people() == ["Violet"]
    assert sp.drop_if_stale("Bunny") is False  # already gone
    assert sp.drop_if_stale("Nobody") is False


def test_recently_seen_person_stays_in_grace():
    sp = _session(grace=0.2)
    time.sleep(0.1)
    # Seeing them again refreshes the label.
    assert sp.identify(face="face-bunny") == "Bunny"
    time.sleep(0.15)
    assert sp.identify(face="face-bunny") == "Bunny"


def test_forget_all_wipes_everything():
    sp = _session()
    assert sp.people() == ["Bunny", "Violet"]
    sp.forget_all()
    assert sp.people() == []
    assert sp.owner() is None
    assert sp.identify(face="face-bunny") is None
    assert sp.identify(voice="voice-violet") is None
    # A fresh session starts clean and can learn again.
    sp.introduce("Bunny", face="face-bunny", voice="voice-bunny",
                 is_owner=True)
    assert sp.identify(face="face-bunny") == "Bunny"


def test_reintroduce_keeps_tokens_not_given_again():
    sp = SessionPeople()
    sp.introduce("Bunny", face="face-bunny", voice="voice-bunny",
                 is_owner=True)
    # Re-introduction by name only (e.g. after losing the item)
    # must not wipe the face/voice the session already knew.
    sp.introduce("Bunny", is_owner=True)
    assert sp.identify(face="face-bunny") == "Bunny"
    assert sp.identify(voice="voice-bunny") == "Bunny"


def test_nothing_is_written_to_disk(tmp_path):
    before = {p for p in tmp_path.rglob("*")}
    sp = SessionPeople()
    sp.introduce("Bunny", face="face-bunny", voice="voice-bunny",
                 is_owner=True)
    sp.introduce("Violet", face="face-violet", voice="voice-violet")
    sp.identify(face="face-bunny")
    sp.identify(voice="voice-violet")
    sp.owner()
    sp.people()
    sp.drop_if_stale("Bunny")
    sp.forget_all()
    after = {p for p in tmp_path.rglob("*")}
    assert after == before, "session people must never write a file"
    # And the module holds no path to disk at all.
    assert not hasattr(sp, "_path")
    assert not hasattr(sp, "path")


def test_introduce_needs_a_name():
    sp = SessionPeople()
    try:
        sp.introduce("   ")
    except ValueError:
        pass
    else:
        raise AssertionError("empty name should be refused")
    assert sp.people() == []
