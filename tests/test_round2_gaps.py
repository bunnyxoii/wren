"""Round 2 real-gap fixes: prompt suppression, voice thread,
Master/corrupt/string switches, body stop + NaN/inf +
presence expiry, reasoned word boundaries, recent-block
newest turns. Tmp/stub only — no brain, no hardware."""

import copy
import json
import math
import sys
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from tools import body_action as ba  # noqa: E402
from tools import body_link as bl  # noqa: E402
from tools import body_profile as bp  # noqa: E402
from tools import body_safety as bs  # noqa: E402
from tools import brain  # noqa: E402
from tools import capabilities as capmod  # noqa: E402
from tools import history_search as hs  # noqa: E402
from tools import persona  # noqa: E402
from tools import reasoned  # noqa: E402
from tools import runner  # noqa: E402
from tools import switches as swmod  # noqa: E402
from tools import voice as voicemod  # noqa: E402

PROFILE = {
    "name": "testbody",
    "limbs": [{"name": "arm", "joints": [
        {"name": "elbow", "servo_id": 1, "min_deg": -90,
         "max_deg": 90, "home_deg": 0, "max_speed_deg_s": 30}]}],
    "safety": {"max_tool_speed_mm_s": 100, "max_grip_force_n": 10,
               "max_joint_step_deg": 90, "max_tilt_deg": 20,
               "human_must_be_present": True},
    "home": {"arm_deg": [0]},
}


@pytest.fixture(autouse=True)
def _reset_body_state():
    bs.set_human_present(False)
    if bs.is_estop_latched():
        bs.set_human_present(True)
        bs.clear_estop()
        bs.set_human_present(False)
    yield
    if bs.is_estop_latched():
        bs.set_human_present(True)
        bs.clear_estop()
    bs.set_human_present(False)
    ba.clear_attached()


# --- 1: system prompt / persona / capabilities -------------------------

def test_system_prompt_does_not_suppress():
    p = runner.SYSTEM_PROMPT
    low = p.lower()
    assert "briefly" not in low
    assert "genderless" not in low
    assert "helper" not in low or "never a helper" in low
    assert "no gender and all genders" in low
    assert "as fully as needed" in low
    assert "friend/companion first" in low
    # First-person rule survives.
    assert "first person" in low


def test_persona_kernel_no_stale_genderless_or_owner_name():
    kernel = persona.build_prompt(
        self_gender={"feeling": None, "identifies": "unset"})
    assert "You are genderless." not in kernel
    assert "no gender and all genders at once" in kernel
    # No owner name baked in for other owners.
    assert "Bunny" not in kernel
    assert "person you live with first" in kernel


def test_capabilities_real_companion_switch_gated():
    for text in (persona.CAPABILITIES, capmod.NEVER_DO,
                 capmod.capabilities_answer(
                     {"master": True, "unattended": False})):
        low = text.lower()
        assert "never send" not in low
        assert "never buy" not in low
        assert "things i never do" not in low
        assert "you draft" not in low
        assert "i draft" not in low
    assert "real companion" in persona.CAPABILITIES
    assert "switch" in persona.CAPABILITIES
    assert "ledger" in persona.CAPABILITIES
    assert "any job may do those without asking" in capmod.NEVER_DO


def test_learned_voice_not_truncated_to_three(tmp_path):
    path = tmp_path / "selfvoice.json"
    lines = ["voice line %d" % i for i in range(8)]
    path.write_text(json.dumps({"voice": lines[0],
                                "lines": lines[1:]}),
                    encoding="utf-8")
    kernel = persona.build_prompt(
        selfvoice_path=path,
        self_gender={"feeling": None, "identifies": "unset"})
    for line in lines:
        assert line in kernel


# --- 2: voice thread ----------------------------------------------------

def _chat_log(tmp_path):
    path = tmp_path / "chat.jsonl"
    rows = [
        {"date": "2026-12-19", "time": "10:00",
         "speaker": "owner",
         "text": "the shed roof will be green, remember that"},
        {"date": "2026-12-19", "time": "10:01",
         "speaker": "helper", "text": "Green shed roof, noted."},
        {"date": "2026-12-19", "time": "10:02",
         "speaker": "owner", "text": "and the door stays wooden"},
    ]
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n",
                    encoding="utf-8")
    return path


def _patch_recall(monkeypatch):
    from tools import vector_search as vs
    from tools import voice_notes as vn
    monkeypatch.setattr(
        vs, "talk_recall",
        lambda store, query, top_k=5, people=None: [
            {"row": {"text": "the shed roof is green",
                     "valid_from": "2026-12-19",
                     "kind": "fact", "source": "chat"}}])
    monkeypatch.setattr(vn, "notes_for_reply",
                        lambda store, text: [])


