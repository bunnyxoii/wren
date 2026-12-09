"""Owner identification by ITEM (Wave B, V40.11): item + session
face/voice must agree, another person with the item is never the
owner, losing the item never locks the owner out (secret-word
fallback + re-introduction), and the secret is stored hashed,
never plaintext.

All file writes go to tmp_path (base=), never the live tree.
"""

import json
import sys
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from tools import owner_item
from tools.session_people import SessionPeople

ITEM = "red scarf with a silver pin"
SECRET = "hunter2-moon"


def _session():
    sp = SessionPeople()
    sp.introduce("Bunny", face="face-bunny", voice="voice-bunny",
                 is_owner=True)
    sp.introduce("Violet", face="face-violet", voice="voice-violet")
    return sp


def test_set_and_read_owner_item(tmp_path):
    assert owner_item.owner_item(base=tmp_path) is None
    assert owner_item.set_owner_item(ITEM, base=tmp_path) == ITEM
    assert owner_item.owner_item(base=tmp_path) == ITEM
    # Stored as plain words in self/body/owner_item.json.
    stored = json.loads(
        (tmp_path / "self" / "body" / "owner_item.json").read_text())
    assert stored["description"] == ITEM


def test_owner_item_matches_case_and_spacing_insensitively(tmp_path):
    owner_item.set_owner_item(ITEM, base=tmp_path)
    sp = _session()
    verdict, _ = owner_item.check_owner("  Red Scarf with a Silver Pin ",
                                        face="face-bunny",
                                        session_people=sp, base=tmp_path)
    assert verdict == "owner"


def test_item_and_face_agree_is_owner(tmp_path):
    owner_item.set_owner_item(ITEM, base=tmp_path)
    sp = _session()
    verdict, reason = owner_item.check_owner(
        ITEM, face="face-bunny", session_people=sp, base=tmp_path)
    assert verdict == "owner", reason
    # Voice alone agreeing is also enough.
    verdict, _ = owner_item.check_owner(
        ITEM, voice="voice-bunny", session_people=sp, base=tmp_path)
    assert verdict == "owner"
    # Face + voice together agreeing is enough.
    verdict, _ = owner_item.check_owner(
        ITEM, face="face-bunny", voice="voice-bunny",
        session_people=sp, base=tmp_path)
    assert verdict == "owner"


def test_item_matches_but_face_is_someone_else_is_unsure(tmp_path):
    owner_item.set_owner_item(ITEM, base=tmp_path)
    sp = _session()
    verdict, _ = owner_item.check_owner(
        ITEM, face="face-violet", session_people=sp, base=tmp_path)
    assert verdict == "unsure"


def test_another_person_with_the_item_is_never_owner(tmp_path):
    owner_item.set_owner_item(ITEM, base=tmp_path)
    sp = _session()
    # Violet wearing Bunny's item: the item must never override the
    # face/voice check.
    for kwargs in ({"face": "face-violet"},
                   {"voice": "voice-violet"},
                   {"face": "face-violet", "voice": "voice-violet"}):
        verdict, _ = owner_item.check_owner(
            ITEM, session_people=sp, base=tmp_path, **kwargs)
        assert verdict == "unsure", kwargs


def test_owner_without_the_item_is_unsure_not_locked_out(tmp_path):
    owner_item.set_owner_item(ITEM, base=tmp_path)
    sp = _session()
    # Bunny, recognised by the session, but not wearing the item:
    # unsure (use the fallback), never "not-owner".
    verdict, _ = owner_item.check_owner(
        None, face="face-bunny", session_people=sp, base=tmp_path)
    assert verdict == "unsure"
    verdict, _ = owner_item.check_owner(
        "blue hat", face="face-bunny", session_people=sp, base=tmp_path)
    assert verdict == "unsure"


def test_known_non_owner_without_item_is_not_owner(tmp_path):
    owner_item.set_owner_item(ITEM, base=tmp_path)
    sp = _session()
    verdict, _ = owner_item.check_owner(
        "blue hat", face="face-violet", session_people=sp, base=tmp_path)
    assert verdict == "not-owner"


def test_unknown_person_is_unsure_never_owner(tmp_path):
    owner_item.set_owner_item(ITEM, base=tmp_path)
    sp = _session()
    # Stranger wearing the item: unsure, ask — never owner.
    verdict, _ = owner_item.check_owner(
        ITEM, face="face-stranger", session_people=sp, base=tmp_path)
    assert verdict == "unsure"
    # Stranger, no item: unsure too — Wren asks rather than guesses.
    verdict, _ = owner_item.check_owner(
        None, face="face-stranger", session_people=sp, base=tmp_path)
    assert verdict == "unsure"


