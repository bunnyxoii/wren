"""Tests for tools/sound_memory.py — taught sound memory
(V40.16, Bunny Dec 12): teach a sound, Wren remembers it and
knows it next time.

Mocked throughout: fake embeddings, fake ONNX sessions, fake
audio windows. No real model, no microphone, no network.
Never touches the live self/ — every test uses tmp_path as
base. The real-model proof (real INT8 CLAP, synthesized
bell/arpeggio/noise sounds taught and recognized) is run
live and recorded in the V40.16 ship notes: same-sound
variants 0.907-0.973, different sounds up to 0.895, unknown
best 0.814 — the STRONG 0.90 / MAYBE 0.85 hedges come from
those measurements.
"""

import math

import numpy as np
import pytest

from tools import sound_listen as slmod
from tools import sound_memory as smmod

SWITCHES_ON = {"master": True}
SWITCHES_OFF = {"master": False}


def _emb(cos_to_first=1.0, axis=1):
    """Unit vector whose cosine to the first basis vector is
    cos_to_first."""
    vec = [0.0] * 512
    vec[0] = cos_to_first
    vec[axis] = math.sqrt(max(0.0, 1.0 - cos_to_first ** 2))
    return vec


def _sine(seconds=0.5, freq=440.0, amp=0.5):
    return [amp * math.sin(2 * math.pi * freq * i / 48000)
            for i in range(int(seconds * 48000))]


class FakeAudioSession:
    def __init__(self, embedding):
        self.embedding = embedding

    def run(self, outputs, inputs):
        assert outputs == ["audio_embeds"]
        return [np.array([self.embedding], dtype=np.float32)]


class FakeTextSession:
    def __init__(self, cosines=None):
        self.cosines = cosines

    def run(self, outputs, inputs):
        n = int(inputs["input_ids"].shape[0])
        cosines = self.cosines or [0.10] * n
        rows = []
        for cos in cosines[:n]:
            cos = max(-1.0, min(1.0, cos))
            rows.append([cos, math.sqrt(max(0.0, 1 - cos * cos))]
                        + [0.0] * 510)
        return [np.array(rows, dtype=np.float32)]


class FakeTokenizer:
    def encode(self, text):
        return [0, 7, 2], [1, 1, 1]


def _sessions(embedding, text_cosines=None):
    return (FakeAudioSession(embedding),
            FakeTextSession(text_cosines))


def _fake_model_dir(tmp_path):
    """Listener model files present (empty bytes) — enough
    for model_status() to pass with injected fakes."""
    mdir = tmp_path / "models" / "clap_general"
    for rel in (slmod.AUDIO_MODEL_INT8, slmod.TEXT_MODEL_INT8) \
            + slmod.TOKENIZER_FILES:
        path = mdir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fake")
    return mdir


@pytest.fixture(autouse=True)
def _clean_ram():
    smmod._LAST_HEARD.clear()
    smmod._PENDING.clear()
    yield
    smmod._LAST_HEARD.clear()
    smmod._PENDING.clear()


# --- Store / teach / match basics ---

def test_teach_and_match_strong(tmp_path):
    ok, reply, sound = smmod.teach(
        "my kettle", embedding=_emb(1.0), base=tmp_path)
    assert ok and "remember that sound" in reply
    match = smmod.match_embedding(_emb(0.95), base=tmp_path)
    assert match["label"] == "my kettle"
    assert match["strength"] == "strong"
    assert "That is my kettle" in smmod.render_match(match)


def test_match_maybe_and_weak(tmp_path):
    smmod.teach("my kettle", embedding=_emb(1.0), base=tmp_path)
    maybe = smmod.match_embedding(_emb(0.87), base=tmp_path)
    assert maybe["strength"] == "maybe"
    assert "not certain" in smmod.render_match(maybe)
    weak = smmod.match_embedding(_emb(0.70), base=tmp_path)
    assert weak["strength"] == "weak"
    assert smmod.render_match(weak) == ""


def test_no_taught_sounds_no_match(tmp_path):
    assert smmod.match_embedding(_emb(1.0), base=tmp_path) is None
    assert smmod.summary(base=tmp_path) == ""
    assert smmod.sounds_block(base=tmp_path) == ""


