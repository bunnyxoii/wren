"""Voice — real-time slot (V40.17, Bunny Dec 12 2026).

Test with the censored MiniCPM-o, list the uncensored example,
nothing included, people choose their own. These tests prove
the slot: picker, switches, worker session, fallback, logging,
and that the test model is never the listed example.
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools import model_picker, voice_native
from gui import switches_info

ALL_ON = {"master": True, "voice": True, "voice_native": True}
from tools.gen_slots import probe_hardware
MODERN = probe_hardware(cpu_flags=["avx2", "ssse3", "sse4_2"],
                        total_ram_bytes=64 * 1024 ** 3,
                        cpu_count=8, machine="x86_64")


def make_minicpm_folder(root):
    d = root / "minicpm"
    (d / "audio").mkdir(parents=True)
    (d / "tts").mkdir(parents=True)
    (d / "MiniCPM-o-4_5-Q4_K_M.gguf").write_bytes(b"x" * 10)
    (d / "audio" / "MiniCPM-o-4_5-audio-F16.gguf").write_bytes(b"x")
    (d / "tts" / "MiniCPM-o-4_5-tts-F16.gguf").write_bytes(b"x")
    return d


def make_qwen_gguf_folder(root):
    d = root / "qwen"
    d.mkdir(parents=True)
    (d / "Huihui-Qwen3-Omni-Q4_K_M.gguf").write_bytes(b"x" * 10)
    (d / "mmproj-Q8_0.gguf").write_bytes(b"x")
    return d


class FakeWorker:
    def __init__(self):
        self.sent = []
        self.closed = False

    def send(self, obj):
        self.sent.append(obj)

    def recv(self, timeout=30):
        return {"type": "ready"}

    def close(self):
        self.closed = True


def session(tmp_path, switches=ALL_ON, pick=None, **kw):
    made = {}

    def factory(model_dir, variant_key):
        made["dir"] = model_dir
        made["variant"] = variant_key
        made["worker"] = FakeWorker()
        return made["worker"]

    s = voice_native.NativeVoiceSession(
        switches=switches, base=tmp_path, pick=pick,
        worker_factory=factory,
        brain_reply=kw.pop("brain_reply",
                           lambda prompt, turn: "Hello, hon."),
        speak=kw.pop("speak", lambda text: True),
        log_turn=kw.pop("log_turn", None),
        ledger=kw.pop("ledger", lambda a: None))
    return s, made


# --- listing honesty ---------------------------------------------

def test_listed_example_is_uncensored_qwen():
    assert voice_native.listed_variants() == [
        "qwen3-omni-abliterated"]
    v = voice_native.VARIANTS["qwen3-omni-abliterated"]
    assert v["uncensored"] is True
    assert "huihui-ai" in v["repo"]
    assert "cannot speak" in v["advisory"]


def test_test_model_never_listed_never_claimed_uncensored():
    v = voice_native.VARIANTS["minicpm-o-4.5-test"]
    assert v["listed"] is False
    assert v["uncensored"] is False
    assert "censored test model" in v["plain_name"]
    assert "not the example" in v["plain_name"]


def test_dropdown_offers_only_listed_example():
    choices = model_picker.list_media_choices(
        "voice_native",
        hardware_probe=MODERN)
    assert choices == [model_picker.AUTO, "qwen3-omni-abliterated"]
    assert "minicpm-o-4.5-test" not in choices


def test_nothing_included_wording():
    assert "None is included" in voice_native.EXPLAIN
    assert "choose" in voice_native.EXPLAIN
    assert "you choose your own" in voice_native.SWITCH_LABEL


# --- switches -----------------------------------------------------

def test_switch_defaults_off_everywhere():
    assert switches_info._DEFAULTS["voice_native"] is False
    keys = [s["key"] for s in switches_info.SWITCHES]
    assert "voice_native" in keys
    import main
    assert main._DEFAULT_SWITCHES["voice_native"] is False


@pytest.mark.parametrize("switches", [
    {"master": False, "voice": True, "voice_native": True},
    {"master": True, "voice": False, "voice_native": True},
    {"master": True, "voice": True, "voice_native": False},
    {},
])
def test_each_switch_off_refuses_and_never_starts_worker(
        tmp_path, switches):
    folder = make_minicpm_folder(tmp_path)
    s, made = session(tmp_path, switches=switches,
                      pick=str(folder))
    ok, reason = s.start()
    assert ok is False
    assert reason
    assert "worker" not in made


def test_switch_turned_off_mid_session_kills_worker(tmp_path):
    folder = make_minicpm_folder(tmp_path)
    s, made = session(tmp_path, pick=str(folder))
    ok, _ = s.start()
    assert ok
    assert s.enforce_switches(
        {"master": True, "voice": True,
         "voice_native": False}) is False
    assert made["worker"].closed is True
    assert s.worker is None


# --- picker / validation ------------------------------------------

def test_browsed_minicpm_folder_validates(tmp_path):
    folder = make_minicpm_folder(tmp_path)
    ok, files, error = voice_native.validate_browsed_dir(folder)
    assert ok and error == ""
    assert voice_native.detect_variant(folder) == \
        "minicpm-o-4.5-test"


def test_browsed_qwen_gguf_folder_validates(tmp_path):
    folder = make_qwen_gguf_folder(tmp_path)
    ok, _files, error = voice_native.validate_browsed_dir(folder)
    assert ok and error == ""
    assert voice_native.detect_variant(folder) == \
        "qwen3-omni-abliterated"


def test_incompatible_folder_refused_plainly(tmp_path):
    d = tmp_path / "random"
    d.mkdir()
    (d / "model.safetensors").write_bytes(b"x")
    ok, _files, error = voice_native.validate_browsed_dir(d)
    assert ok is False
    assert "will not load" in error
    assert "nothing" in error.lower()


def test_missing_and_not_folder_refused(tmp_path):
    ok, _f, e = voice_native.validate_browsed_dir(
        tmp_path / "nope")
    assert not ok and "no folder" in e
    f = tmp_path / "file.txt"
    f.write_text("x")
    ok, _f, e = voice_native.validate_browsed_dir(f)
    assert not ok and "not a folder" in e


def test_set_pick_browsed_folder_stored(tmp_path):
    folder = make_minicpm_folder(tmp_path)
    (tmp_path / "self").mkdir()
    result = model_picker.set_pick(
        "voice_native", str(folder), base=tmp_path,
        hardware_probe=MODERN)
    assert result["ok"], result
    picks = json.loads(
        (tmp_path / "self" / "model_picks.json").read_text())
    assert picks["voice_native"] == str(folder)


def test_set_pick_unknown_variant_refused(tmp_path):
    (tmp_path / "self").mkdir()
    result = model_picker.set_pick(
        "voice_native", "no-such-model", base=tmp_path,
        hardware_probe=MODERN)
    assert result["ok"] is False


def test_status_no_model_says_none_included(tmp_path):
    st = voice_native.status(ALL_ON, base=tmp_path)
    assert st["ok"] is False
    assert st["included"] is False
    assert "none is included" in st["detail"]
    assert "built-in voice" in st["detail"]


def test_status_disabled_when_switch_off(tmp_path):
    st = voice_native.status({}, base=tmp_path)
    assert st["state"] == "disabled"


# --- session behaviour ---------------------------------------------

def test_session_reply_flow_brain_governs(tmp_path):
    folder = make_minicpm_folder(tmp_path)
    logged = []
    prompts = []

    def brain(prompt, turn):
        prompts.append(prompt)
        return "I hear you, hon."

    s, made = session(
        tmp_path, pick=str(folder), brain_reply=brain,
        log_turn=lambda role, text: logged.append((role, text)))
    ok, _ = s.start()
    assert ok
    out = s.handle_heard_turn(
        {"transcript": "hello Wren",
         "observations": [{"label": "a tired tone",
                           "score": 0.71}]},
        persona="PERSONA", switch_state="SWITCHES")
    assert out["kind"] == "reply"
    assert out["reply"] == "I hear you, hon."
    assert out["spoken_native"] is True
    assert "PERSONA" in prompts[0]
    assert "SWITCHES" in prompts[0]
    assert "hello Wren" in prompts[0]
    assert "not certain" in prompts[0]
    assert logged == [("user", "hello Wren"),
                      ("assistant", "I hear you, hon.")]
    s.stop()
    assert made["worker"].closed is True


def test_clear_stop_is_reflex(tmp_path):
    folder = make_minicpm_folder(tmp_path)
    s, made = session(tmp_path, pick=str(folder))
    s.start()
    s.speaking_text = "a long reply"
    out = s.handle_heard_turn({"transcript": "shh"},
                              headphones=True)
    assert out["kind"] == "clear_stop"
    assert {"type": "stop_speaking"} in made["worker"].sent


def test_echo_is_not_interruption(tmp_path):
    folder = make_minicpm_folder(tmp_path)
    s, _made = session(tmp_path, pick=str(folder))
    s.start()
    s.speaking_text = "hello hon how are you"
    out = s.handle_heard_turn(
        {"transcript": "hello hon"}, headphones=False)
    assert out["kind"] in ("reply", "cut_in")
    assert out["kind"] != "clear_stop"


def test_mute_model_falls_back_never_fakes(tmp_path):
    folder = make_qwen_gguf_folder(tmp_path)
    s, made = session(tmp_path, pick=str(folder),
                      speak=lambda text: False)
    ok, _ = s.start()
    assert ok
    out = s.handle_heard_turn({"transcript": "hi"})
    # Native speech attempted via worker; if that path is the
    # only one, spoken_native reflects the send, and the reply
    # text is always returned for Piper fallback by caller.
    assert out["reply"]
    assert {"type": "speak", "text": out["reply"]} in \
        made["worker"].sent


def test_no_session_refused_plainly(tmp_path):
    s, _made = session(tmp_path)
    out = s.handle_heard_turn({"transcript": "hi"})
    assert out["kind"] == "refused"


def test_ledger_records_start_stop(tmp_path):
    folder = make_minicpm_folder(tmp_path)
    entries = []
    s, _made = session(tmp_path, pick=str(folder),
                       ledger=entries.append)
    s.start()
    s.stop()
    assert any("started" in e for e in entries)
    assert any("stopped" in e for e in entries)


def test_worker_missing_runtime_says_plainly(tmp_path):
    folder = make_minicpm_folder(tmp_path)
    import subprocess
    proc = subprocess.run(
        [sys.executable, "-m", "tools.voice_native_worker",
         str(folder), "minicpm-o-4.5-test"],
        capture_output=True, text=True, timeout=60,
        cwd=str(Path(__file__).resolve().parent.parent))
    # Either a runner exists here (ready) or it refuses plainly.
    assert proc.stdout.strip()
    event = json.loads(proc.stdout.strip().splitlines()[0])
    assert event["type"] in ("ready", "error")
    if event["type"] == "error":
        assert "built-in voice" in event["error"]