def test_no_item_set_is_unsure(tmp_path):
    sp = _session()
    verdict, _ = owner_item.check_owner(
        ITEM, face="face-bunny", session_people=sp, base=tmp_path)
    assert verdict == "unsure"


def test_no_session_data_item_alone_is_never_enough(tmp_path):
    owner_item.set_owner_item(ITEM, base=tmp_path)
    verdict, _ = owner_item.check_owner(ITEM, base=tmp_path)
    assert verdict == "unsure"


def test_losing_the_item_fallback_secret_word_works(tmp_path):
    owner_item.set_owner_item(ITEM, base=tmp_path)
    owner_item.set_owner_secret(SECRET, base=tmp_path)
    sp = SessionPeople()  # fresh session: the item is lost, labels gone
    assert sp.owner() is None
    assert owner_item.fallback_identify("Bunny", SECRET, sp,
                                        base=tmp_path) is True
    assert sp.owner() == "Bunny"
    # And now the owner check works again, item or no item.
    verdict, _ = owner_item.check_owner(
        None, face="face-bunny", session_people=sp, base=tmp_path)
    assert verdict == "unsure"  # no item seen, but owner is known again
    assert sp.owner() == "Bunny"


def test_fallback_keeps_session_face_and_voice(tmp_path):
    owner_item.set_owner_secret(SECRET, base=tmp_path)
    sp = SessionPeople()
    sp.introduce("Bunny", face="face-bunny", voice="voice-bunny")
    assert sp.owner() is None
    assert owner_item.fallback_identify("Bunny", SECRET, sp,
                                        base=tmp_path) is True
    assert sp.owner() == "Bunny"
    assert sp.identify(face="face-bunny") == "Bunny"
    assert sp.identify(voice="voice-bunny") == "Bunny"


def test_wrong_secret_fails(tmp_path):
    owner_item.set_owner_secret(SECRET, base=tmp_path)
    sp = SessionPeople()
    assert owner_item.fallback_identify("Bunny", "wrong-word", sp,
                                        base=tmp_path) is False
    assert owner_item.fallback_identify("Bunny", "", sp,
                                        base=tmp_path) is False
    assert sp.owner() is None


def test_fallback_with_no_secret_set_fails(tmp_path):
    sp = SessionPeople()
    assert owner_item.fallback_identify("Bunny", SECRET, sp,
                                        base=tmp_path) is False
    assert sp.owner() is None


def test_secret_is_stored_hashed_never_plaintext(tmp_path):
    owner_item.set_owner_secret(SECRET, base=tmp_path)
    path = tmp_path / "self" / "body" / "owner_secret.json"
    raw = path.read_text()
    assert SECRET not in raw, "secret must never be stored in plaintext"
    stored = json.loads(raw)
    assert stored["algorithm"] == "pbkdf2-sha256"
    assert stored["salt"] and stored["hash"]
    assert stored["hash"] != SECRET
    assert owner_item.check_secret(SECRET, base=tmp_path) is True
    assert owner_item.check_secret("wrong-word", base=tmp_path) is False
    assert owner_item.owner_secret_set(base=tmp_path) is True
    assert owner_item.owner_secret_set(base=tmp_path / "empty") is False


def test_secret_word_can_be_changed(tmp_path):
    owner_item.set_owner_secret(SECRET, base=tmp_path)
    owner_item.set_owner_secret("new-secret-word", base=tmp_path)
    assert owner_item.check_secret("new-secret-word", base=tmp_path) is True
    assert owner_item.check_secret(SECRET, base=tmp_path) is False


def test_set_owner_item_needs_a_description(tmp_path):
    with pytest.raises(ValueError):
        owner_item.set_owner_item("   ", base=tmp_path)
    assert owner_item.owner_item(base=tmp_path) is None


def test_clear_owner_item(tmp_path):
    owner_item.set_owner_item(ITEM, base=tmp_path)
    assert owner_item.clear_owner_item(base=tmp_path) is True
    assert owner_item.owner_item(base=tmp_path) is None
    assert owner_item.clear_owner_item(base=tmp_path) is False


def test_owner_files_live_under_self_body(tmp_path):
    owner_item.set_owner_item(ITEM, base=tmp_path)
    owner_item.set_owner_secret(SECRET, base=tmp_path)
    body_dir = tmp_path / "self" / "body"
    assert (body_dir / "owner_item.json").exists()
    assert (body_dir / "owner_secret.json").exists()
    # Nothing else is written by this module.
    assert {p.name for p in body_dir.iterdir()} == {
        "owner_item.json", "owner_secret.json"}
