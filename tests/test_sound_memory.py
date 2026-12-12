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
