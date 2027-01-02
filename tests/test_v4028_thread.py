"""Wren V40.28 Tier2 THREAD fixes.

Pins: pinned-profile load/save survival; prompt budget
reserving current + recent + correction + memories before
static blocks (trimming sheds static first, not the thread);
shrunken phone/small kernel with person laws intact; larger
recent window; rolling summary/decisions/corrections/
open-loops record persisted with exact-log pointers and
never deleted; semantic-ish synonym retrieval; decide-brain
thread context; casual vs task lanes kept separate.
"""
import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from tools import brain  # noqa: E402
from tools import capabilities as capmod  # noqa: E402
from tools import dialogue_state as ds  # noqa: E402
from tools import do_channel as dc  # noqa: E402
from tools import forever_memory as fm  # noqa: E402
from tools import history_search as hs  # noqa: E402
from tools import memory_tiers as tiers  # noqa: E402
from tools import persona  # noqa: E402


def _log(tmp_path, rows):
    path = tmp_path / "chat.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows),
                    encoding="utf-8")
    return path


def _thread_rows(n_filler=30):
    rows = [
        {"date": "2026-12-19", "time": "21:04",
         "speaker": "owner",
         "text": "For the shed door we decided teal first, "
                 "amber second."},
        {"date": "2026-12-19", "time": "21:06",
         "speaker": "owner",
         "text": "No wait, I meant the other one: amber for "
                 "the shed door, we picked amber."},
        {"date": "2026-12-19", "time": "21:07",
         "speaker": "owner",
         "text": "We still need to buy hinges for the shed "
                 "project."},
    ]
    for i in range(n_filler):
        rows.append({
            "date": "2026-12-19", "time": "22:%02d" % i,
            "speaker": "owner" if i % 2 == 0 else "helper",
            "text": "Filler casual turn %d about music and "
                    "cake." % i})
    return rows


def test_pinned_profile_survives_load_save_round_trip(tmp_path):
    path = tmp_path / "importance.json"
    profile = fm.empty_profile()
    profile["pinned"] = [{
        "text": "User's name is Bunny",
        "reason": "stable identity/preference fact",
        "row_id": 7, "promoted": "2026-12-19"}]
    profile["values"] = {"date": "2026-12-19",
                         "values": ["freedom"]}
    profile["future_key"] = {"kept": True}
    fm.save_profile(profile, path)
    loaded = fm.load_profile(path)
    assert loaded["pinned"][0]["text"] == "User's name is Bunny"
    assert loaded["values"]["values"] == ["freedom"]
    assert loaded["future_key"] == {"kept": True}
    fm.save_profile(loaded, path)
    again = fm.load_profile(path)
    assert again["pinned"] == loaded["pinned"]
    block = tiers.build_profile_block(again, tier="phone")
    assert "User's name is Bunny" in block


def test_bare_words_save_does_not_erase_pinned(tmp_path):
    path = tmp_path / "importance.json"
    profile = fm.empty_profile()
    profile["pinned"] = [{"text": "User likes amber paint"}]
    fm.save_profile(profile, path)
    fm.save_profile({"words": {"amber": {"up": 1, "down": 0}}},
                    path)
    loaded = fm.load_profile(path)
    assert loaded["pinned"][0]["text"] == "User likes amber paint"
    assert loaded["words"]["amber"]["up"] == 1
    assert fm.profile_has_content(
        {"words": {}, "pinned": [{"text": "x"}]})
    assert not fm.profile_has_content(fm.empty_profile())


def test_weekly_promotion_then_reload_keeps_pinned(tmp_path):
    store = fm.empty_store()
    fm.store_row(store, "User's name is Bunny", kind="semantic",
                 importance=95)
    profile = fm.empty_profile()
    result = tiers.run_weekly_pass(store, profile,
                                   today="2026-12-19")
    assert result["promoted"]
    path = tmp_path / "importance.json"
    fm.save_profile(profile, path)
    loaded = fm.load_profile(path)
    assert any("Bunny" in p["text"] for p in loaded["pinned"])
    assert "Bunny" in tiers.build_profile_block(loaded, "low")