def test_teach_again_adds_example(tmp_path):
    smmod.teach("my kettle", embedding=_emb(1.0), base=tmp_path)
    ok, reply, sound = smmod.teach(
        "the kettle", embedding=_emb(0.96, axis=2),
        base=tmp_path)
    # "the kettle" cleans to "kettle" — a different label that
    # conflicts strongly, so it asks instead of filing.
    assert not ok and "already taught" in reply
    ok, reply, sound = smmod.teach(
        "my kettle", embedding=_emb(0.96, axis=2),
        base=tmp_path)
    assert ok and "another example" in reply
    assert len(sound["examples"]) == 2
    match = smmod.match_embedding(_emb(0.96, axis=2),
                                  base=tmp_path)
    assert match["examples"] == 2
    assert match["cosine"] > 0.99


def test_conflict_asks_then_yes_and_no(tmp_path):
    smmod.teach("my kettle", embedding=_emb(1.0), base=tmp_path)
    ok, reply, _s = smmod.teach(
        "my alarm", embedding=_emb(0.97), base=tmp_path)
    assert not ok and "Teach it as 'my alarm' anyway" in reply
    # No: nothing filed.
    reply = smmod.handle_chat_turn("no", base=tmp_path)
    assert "Left as my kettle" in reply
    assert smmod.get(tmp_path, "my alarm") is None
    # Ask again, then yes: filed.
    smmod.teach("my alarm", embedding=_emb(0.97), base=tmp_path)
    reply = smmod.handle_chat_turn("yes", base=tmp_path)
    assert "remember that sound as 'my alarm'" in reply
    assert smmod.get(tmp_path, "my alarm") is not None


def test_forget_hides_never_deletes_and_reteach_restores(tmp_path):
    smmod.teach("my kettle", embedding=_emb(1.0), base=tmp_path)
    ok, reply = smmod.forget("my kettle", base=tmp_path)
    assert ok and "hidden, not deleted" in reply
    # Still in the store, no longer matches.
    assert smmod.get(tmp_path, "my kettle")["status"] == "hidden"
    assert smmod.match_embedding(_emb(1.0), base=tmp_path) is None
    assert "forgotten (hidden)" in smmod.summary(base=tmp_path)
    ok, reply, _s = smmod.teach(
        "my kettle", embedding=_emb(1.0), base=tmp_path)
    assert ok and "is back" in reply
    assert smmod.match_embedding(_emb(1.0),
                                 base=tmp_path) is not None


def test_rename_keeps_history_and_refuses_clash(tmp_path):
    smmod.teach("my kettle", embedding=_emb(1.0), base=tmp_path)
    smmod.teach("my alarm", embedding=_emb(0.0, axis=3),
                base=tmp_path)
    ok, reply = smmod.rename("my kettle", "my alarm",
                             base=tmp_path)
    assert not ok and "already a taught sound" in reply
    ok, reply = smmod.rename(
        "my kettle", "the whistling kettle", base=tmp_path)
    assert ok and "now 'whistling kettle'" in reply
    sound = smmod.get(tmp_path, "whistling kettle")
    assert sound["renames"][0]["from"] == "my kettle"
    match = smmod.match_embedding(_emb(1.0), base=tmp_path)
    assert match["label"] == "whistling kettle"


def test_persistence_across_reload(tmp_path):
    smmod.teach("my kettle", embedding=_emb(1.0), base=tmp_path)
    # A fresh load from disk (a restart) sees it.
    data = smmod.load(base=tmp_path)
    assert len(data["sounds"]) == 1
    assert data["sounds"][0]["examples"][0]["embedding"]
    assert "my kettle" in smmod.sounds_block(base=tmp_path)


# --- The biometric boundary ---

def test_person_voice_label_stores_no_fingerprint(tmp_path):
    ok, reply, sound = smmod.teach(
        "my voice", embedding=_emb(1.0), base=tmp_path)
    assert ok and "will not store a fingerprint" in reply
    assert sound["kind"] == "note"
    assert sound["examples"] == []
    stored = smmod.load(base=tmp_path)["sounds"][0]
    assert stored["examples"] == []
    # A note never matches, even a perfect embedding.
    assert smmod.match_embedding(_emb(1.0), base=tmp_path) is None


def test_named_person_talking_label_is_note_only(tmp_path):
    for label in ("Violet's voice", "Violet talking",
                  "me singing", "her voice"):
        assert smmod.label_names_person_voice(label), label
    for label in ("my kettle", "the doorbell", "my alarm",
                  "dog barking"):
        assert not smmod.label_names_person_voice(label), label


