"""Design memory (V40.12, Bunny Dec 9): design records, model-change
review, research notes labelled with source, downtime gating (never
above user work), owner delete/override, ledger + announcement on an
applied change."""

import copy

import pytest

from tools import design_memory as dm
from tools import action_ledger as ledger


def _design(tmp_path, **kw):
    args = {"name": "robot arm controller",
            "purpose": "move the arm to a named pose",
            "kind": "program",
            "decisions": [{"decision": "one joint per command",
                           "why": "the body only moves one joint at a time"}],
            "did_not_know": ["the arm's top speed"],
            "could_be_better": ["move two joints at once"],
            "built_by_model": "dolphin-8b",
            "path": "/home/user/arm.py"}
    args.update(kw)
    return dm.create(base=tmp_path, **args)


# --- records --------------------------------------------------------------


def test_create_record_holds_the_design(tmp_path):
    rec = _design(tmp_path)
    assert rec is not None
    assert rec["id"] == 1
    assert rec["name"] == "robot arm controller"
    assert rec["purpose"] == "move the arm to a named pose"
    assert rec["decisions"][0]["decision"] == "one joint per command"
    assert rec["did_not_know"] == ["the arm's top speed"]
    assert rec["could_be_better"] == ["move two joints at once"]
    assert rec["built_by_model"] == "dolphin-8b"
    assert rec["status"] == "active"
    assert dm.get(tmp_path, 1)["name"] == "robot arm controller"


def test_create_without_a_name_records_nothing(tmp_path):
    assert dm.create(base=tmp_path, name="") is None
    assert dm.load(tmp_path) == []


def test_list_active_hides_superseded_and_hidden(tmp_path):
    a = _design(tmp_path, name="one")
    b = _design(tmp_path, name="two")
    c = _design(tmp_path, name="three")
    assert dm.supersede(tmp_path, b["id"]) is True
    assert dm.hide(tmp_path, c["id"]) is True
    names = [r["name"] for r in dm.list_active(tmp_path)]
    assert names == ["one"]
    # Nothing is hard-deleted: the records are still there.
    assert len(dm.load(tmp_path)) == 3
    assert dm.get(tmp_path, b["id"])["status"] == "superseded"
    assert dm.get(tmp_path, c["id"])["status"] == "hidden"


# --- notes -----------------------------------------------------------------


def test_model_change_note_records_the_brains_words(tmp_path):
    rec = _design(tmp_path)
    note = dm.add_note(tmp_path, rec["id"], kind=dm.NOTE_MODEL_CHANGE,
                       text="With the bigger model I can move two joints at once.",
                       model="dolphin-8b-v2")
    assert note is not None
    assert note["kind"] == "model-change"
    assert note["model"] == "dolphin-8b-v2"
    assert dm.get(tmp_path, rec["id"])["notes"][0]["text"].startswith(
        "With the bigger model")


def test_research_note_requires_a_source(tmp_path):
    rec = _design(tmp_path)
    # No source: refused, never recorded sourceless.
    assert dm.add_note(tmp_path, rec["id"], kind=dm.NOTE_RESEARCH,
                       text="A faster way exists.", source="") is None
    assert dm.get(tmp_path, rec["id"])["notes"] == []
    note = dm.add_note(tmp_path, rec["id"], kind=dm.NOTE_RESEARCH,
                       text="A faster way exists.",
                       source="https://example.com/arm-speed")
    assert note is not None
    assert note["source"] == "https://example.com/arm-speed"


def test_note_on_a_hidden_record_is_refused(tmp_path):
    rec = _design(tmp_path)
    assert dm.hide(tmp_path, rec["id"]) is True
    assert dm.add_note(tmp_path, rec["id"], kind=dm.NOTE_REVIEW,
                       text="better") is None


# --- model-change review ------------------------------------------------------


def test_review_prompt_carries_the_whole_design(tmp_path):
    rec = _design(tmp_path)
    prompt = dm.review_prompt(rec, "dolphin-8b-v2")
    assert "robot arm controller" in prompt
    assert "one joint per command" in prompt
    assert "the arm's top speed" in prompt
    assert "move two joints at once" in prompt
    assert "dolphin-8b-v2" in prompt
    assert "guess" in prompt.lower()


def test_review_candidates_only_when_the_model_changed(tmp_path):
    _design(tmp_path, built_by_model="dolphin-8b")
    _design(tmp_path, name="other", built_by_model="dolphin-8b-v2")
    # Current model v2: only the record built by v1 is a candidate
    # (the one built by v2 was already built by this model).
    cands = dm.review_candidates(tmp_path, "dolphin-8b-v2")
    assert [c["name"] for c in cands] == ["robot arm controller"]
    # A newer current model: both records are candidates.
    cands = dm.review_candidates(tmp_path, "dolphin-8b-v3")
    assert [c["name"] for c in cands] == ["robot arm controller",
                                          "other"]


def test_review_next_candidate_records_the_brains_note(tmp_path):
    rec = _design(tmp_path)
    note = dm.review_next_candidate(
        tmp_path, "dolphin-8b-v2",
        generate_fn=lambda prompt: (
            "The bigger model can plan two joints at once."))
    assert note is not None
    assert note["kind"] == "model-change"
    assert note["model"] == "dolphin-8b-v2"
    # Reviewed once for this model: no longer a candidate.
    assert dm.review_candidates(tmp_path, "dolphin-8b-v2") == []


def test_review_next_candidate_without_a_brain_records_nothing(tmp_path):
    rec = _design(tmp_path)
    assert dm.review_next_candidate(tmp_path, "dolphin-8b-v2",
                                    generate_fn=lambda p: "") is None
    assert dm.review_next_candidate(tmp_path, "dolphin-8b-v2",
                                    generate_fn=None) is None
    assert dm.get(tmp_path, rec["id"])["notes"] == []
    # Still a candidate — it waits for a tick with a brain.
    assert len(dm.review_candidates(tmp_path, "dolphin-8b-v2")) == 1


# --- apply: ledger + announcement ----------------------------------------------


def test_apply_change_ledgers_and_announces(tmp_path):
    rec = _design(tmp_path)
    announcement = dm.apply_change(
        tmp_path, rec["id"],
        "move two joints at once when the pose allows it",
        model="dolphin-8b-v2")
    assert announcement is not None
    assert "robot arm controller" in announcement
    assert "move two joints at once" in announcement
    # The ledger has it (so it is announced like any action).
    entries = ledger.load(tmp_path)
    assert any(e.get("action") == "design_improvement"
               for e in entries)
    # And the record carries an "applied" note.
    notes = dm.get(tmp_path, rec["id"])["notes"]
    assert notes[-1]["kind"] == "applied"


def test_apply_change_without_a_record_records_nothing(tmp_path):
    assert dm.apply_change(tmp_path, 999, "change") is None
    assert ledger.load(tmp_path) == []