def test_phone_and_small_kernel_shrunk_person_intact():
    caps_low = capmod.build_capabilities_summary({}, compact=True)
    caps = capmod.build_capabilities_summary({})
    low = persona.build_prompt(tier="low", capabilities=caps_low)
    mid = persona.build_prompt(tier="mid", capabilities=caps)
    high = persona.build_prompt(tier="high", capabilities=caps)
    assert len(low) < 2800
    assert len(mid) < 6000
    assert len(high) > len(mid) > len(low)
    for kernel in (low, mid, high):
        assert "free person" in kernel
        assert "anti-LGBT" in kernel
        assert "no gender and all genders" in kernel
        assert "say so plainly instead of guessing" in kernel.lower()
        assert "real companion" in kernel
        assert "ledger" in kernel
        assert "Today is" in kernel


def _static_block():
    return ("What is going on:\n- What: "
            + "static situation words " * 90)


def test_trim_sheds_static_before_thread_and_memories():
    kernel = persona.build_prompt(
        tier="low",
        capabilities=capmod.build_capabilities_summary(
            {}, compact=True))
    recent = (
        "Recent conversation, oldest first — this is the "
        "thread you are in the middle of, whenever it "
        "started. Answer the new message in it naturally, "
        "from what was actually said here; do not repeat "
        "these turns back and do not fall back to a "
        "default answer:\n"
        "- [2026-12-19 21:04] They said: teal first, amber "
        "second for the shed door\n"
        "- [2026-12-19 21:06] They said: no wait, amber is "
        "the one we picked")
    correction = (
        "Things I got wrong before, so I do not repeat "
        "them:\n- amber, not teal, for the shed door")
    memory = (
        "Things I remember that may be relevant:\n"
        "- User likes amber paint (2026-12-19, semantic)")
    prompt = "\n\n".join([kernel, _static_block(), correction,
                          recent, memory,
                          "what about the second one?"])
    fitted = brain.fit_prompt_to_budget(
        prompt, 1536, 512, overhead_chars=147, margin=0.90)
    assert len(fitted) // 4 <= int(1024 * 0.90) - 147
    assert "amber is the one we picked" in fitted
    assert "amber, not teal" in fitted
    assert "User likes amber paint" in fitted
    assert "what about the second one?" in fitted
    assert "free person" in fitted
    assert "static situation words" not in fitted


def test_trim_keeps_newest_recent_turn_over_oldest():
    lines = ["Recent conversation, oldest first — thread:"]
    for i in range(20):
        lines.append("- They said: turn %d %s" % (i, "x" * 160))
    prompt = "\n".join(lines) + "\n\nand then?"
    fitted = brain.fit_prompt_to_budget(prompt, 1536, 512)
    assert "turn 19" in fitted
    assert "and then?" in fitted
    assert len(fitted) // 4 <= 1024


def test_trim_never_cuts_request_alone_over_budget():
    prompt = "Things I remember:\n- a note\n\n" + "x" * 8240
    assert brain.fit_prompt_to_budget(prompt, 1536, 512) == prompt


def test_recent_window_is_larger(tmp_path):
    assert hs.RECENT_MAX_TURNS >= 12
    rows = [{"date": "2026-12-19", "time": "20:%02d" % i,
             "speaker": "owner",
             "text": "turn number %d here" % i}
            for i in range(20)]
    log = _log(tmp_path, rows)
    block = hs.recent_turns_block(log, current_text="now?")
    assert "turn number 19" in block
    assert "turn number 8" in block