def test_speech_window_stores_no_fingerprint(tmp_path):
    scores = {"room": [("talking", 0.42, 0.9),
                       ("kettle", 0.10, 0.1)],
              "outside": [("rain", 0.12, 0.5)]}
    assert smmod.window_is_speech(scores)
    ok, reply, sound = smmod.teach(
        "my kettle", embedding=_emb(1.0), scores=scores,
        base=tmp_path)
    assert ok and sound["kind"] == "note"
    assert sound["examples"] == []


def test_quiet_speech_label_does_not_block_teaching(tmp_path):
    scores = {"room": [("kettle", 0.40, 0.9),
                       ("talking", 0.20, 0.1)],
              "outside": []}
    assert not smmod.window_is_speech(scores)
    ok, _reply, sound = smmod.teach(
        "my kettle", embedding=_emb(1.0), scores=scores,
        base=tmp_path)
    assert ok and sound["kind"] == "sound"


# --- Chat door ---

def test_chat_teach_list_forget(tmp_path):
    _fake_model_dir(tmp_path)
    reply = smmod.handle_chat_turn(
        "remember that sound, that's my kettle",
        switches=SWITCHES_ON, base=tmp_path,
        _audio=_sine(), _sessions=_sessions(_emb(1.0)),
        _tokenizer=FakeTokenizer())
    assert "remember that sound as 'my kettle'" in reply
    reply = smmod.handle_chat_turn(
        "what sounds do you know?", base=tmp_path)
    assert "my kettle" in reply and "1 example" in reply
    reply = smmod.handle_chat_turn(
        "forget the sound called my kettle", base=tmp_path)
    assert "Forgotten" in reply
    reply = smmod.handle_chat_turn(
        "rename the sound my kettle to whistling kettle",
        base=tmp_path)
    assert "now 'whistling kettle'" in reply


def test_chat_teach_from_last_heard(tmp_path):
    smmod.note_last_heard(
        {"audio_embedding": _emb(1.0), "room": [],
         "outside": []}, base=tmp_path)
    reply = smmod.handle_chat_turn(
        "remember that sound, that's my doorbell",
        switches=SWITCHES_ON, base=tmp_path)
    assert "remember that sound as 'my doorbell'" in reply


def test_chat_guest_never_teaches(tmp_path):
    _fake_model_dir(tmp_path)
    reply = smmod.handle_chat_turn(
        "remember that sound, that's my kettle",
        switches=SWITCHES_ON, base=tmp_path, speaker="guest",
        _audio=_sine(), _sessions=_sessions(_emb(1.0)),
        _tokenizer=FakeTokenizer())
    assert reply is None
    assert smmod.list_sounds(base=tmp_path) == []


def test_chat_master_off_cannot_listen_to_teach(tmp_path):
    _fake_model_dir(tmp_path)
    reply = smmod.handle_chat_turn(
        "remember that sound, that's my kettle",
        switches=SWITCHES_OFF, base=tmp_path,
        _audio=_sine(), _sessions=_sessions(_emb(1.0)),
        _tokenizer=FakeTokenizer())
    assert "master switch is OFF" in reply
    assert smmod.list_sounds(base=tmp_path) == []


def test_chat_silence_teaches_nothing(tmp_path):
    _fake_model_dir(tmp_path)
    reply = smmod.handle_chat_turn(
        "remember that sound, that's my kettle",
        switches=SWITCHES_ON, base=tmp_path,
        _audio=[0.0] * 48000,
        _sessions=_sessions(_emb(1.0)),
        _tokenizer=FakeTokenizer())
    assert "heard nothing" in reply
    assert smmod.list_sounds(base=tmp_path) == []


def test_chat_unrelated_turn_falls_through(tmp_path):
    assert smmod.handle_chat_turn(
        "what is the weather like?", base=tmp_path) is None
    assert smmod.handle_chat_turn(
        "remember to buy milk", base=tmp_path) is None


def test_chat_person_voice_teach_is_note(tmp_path):
    reply = smmod.handle_chat_turn(
        "remember that sound, that's my voice",
        switches=SWITCHES_ON, base=tmp_path)
    assert "will not store a fingerprint" in reply
    stored = smmod.load(base=tmp_path)["sounds"]
    assert len(stored) == 1 and stored[0]["examples"] == []