def test_voice_thread_gets_memory_recent_history(
        tmp_path, monkeypatch):
    _patch_recall(monkeypatch)
    out = voicemod.prompt_with_thread(
        "what colour did we pick for the shed roof?",
        switches={"memory_recall": True},
        chat_log_path=_chat_log(tmp_path),
        store={}, people={"people": {}})
    assert "Things I remember" in out
    assert "shed roof is green" in out
    assert "Recent conversation" in out
    assert "door stays wooden" in out
    assert out.rstrip().endswith(
        "what colour did we pick for the shed roof?")


def test_voice_thread_respects_recall_switch(tmp_path,
                                              monkeypatch):
    _patch_recall(monkeypatch)
    for switches in ({"memory_recall": False},
                     {"memory_recall": "false"},
                     {"memory_recall": "off"}):
        out = voicemod.prompt_with_thread(
            "what about the shed roof?",
            switches=switches,
            chat_log_path=_chat_log(tmp_path),
            store={}, people={"people": {}})
        assert out == "what about the shed roof?"


def test_room_prompt_query_extracted_for_recall(
        tmp_path, monkeypatch):
    _patch_recall(monkeypatch)
    prompt = ('Live room talk: the owner said "what colour '
              'is the shed roof?". Meant for Wren: yes.')
    assert voicemod._thread_query(prompt) == \
        "what colour is the shed roof?"
    out = voicemod.prompt_with_thread(
        prompt, switches={"memory_recall": True},
        chat_log_path=_chat_log(tmp_path),
        store={}, people={"people": {}})
    assert "Recent conversation" in out
    assert "Things I remember" in out


def test_brain_reply_prompt_carries_thread(tmp_path,
                                           monkeypatch):
    _patch_recall(monkeypatch)
    seen = {}
    monkeypatch.setattr(
        brain, "generate",
        lambda task, prompt, **kw: seen.update(prompt=prompt)
        or {"ok": True, "text": "Green."})
    monkeypatch.setattr(voicemod, "BASE", tmp_path)
    (tmp_path / "runs").mkdir()
    log = _chat_log(tmp_path / "runs")
    log.rename(tmp_path / "runs" / "chat.jsonl")
    monkeypatch.setattr(voicemod, "_recall_switches",
                        lambda: {"memory_recall": True})
    assert voicemod._brain_reply(
        "what colour is the shed roof?") == "Green."
    assert "Recent conversation" in seen["prompt"]
    assert "Things I remember" in seen["prompt"]


# --- 3: Master / corrupt / string switches ------------------------------

def test_switch_on_parses_strings():
    assert swmod.switch_on("false") is False
    assert swmod.switch_on("off") is False
    assert swmod.switch_on("no") is False
    assert swmod.switch_on("0") is False
    assert swmod.switch_on("true") is True
    assert swmod.switch_on("on") is True
    assert swmod.switch_on(True) is True
    assert swmod.switch_on(False) is False
    assert swmod.switch_on(None) is False
    assert swmod.switch_on(float("nan")) is False
    assert swmod.eyes_free_active({"eyes_free": "false"}) is False
    assert swmod.realtime_active(
        {"vision_mode": "realtime", "master": "false",
         "vision_builtin": True}) is False


def test_switch_block_string_false_and_corrupt(tmp_path):
    path = tmp_path / "switches.json"
    path.write_text('{"master": "false"}', encoding="utf-8")
    assert "Master switch is OFF" in brain.switch_block(path)
    path.write_text('{"master": "true"}', encoding="utf-8")
    assert brain.switch_block(path) is None
    path.write_text('{"master": true', encoding="utf-8")
    assert "damaged" in brain.switch_block(path)
    path.write_text('[1, 2]', encoding="utf-8")
    assert "damaged" in brain.switch_block(path)
    path.write_text('', encoding="utf-8")
    assert brain.switch_block(path) is not None
    path.write_text('{}', encoding="utf-8")
    assert brain.switch_block(path) is not None
    # Missing file: standalone library, no block.
    assert brain.switch_block(tmp_path / "nope.json") is None


def test_generate_stream_master_blocks(tmp_path, monkeypatch):
    (tmp_path / "self").mkdir()
    (tmp_path / "self" / "switches.json").write_text(
        '{"master": false}', encoding="utf-8")
    monkeypatch.setattr(brain, "BASE", tmp_path)
    spoken = []
    out = brain.generate_stream(
        "chat", "hello", lambda s, j: spoken.append(s))
    assert out["ok"] is False
    assert "Master switch is OFF" in out["error"]
    assert spoken == []


def test_multimodel_corrupt_and_string_false(tmp_path):
    path = tmp_path / "switches.json"
    path.write_text('{"multimodel": "false"}', encoding="utf-8")
    assert brain.multimodel_enabled(path) is False
    path.write_text('not json', encoding="utf-8")
    assert brain.multimodel_enabled(path) is False
    assert brain.multimodel_enabled(tmp_path / "nope.json") is True


# --- 4: body stop / NaN-inf / presence ----------------------------------

class _Link:
    def __init__(self):
        self.sent = []

    def send_command(self, cmd):
        self.sent.append(dict(cmd))
        return {"ok": True, "reason": "sent", "command": cmd}