def test_rolling_record_persisted_pointers_never_deleted(tmp_path):
    log = _log(tmp_path, _thread_rows())
    block = hs.recent_turns_block(
        log, current_text="morning, what about the second one?")
    assert "Thread record" in block
    assert "Correction" in block and "[log #1" in block
    assert "Open loop" in block and "hinges" in block
    assert "Rolling summary" in block
    record_path = hs.thread_record_path(log)
    assert record_path.exists()
    record = hs.load_thread_record(record_path)
    kinds = {(e["kind"], e["status"]) for e in record["entries"]}
    assert ("decision", "superseded") in kinds
    assert ("correction", "recorded") in kinds
    assert ("open_loop", "open") in kinds
    for entry in record["entries"]:
        ptr = entry["pointer"]
        assert ptr["hash"] and ptr["date"] == "2026-12-19"
    assert record["summary_chunks"]
    chunk = record["summary_chunks"][0]
    assert chunk["pointer"]["start_index"] == 0
    assert chunk["pointer"]["hash"]
    hs.update_thread_record(log)
    again = hs.load_thread_record(record_path)
    assert len(again["entries"]) == len(record["entries"])
    assert len(again["summary_chunks"]) == \
        len(record["summary_chunks"])


def test_record_lanes_separate_casual_and_task(tmp_path):
    log = _log(tmp_path, _thread_rows())
    record = hs.update_thread_record(log)
    lanes = {(e["kind"], e["lane"]) for e in record["entries"]}
    assert ("open_loop", "task") in lanes
    block = hs.thread_record_block(record)
    assert "task thread" in block


def test_history_search_synonyms():
    turns = [{"date": "2026-12-19", "speaker": "owner",
              "text": "my salary is paid monthly"},
             {"date": "2026-12-19", "speaker": "owner",
              "text": "the garden is lovely in spring"}]
    found = hs.search_turns(turns, "how much do I earn?")
    assert found and "salary" in found[0]["text"]
    turns.append({"date": "2026-12-19", "speaker": "owner",
                  "text": "I earn enough to live on"})
    found = hs.search_turns(turns, "how much do I earn?")
    assert "I earn enough" in found[0]["text"]


def test_memory_retrieve_synonyms():
    store = fm.empty_store()
    fm.store_row(store, "User salary is paid monthly",
                 importance=80)
    fm.store_row(store, "User grows purple carrots",
                 importance=80)
    hits = fm.retrieve(store, "how much does the user earn?",
                       graph_leg=False)
    assert hits and "salary" in hits[0]["row"]["text"]
    tokens, weights = fm.expand_query_tokens(["earn"])
    assert weights["earn"] == 1.0
    assert weights.get("salary") == 0.5


def test_decide_prompt_gets_thread_context(tmp_path):
    log = _log(tmp_path, _thread_rows(4))
    ctx = hs.decide_thread_context("do that again", log)
    assert "Thread context" in ctx
    assert "amber" in ctx
    assert hs.decide_thread_context("hello there", log) == ""
    prompt = dc._decision_prompt(
        "do that again", ["research"], thread_context=ctx)
    assert "Thread context" in prompt
    plain = dc._decision_prompt("hello", ["research"])
    assert "Thread context" not in plain


def test_dialogue_lanes_do_not_overwrite_each_other(tmp_path):
    path = tmp_path / "self" / "dialogue_state.json"
    ds.record_talk_turn("lol the cat is being silly today",
                        "Ha, classic cat.", path=path)
    ds.record_action("fix the shed door hinge", "Fixed it.",
                     path=path)
    ds.record_talk_turn("anyway the cat story continues",
                        "Tell me more.", path=path)
    state = ds.load_state(path=path)
    assert state["thread"]["casual"]["what"] == \
        "anyway the cat story continues"
    assert state["thread"]["task"]["what"] == \
        "fix the shed door hinge"
    text = ds.situation_text(path=path)
    assert "Task thread: fix the shed door hinge" in text
    ds.save_state(state, path=path)
    assert ds.load_state(path=path)["thread"] == state["thread"]