# --- Recognition through the sound door ---

def test_sound_door_reports_taught_match(tmp_path):
    _fake_model_dir(tmp_path)
    smmod.teach("my kettle", embedding=_emb(1.0), base=tmp_path)
    n = len(slmod.ROOM_SOUNDS) + len(slmod.OUTSIDE_SOUNDS)
    reply = slmod.handle_chat_turn(
        "what's that sound?", switches=SWITCHES_ON,
        base=tmp_path, _audio=_sine(),
        _sessions=_sessions(_emb(0.95), [0.10] * n),
        _tokenizer=FakeTokenizer())
    assert reply.startswith("That is my kettle")
    # And the window is now teachable from RAM.
    assert smmod._last_heard(base=tmp_path) is not None


def test_sound_door_unknown_sound_no_taught_claim(tmp_path):
    _fake_model_dir(tmp_path)
    smmod.teach("my kettle", embedding=_emb(1.0), base=tmp_path)
    n = len(slmod.ROOM_SOUNDS) + len(slmod.OUTSIDE_SOUNDS)
    reply = slmod.handle_chat_turn(
        "what's that sound?", switches=SWITCHES_ON,
        base=tmp_path, _audio=_sine(),
        _sessions=_sessions(_emb(0.60), [0.10] * n),
        _tokenizer=FakeTokenizer())
    assert "my kettle" not in reply


# --- Backup carries taught sounds ---

def test_backup_collects_taught_sounds(tmp_path):
    from tools import backup as backupmod
    smmod.teach("my kettle", embedding=_emb(1.0), base=tmp_path)
    files, _skipped, _secrets = backupmod.collect_backup_files(
        base=tmp_path)
    assert "self/taught_sounds.json" in files