def test_body_stop_always_allowed_door():
    link = _Link()
    # Non-owner, Master off, body_control off: stop still runs.
    out = ba.execute(
        "stop",
        switches={"master": False, "body_control": False},
        link=link, profile=PROFILE, speaker_is_owner=False)
    assert out["ok"] and link.sent == [{"kind": "stop"}]
    # No link at all: plainly nothing to stop, still ok.
    out = ba.execute("stop", switches={}, link=None,
                     profile=None, speaker_is_owner=False)
    assert out["ok"]
    # Movement gates unchanged.
    out = ba.execute("home", switches={"master": False,
                                       "body_control": True},
                     link=_Link(), profile=PROFILE)
    assert not out["ok"]


def test_body_stop_estop_and_heartbeat():
    bs.estop()
    assert bs.is_estop_latched()
    cmd, reason = bs.enforce_limits(PROFILE, {"kind": "stop"})
    assert reason is None and cmd == {"kind": "stop"}
    cmd, reason = bs.enforce_limits(
        PROFILE, {"kind": "joint", "joint": "elbow",
                  "target_deg": 10})
    assert cmd is None and "e-stop" in reason
    # Link layer: stop with e-stop latched / not attached.
    link = bl.BodyLink(switches={"master": True,
                                 "body_control": True})
    out = link.send_command({"kind": "stop"})
    assert out["ok"] and out["command"] == {"kind": "stop"}


def test_body_nan_inf_rejected():
    for bad in (float("nan"), float("inf"), float("-inf")):
        cmd, reason = bs.enforce_limits(
            PROFILE, {"kind": "joint", "joint": "elbow",
                      "target_deg": bad})
        assert cmd is None and reason
        cmd, reason = bs.enforce_limits(
            PROFILE, {"kind": "grip", "force_n": bad})
        assert cmd is None
        profile = copy.deepcopy(PROFILE)
        profile["safety"]["max_grip_force_n"] = bad
        cmd, reason = bs.enforce_limits(
            profile, {"kind": "grip", "force_n": 1})
        assert cmd is None and "not a real number" in reason
        profile = copy.deepcopy(bp.KNOWN_BODIES["xlerobot"])
        profile["safety"]["max_tool_speed_mm_s"] = bad
        assert bp.validate_profile(profile)
    # Learning caps fall back to safe defaults, never NaN.
    caps = bs.learning_caps(
        {"safety": {"max_tool_speed_mm_s": float("nan")}})
    assert math.isfinite(caps["max_tool_speed_mm_s"])


def test_human_presence_expires():
    bs.set_human_present(True, ttl_seconds=60, _now=1000.0)
    assert bs.human_present_gate(_now=1030.0) is True
    assert bs.human_present_gate(_now=1061.0) is False
    # Expired stays closed until re-confirmed.
    assert bs.human_present_gate(_now=1030.0) is False
    bs.set_human_present(True, _now=2000.0)
    assert bs.human_present_gate(_now=2001.0) is True
    bs.set_human_present(False)
    assert bs.human_present_gate(_now=2001.0) is False


# --- 5: reasoned word boundary ------------------------------------------

def test_must_mention_word_boundary_not_substring():
    assert not reasoned.carries_facts(
        "I can offer that instead", ("off",))
    assert not reasoned.carries_facts(
        "my eyes are open", ("yes",))
    assert not reasoned.carries_facts(
        "the address is saved", ("add",))
    assert reasoned.carries_facts(
        "Screen watch is off right now", ("screen watch", "off"))
    assert reasoned.carries_facts(
        "watch your screen, it is OFF", ("screen watch", "off"))
    assert reasoned.carries_facts(
        "music generation runs 30 seconds",
        ("music generation", "30 seconds"))


# --- 6: recent block newest turns ---------------------------------------

def test_recent_block_newest_not_crowded_out(tmp_path):
    path = tmp_path / "chat.jsonl"
    rows = []
    for i in range(5):
        rows.append({"date": "2026-12-19", "speaker": "owner",
                     "text": ("old turn %d " % i) + "x" * 290})
    rows.append({"date": "2026-12-19", "speaker": "helper",
                 "text": "newest reply here"})
    rows.append({"date": "2026-12-19", "speaker": "owner",
                 "text": "newest question here"})
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n",
                    encoding="utf-8")
    block = hs.recent_turns_block(path, max_chars=900)
    assert "newest question here" in block
    assert "newest reply here" in block
    # Rendered oldest-first among the picked turns.
    assert block.index("newest reply") < \
        block.index("newest question")


def test_recent_block_guest_current_excluded_and_named(tmp_path):
    path = tmp_path / "chat.jsonl"
    rows = [
        {"date": "2026-12-19", "speaker": "Violet",
         "text": "the poster is purple"},
        {"date": "2026-12-19", "speaker": "Violet",
         "text": "what colour is the poster?"},
    ]
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n",
                    encoding="utf-8")
    block = hs.recent_turns_block(
        path, current_text="what colour is the poster?")
    assert "Violet said: the poster is purple" in block
    assert "what colour is the poster?" not in block