def test_corrupt_store_reads_blank(tmp_path):
    path = smmod.store_path(base=tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text("{not json", encoding="utf-8")
    assert smmod.load(base=tmp_path)["sounds"] == []
    assert smmod.match_embedding(_emb(1.0), base=tmp_path) is None


# --- Wren's own initiative (Bunny, Dec 12 ~03:24) ---

INIT_ON = {"master": True, "initiative": True}
INIT_OFF = {"master": True, "initiative": False}


def _heard(embedding, top=("alarm", 0.30)):
    return {"audio_embedding": embedding,
            "room": [(top[0], top[1], 0.5), ("kettle", 0.10, 0.1)],
            "outside": [("rain", 0.12, 0.4)]}


def test_initiative_off_never_self_stores(tmp_path):
    for _ in range(5):
        note = smmod.note_heard_for_initiative(
            _heard(_emb(1.0)), switches=INIT_OFF, base=tmp_path,
            generate_fn=lambda p: "REMEMBER: that beeping")
    assert note == ""
    assert smmod.list_sounds(base=tmp_path) == []
    assert smmod.load(base=tmp_path)["candidates"] == []


def test_initiative_recurring_sound_brain_decides(tmp_path):
    notes = []
    for i in range(3):
        notes.append(smmod.note_heard_for_initiative(
            _heard(_emb(0.99 - i * 0.01, axis=2 + i)),
            switches=INIT_ON, base=tmp_path,
            generate_fn=lambda p: "REMEMBER: that beeping thing"))
    assert notes[0] == "" and notes[1] == ""
    assert "I decided to remember that sound myself" in notes[2]
    assert "that beeping thing" in notes[2]
    sound = smmod.get(tmp_path, "that beeping thing")
    assert sound["origin"] == "wren"
    assert "decided it was worth remembering" in sound["why"]
    # Recognized later, and listed as Wren's own decision.
    match = smmod.match_embedding(_emb(0.99, axis=2),
                                  base=tmp_path)
    assert match["label"] == "that beeping thing"
    assert "Wren decided to remember this itself" \
        in smmod.summary(base=tmp_path)


def test_initiative_brain_can_skip(tmp_path):
    note = ""
    for _ in range(3):
        note = smmod.note_heard_for_initiative(
            _heard(_emb(1.0)), switches=INIT_ON, base=tmp_path,
            generate_fn=lambda p: "SKIP")
    assert note == ""
    assert smmod.list_sounds(base=tmp_path) == []
    cand = smmod.load(base=tmp_path)["candidates"][0]
    assert cand["status"] == "declined"


def test_initiative_no_brain_placeholder_after_more(tmp_path):
    note = ""
    for _ in range(5):
        note = smmod.note_heard_for_initiative(
            _heard(_emb(1.0)), switches=INIT_ON, base=tmp_path,
            generate_fn=lambda p: "")
    assert "unknown sound I keep hearing" in note
    sound = smmod.get(tmp_path, "unknown sound I keep hearing")
    assert sound["origin"] == "wren"


def test_initiative_speech_never_candidate(tmp_path):
    speech = {"audio_embedding": _emb(1.0),
              "room": [("talking", 0.45, 0.9)], "outside": []}
    for _ in range(5):
        note = smmod.note_heard_for_initiative(
            speech, switches=INIT_ON, base=tmp_path,
            generate_fn=lambda p: "REMEMBER: that voice")
    assert note == ""
    assert smmod.load(base=tmp_path)["candidates"] == []
    assert smmod.list_sounds(base=tmp_path) == []


def test_initiative_known_sound_dedup_counts_hearing(tmp_path):
    smmod.teach("my kettle", embedding=_emb(1.0), base=tmp_path)
    for _ in range(4):
        note = smmod.note_heard_for_initiative(
            _heard(_emb(0.99)), switches=INIT_ON, base=tmp_path,
            generate_fn=lambda p: "REMEMBER: duplicate")
    assert note == ""
    sounds = smmod.list_sounds(base=tmp_path)
    assert len(sounds) == 1
    assert sounds[0]["heard_count"] == 4


def test_initiative_master_off_blocks(tmp_path):
    for _ in range(4):
        note = smmod.note_heard_for_initiative(
            _heard(_emb(1.0)),
            switches={"master": False, "initiative": True},
            base=tmp_path,
            generate_fn=lambda p: "REMEMBER: that beeping")
    assert note == ""
    assert smmod.load(base=tmp_path)["candidates"] == []


def test_self_remembered_forget_and_backup(tmp_path):
    for _ in range(3):
        smmod.note_heard_for_initiative(
            _heard(_emb(1.0)), switches=INIT_ON, base=tmp_path,
            generate_fn=lambda p: "REMEMBER: that beeping thing")
    from tools import backup as backupmod
    files, _s, _sec = backupmod.collect_backup_files(base=tmp_path)
    assert "self/taught_sounds.json" in files
    ok, reply = smmod.forget("that beeping thing", base=tmp_path)
    assert ok and "Forgotten" in reply
    assert smmod.match_embedding(_emb(1.0), base=tmp_path) is None


# --- Deep-test fixes (Dec 13): switch + rename holes ---

def test_master_off_cannot_teach_from_last_heard(tmp_path):
    smmod.note_last_heard(
        {"audio_embedding": _emb(1.0), "room": [],
         "outside": []}, base=tmp_path)
    reply = smmod.handle_chat_turn(
        "remember that sound, that's my kettle",
        switches=SWITCHES_OFF, base=tmp_path)
    assert "master switch is OFF" in reply
    assert smmod.get(tmp_path, "my kettle") is None


def test_master_off_pending_yes_stores_nothing(tmp_path):
    smmod.teach("my kettle", embedding=_emb(1.0), base=tmp_path)
    ok, _reply, _s = smmod.teach(
        "my alarm", embedding=_emb(0.97), base=tmp_path)
    assert not ok  # conflict question pending
    reply = smmod.handle_chat_turn(
        "yes", switches=SWITCHES_OFF, base=tmp_path)
    assert "master switch is OFF" in reply
    assert smmod.get(tmp_path, "my alarm") is None
    # The yes is still answerable once the switch is back on.
    reply = smmod.handle_chat_turn(
        "yes", switches=SWITCHES_ON, base=tmp_path)
    assert "remember that sound as 'my alarm'" in reply


def test_rename_to_person_voice_refused(tmp_path):
    smmod.teach("my doorbell", embedding=_emb(1.0), base=tmp_path)
    for new in ("my voice", "Violet talking"):
        ok, reply = smmod.rename("my doorbell", new, base=tmp_path)
        assert not ok and "person's-voice" in reply
        assert smmod.get(tmp_path, new) is None
    assert smmod.get(tmp_path, "my doorbell")["kind"] == "sound"
