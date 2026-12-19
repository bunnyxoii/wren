"""Unified thinking architecture (V40.7 Slice 3, item H).

ReAct loop + Mem0-style memory + hybrid retrieval, built as
ONE system. The brain and the tools are both stubbed here —
what is proven is the LOOP (Thought -> Action -> Observation
-> Final, step cap, executor validation, confirmation for
destructive actions), the MEMORY decisions (ADD / UPDATE /
DELETE / NOOP, supersede never delete), and RETRIEVAL (the
right fact in the top few).
"""

import json
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from tools import forever_memory as fm
from tools import memory_extract as mx
from tools import thinker_memory as tmem
from tools import thinking

NOW = time.time()


def _store_with(rows):
    """A store holding the given fact texts as live rows."""
    store = fm.empty_store()
    for text in rows:
        fm.store_row(store, text, kind="semantic", importance=60,
                     confidence=70, source="test",
                     topic=" ".join(text.lower().split()[:4]))
    return store


def _scripted_brain(replies):
    """A brain that returns the given replies in order, then
    keeps returning the last one. Each reply is a dict (made
    JSON) or a plain string."""
    state = {"i": 0}

    def _gen(prompt):
        i = min(state["i"], len(replies) - 1)
        state["i"] += 1
        reply = replies[i]
        if isinstance(reply, dict):
            return {"ok": True, "text": json.dumps(reply)}
        return {"ok": True, "text": reply}

    _gen.calls = state
    return _gen


def _ctx(tmp_path, store=None):
    return {"base": str(tmp_path), "store": store,
            "store_path": str(tmp_path / "self" / "memories.json"),
            "tasks_path": str(tmp_path / "desktop" / "tasks.md")}


# --- The ReAct loop -------------------------------------------------------


def test_loop_runs_thought_action_observation_final(tmp_path):
    """Thought -> one Action -> Observation -> Final, on a
    stubbed brain and the real search_memory tool."""
    store = _store_with(["User likes espresso."])
    brain = _scripted_brain([
        {"thought": "I need to check what they like.",
         "action": {"tool": "search_memory",
                    "args": {"query": "espresso"}}},
        {"thought": "Memory says espresso, so that is the answer.",
         "action": {"tool": "final",
                    "args": {"answer": "Espresso, from memory."}}},
    ])
    result = thinking.run_react(
        "What do they like to drink?", brain,
        ctx=_ctx(tmp_path, store), store=store)
    assert result["ok"] is True
    assert result["stopped"] is None
    assert "Espresso" in result["answer"]
    assert len(result["steps"]) == 1
    step = result["steps"][0]
    assert step["tool"] == "search_memory"
    assert step["ok"] is True
    assert "espresso" in step["observation"].lower()


def test_no_step_cap_same_failing_call_is_stuck(tmp_path):
    """No cap (Bunny, Dec 14): a brain repeating the same
    FAILING call is genuinely stuck, not capped — the repeat
    is never executed again, it is nudged once, and a further
    repeat summarises plainly instead of looping forever."""
    brain = _scripted_brain([
        {"thought": "Still looking.",
         "action": {"tool": "read_file",
                    "args": {"path": "nope.txt"}}},
    ])
    result = thinking.run_react(
        "Read nope.txt.", brain,
        ctx=_ctx(tmp_path), max_steps=3)
    assert result["ok"] is False
    assert result["stopped"] == "stuck"
    # Executed once, nudged once, then stopped — the failing
    # call itself only ever ran the first time.
    assert len(result["steps"]) == 3
    assert result["steps"][0].get("duplicate") is None
    assert result["steps"][1]["duplicate"] is True
    assert "Already tried" in result["steps"][1]["observation"]
    assert "came back with the same result" in result["answer"]


def test_repeated_successful_call_runs_once_and_finishes_done(
        tmp_path):
    """Dec 19 GPU test: the real 8B brain repeated an identical
    successful call and it was executed again (a duplicate
    calendar event) before the loop called itself stuck. A
    duplicate is now never re-executed: the brain is told it
    is already done, and if it repeats again anyway the loop
    finishes ok with a plain done summary."""
    brain = _scripted_brain([
        {"thought": "Add the task.",
         "action": {"tool": "create_task",
                    "args": {"text": "Call mum"}}},
    ])
    result = thinking.run_react(
        "Add 'Call mum' to my tasks.", brain,
        ctx=_ctx(tmp_path))
    assert result["ok"] is True
    assert result["stopped"] is None
    assert result["answer"].startswith("Done")
    assert "Stopped partway" not in result["answer"]
    # The side effect landed exactly once.
    text = (tmp_path / "desktop" / "tasks.md").read_text(
        encoding="utf-8")
    assert text.count("Call mum") == 1
    executed = [s for s in result["steps"]
                if not s.get("duplicate")]
    assert len(executed) == 1
    assert "Already done" in result["steps"][1]["observation"]


def test_repeated_calendar_event_is_not_created_twice(tmp_path):
    """The exact GPU-test shape: create_calendar_event, the
    same call again, then final after the nudge — one event,
    and the brain's own final answer is what comes back."""
    event = {"thought": "Put lunch on the calendar.",
             "action": {"tool": "create_calendar_event",
                        "args": {"summary": "Lunch with Violet",
                                 "start": "2026-12-20 12:00"}}}
    brain = _scripted_brain([
        event, dict(event),
        {"thought": "Already done, so finish.",
         "action": {"tool": "final",
                    "args": {"answer": "Lunch is on the "
                                       "calendar."}}},
    ])
    result = thinking.run_react(
        "Put lunch with Violet on the calendar.", brain,
        ctx=_ctx(tmp_path))
    assert result["ok"] is True
    assert result["stopped"] is None
    assert result["answer"] == "Lunch is on the calendar."
    from tools import home as _home
    events = _home.list_events(
        str(tmp_path / "self" / "calendar" / "events.json"))
    assert len(events) == 1
    assert events[0]["summary"] == "Lunch with Violet"


def test_invalid_tool_call_is_rejected_and_returned_as_observation(
        tmp_path):
    """An invented tool is rejected by the executor and comes
    back as an Observation the model can repair from — it is
    never run."""
    store = _store_with(["User likes espresso."])
    brain = _scripted_brain([
        {"thought": "I will delete the file.",
         "action": {"tool": "delete_file",
                    "args": {"path": "notes.txt"}}},
        {"thought": "That tool does not exist; search memory.",
         "action": {"tool": "search_memory",
                    "args": {"query": "coffee"}}},
        {"thought": "Memory says espresso.",
         "action": {"tool": "final",
                    "args": {"answer": "Espresso."}}},
    ])
    result = thinking.run_react(
        "What coffee do they like?", brain,
        ctx=_ctx(tmp_path, store), store=store)
    assert result["ok"] is True
    assert "Espresso" in result["answer"]
    first = result["steps"][0]
    assert first["tool"] == "delete_file"
    assert first["ok"] is False
    assert "no tool called" in first["observation"]


def test_bad_arguments_are_rejected_by_the_executor(tmp_path):
    """A call with a missing required argument, a mistyped
    argument, or an unknown argument is a typed error —
    never a run."""
    ctx = _ctx(tmp_path)
    missing = thinking.execute_tool("read_file", {}, ctx)
    assert missing["ok"] is False
    assert "missing" in missing["error"]
    mistyped = thinking.execute_tool(
        "read_file", {"path": 42}, ctx)
    assert mistyped["ok"] is False
    assert "must be str" in mistyped["error"]
    unknown_arg = thinking.execute_tool(
        "read_file", {"path": "notes.txt", "surprise": 1}, ctx)
    assert unknown_arg["ok"] is False
    assert "unknown argument" in unknown_arg["error"]


def test_destructive_action_is_not_executed_without_confirmation(
        tmp_path):
    """write_file without a confirmation is NOT executed — the
    file is never created, and the loop stops to ask instead
    of running it again."""
    target = tmp_path / "notes.txt"
    brain = _scripted_brain([
        {"thought": "I will write the note.",
         "action": {"tool": "write_file",
                    "args": {"path": "notes.txt",
                             "content": "hello"}}},
        {"thought": "It needs a yes, so I will ask.",
         "action": {"tool": "final",
                    "args": {"answer": "Should I write that note?"}}},
    ])
    result = thinking.run_react(
        "Write a note saying hello.", brain,
        ctx=_ctx(tmp_path), max_steps=4)
    assert not target.exists(), "the file must not be written"
    assert result["stopped"] in (None, "confirmation")
    first = result["steps"][0]
    assert first["tool"] == "write_file"
    assert first["ok"] is False
    assert "confirmation" in first["observation"]


def test_destructive_action_runs_with_confirmation(tmp_path):
    """The same write WITH a confirmation runs — the
    confirmation path is the gate, not a ban."""
    target = tmp_path / "notes.txt"
    brain = _scripted_brain([
        {"thought": "I will write the note.",
         "action": {"tool": "write_file",
                    "args": {"path": "notes.txt",
                             "content": "hello"}}},
        {"thought": "Written.",
         "action": {"tool": "final",
                    "args": {"answer": "Done — note written."}}},
    ])
    result = thinking.run_react(
        "Write a note saying hello.", brain,
        ctx=_ctx(tmp_path),
        confirm_fn=lambda tool, args: True,
        max_steps=4)
    assert result["ok"] is True
    assert target.exists()
    assert target.read_text(encoding="utf-8") == "hello"


def test_path_outside_the_allowlist_is_rejected(tmp_path):
    """A read outside the tree, a self/ record, or a secret
    is a typed error, never a run."""
    ctx = _ctx(tmp_path)
    assert thinking.execute_tool(
        "read_file", {"path": "../outside.txt"}, ctx)["ok"] is False
    assert thinking.execute_tool(
        "read_file", {"path": "self/memories.json"},
        ctx)["ok"] is False
    assert thinking.execute_tool(
        "write_file", {"path": "self/x.txt", "content": "x"},
        ctx)["ok"] is False


# --- Mem0-style memory -----------------------------------------------------


def test_mem0_add_new_fact():
    """A fact with nothing like it stored is an ADD."""
    store = _store_with(["User likes espresso."])
    decision = mx.decide_fact(
        {"fact": "User's birthday is March 3", "kind": "date"},
        store)
    assert decision["decision"] == "ADD"
    row = mx.apply_decision(decision, store, date="2026-12-06")
    assert row is not None
    assert row["text"] == "User's birthday is March 3"
    assert row["valid_from"] == "2026-12-06"
    assert row["valid_to"] is None


def test_mem0_noop_when_already_stored():
    """The same fact, already stored, is a NOOP — no duplicate
    row."""
    store = _store_with(["User likes espresso."])
    before = len(fm.live_rows(store))
    decision = mx.decide_fact(
        {"fact": "User likes espresso.", "kind": "like"}, store)
    assert decision["decision"] == "NOOP"
    assert mx.apply_decision(decision, store) is None
    assert len(fm.live_rows(store)) == before


def test_mem0_update_supersedes_instead_of_deleting():
    """A new favourite supersedes the old one — the old row
    stays in the store with status "superseded" and a
    valid_to, never rewritten and never deleted."""
    store = _store_with(["User's favourite colour is blue."])
    old = fm.live_rows(store)[0]
    decision = mx.decide_fact(
        {"fact": "User's favourite colour is green.",
         "kind": "like"},
        store)
    assert decision["decision"] == "UPDATE"
    assert decision["old"]["id"] == old["id"]
    new_row = mx.apply_decision(decision, store, date="2026-12-06")
    assert new_row is not None
    assert new_row["text"] == "User's favourite colour is green."
    assert old["status"] == "superseded"
    assert old["valid_to"] == "2026-12-06"
    assert old["superseded_by"] == new_row["id"]
    assert len(fm.live_rows(store)) == 1
    assert fm.live_rows(store)[0]["id"] == new_row["id"]


def test_mem0_preference_update_supersedes():
    """A new preference over the same choice supersedes the
    old preference row."""
    store = fm.empty_store()
    fm.store_row(store, "User prefers: coffee over tea",
                 kind="semantic", importance=60, confidence=70,
                 source="test", topic="coffee",
                 polarity="prefer", preferred="coffee",
                 dispreferred="tea")
    old = fm.live_rows(store)[0]
    decision = mx.decide_fact(
        {"fact": "User prefers: tea over coffee",
         "kind": "preference"},
        store)
    assert decision["decision"] == "UPDATE"
    new_row = mx.apply_decision(decision, store, date="2026-12-06")
    assert new_row is not None
    assert old["status"] == "superseded"
    prefs = fm.get_preferences(store)
    assert len(prefs) == 1
    assert "tea over coffee" in prefs[0]["text"]


def test_mem0_delete_supersedes_instead_of_deleting():
    """Taking a fact back supersedes it — the row stays,
    marked superseded, and nothing new is stored."""
    store = _store_with(["User likes espresso."])
    old = fm.live_rows(store)[0]
    decision = mx.decide_fact(
        {"fact": "User likes espresso.", "kind": "like"}, store,
        turn="I don't like espresso any more.")
    assert decision["decision"] == "DELETE"
    out = mx.apply_decision(decision, store, date="2026-12-06")
    assert out is not None
    assert old["status"] == "superseded"
    assert old["valid_to"] == "2026-12-06"
    assert fm.live_rows(store) == []


def test_mem0_process_turn_gate_skips_chit_chat():
    """Chit-chat costs nothing: the gate stops it before any
    extraction, so no rows are written."""
    store = fm.empty_store()
    assert mx.process_turn("hello there, how are you?", store) == []
    assert fm.live_rows(store) == []


def test_mem0_process_turn_end_to_end():
    """A durable turn, end to end: gate -> extract -> decide
    -> store, with the source turn on the row."""
    store = fm.empty_store()
    decisions = mx.process_turn(
        "I prefer coffee over tea. My birthday is March 3.",
        store, date="2026-12-06")
    kinds = {d["decision"] for d in decisions}
    assert kinds == {"ADD"}
    texts = [r["text"] for r in fm.live_rows(store)]
    assert "User prefers: coffee over tea" in texts
    assert "User's birthday is March 3" in texts
    row = [r for r in fm.live_rows(store)
           if "birthday" in r["text"]][0]
    assert row["source"] == "memory extraction"


def test_mem0_brain_extraction_path():
    """With a brain, extraction is the brain's JSON — the
    same decisions run on what it returns."""
    store = fm.empty_store()

    def _brain(prompt):
        return {"ok": True, "text":
                '[{"fact": "User likes espresso", '
                '"kind": "like"}]'}

    facts = mx.extract_facts("I really like espresso.", _brain)
    assert facts == [{"fact": "User likes espresso",
                      "kind": "like"}]
    decisions = mx.process_turn("I really like espresso.", store,
                                generate_fn=_brain,
                                date="2026-12-06")
    assert [d["decision"] for d in decisions] == ["ADD"]


# --- Hybrid retrieval ------------------------------------------------------


def test_hybrid_retrieval_returns_the_right_fact_in_the_top_few():
    """A hand-made query set: the right fact is in the top few
    for each question — keyword matches, and a stemmed match
    the plain word-overlap leg cannot see."""
    store = _store_with([
        "User likes espresso.",
        "User's favourite colour is blue.",
        "Violet is the owner's girlfriend.",
        "The garden needs watering every day.",
        "User prefers: coffee over tea.",
    ])
    cases = [
        ("what coffee do they like", "espresso"),
        ("favourite colour", "blue"),
        ("who is Violet", "girlfriend"),
        ("garden watering", "watering"),
        ("coffee or tea", "coffee over tea"),
    ]
    for query, want in cases:
        hits = thinking.retrieve(query, store=store, top_k=5)
        assert hits, query
        assert want in hits[0]["text"].lower() \
            or any(want in h["text"].lower() for h in hits), query
        for hit in hits:
            assert hit["source"]  # every hit carries its source
            assert "text" in hit and "date" in hit


def test_hybrid_retrieval_returns_source_and_date():
    store = _store_with(["User likes espresso."])
    hits = thinking.retrieve("espresso", store=store, top_k=3)
    assert hits
    hit = hits[0]
    assert hit["source"] == "memory"
    assert hit["kind"] in ("fact", "semantic")
    assert "espresso" in hit["text"].lower()


def test_hybrid_retrieval_empty_query_is_empty():
    store = _store_with(["User likes espresso."])
    assert thinking.retrieve("", store=store) == []
    assert thinking.retrieve("   ", store=store) == []


def test_retrieval_finds_sights_too():
    """Sights are memory rows — a sight about the query
    surfaces like any other row, labelled as a sight."""
    store = fm.empty_store()
    fm.store_sight(store, "A red mug on the desk.",
                   source="screen", at=NOW)
    hits = thinking.retrieve("red mug", store=store, top_k=3)
    assert hits
    assert any(h["kind"] == "sight" for h in hits)
    assert any("screen" in h["source"] for h in hits)


# --- Thinker read path: the hybrid leg -------------------------------------


def test_thinker_read_path_hybrid_leg_adds_a_stemmed_match():
    """The thinker read path's hybrid leg surfaces a sight the
    plain word-overlap leg cannot see — the keyword leg skips
    a sight with no shared word, but "mugs" stems to "mug"
    and the retrieval finds it. The keyword leg's own rows
    are untouched by the merge — the hybrid leg only ADDS."""
    store = fm.empty_store()
    fm.store_sight(store, "A red mug on the desk.",
                   source="screen", at=NOW)
    out = tmem.read_for_thinker(
        thought="mugs", store=store, people=fm.empty_people())
    assert out["killed_by"] is None
    assert not any("red mug" in (m.get("text") or "")
                   for m in out["memories"]), out
    retrieved = out.get("retrieved") or []
    assert any("red mug" in r["text"] for r in retrieved), out
    assert isinstance(out["memories"], list)


def test_thinker_read_path_hybrid_leg_skips_hidden_topics():
    """A row about a forgotten topic never surfaces through
    the hybrid leg either."""
    store = fm.empty_store()
    fm.store_sight(store, "A red mug on the desk.",
                   source="screen", at=NOW)
    fm._add_hidden_topic_marker(store, "mug", date="2026-12-06",
                                log=None, raw_clause="test")
    out = tmem.read_for_thinker(
        thought="mugs", store=store, people=fm.empty_people())
    texts = [r["text"] for r in (out.get("retrieved") or [])]
    assert not any("red mug" in t for t in texts)
    assert not any("red mug" in (m.get("text") or "")
                   for m in out["memories"])


# --- Sight drain: the thinker tick persists what it drains ------------------


def test_stream_sights_persist_and_skip_audio(tmp_path):
    """store_stream_sights: screen/camera lines become sight
    rows; audio lines are not sights and are skipped; a
    near-duplicate stores once."""
    store = fm.empty_store()
    lines = [
        {"source": "screen", "text": "A red mug on the desk.",
         "kind": "screen_ocr", "at": NOW},
        {"source": "camera", "text": "Violet came into the room.",
         "kind": "observation", "at": NOW + 1},
        {"source": "audio", "text": "someone said hello",
         "kind": "heard", "at": NOW + 2},
        {"source": "screen", "text": "A red mug on the desk.",
         "kind": "screen_ocr", "at": NOW + 3},
    ]
    stored = fm.store_stream_sights(store, lines)
    assert len(stored) == 2
    sights = [r for r in fm.live_rows(store)
              if r.get("kind") == "sight"]
    assert len(sights) == 2
    assert {r.get("sight_source") for r in sights} == {
        "screen", "camera"}
    assert all("hello" not in r["text"] for r in sights)


def test_think_tick_drained_sight_lands_in_sight_memory(
        tmp_path, monkeypatch):
    """A sight drained by the thinker tick (main.py
    _think_tick) lands in sight memory — the flagged Slice 1
    gap: drained sights never reached a decider tick, so they
    were never stored at all."""
    import main as mainmod
    from tools import senses_stream as streammod
    (tmp_path / "self").mkdir(parents=True)
    monkeypatch.setattr(mainmod, "BASE", tmp_path)
    monkeypatch.setattr(
        mainmod, "switches",
        lambda: {"master": True, "proactive_think_speak": True})
    lines = [
        {"source": "screen", "text": "A red mug on the desk.",
         "kind": "screen_ocr", "at": NOW},
        {"source": "audio", "text": "someone said hello",
         "kind": "heard", "at": NOW + 1},
    ]
    monkeypatch.setattr(
        streammod, "lines",
        lambda path=None, since=None: list(lines))
    store_path = tmp_path / "self" / "memories.json"
    orig_load = fm.load_memories
    orig_save = fm.save_memories
    monkeypatch.setattr(
        fm, "load_memories", lambda path=None: orig_load(store_path))
    monkeypatch.setattr(
        fm, "save_memories",
        lambda store, path=None: orig_save(store, store_path))
    thought = mainmod._think_tick()
    assert thought is None  # nothing was due — the tick was quiet
    store = orig_load(store_path)
    sights = [r for r in fm.live_rows(store)
              if r.get("kind") == "sight"]
    assert len(sights) == 1, sights
    assert "red mug" in sights[0]["text"]
    assert sights[0]["sight_source"] == "screen"


# --- The loop wired into the decider ---------------------------------------


def test_think_action_reaches_the_loop_through_execute(tmp_path):
    """The do-channel "think" action routes a multi-step task
    through the ReAct loop — the decider wiring, proven with
    a stubbed brain."""
    from tools import do_channel as dc
    store = _store_with(["User likes espresso."])
    switches = {"master": True, "automation": True,
                "memory_recall": True}

    def _brain(prompt, **kw):
        # First call: search memory. Second: finish.
        if "search_memory" not in _brain.seen:
            _brain.seen.add("search_memory")
            return {"ok": True, "text": json.dumps({
                "thought": "Check memory for the coffee.",
                "action": {"tool": "search_memory",
                           "args": {"query": "coffee"}}})}
        return {"ok": True, "text": json.dumps({
            "thought": "Memory says espresso.",
            "action": {"tool": "final",
                       "args": {"answer": "Espresso, from memory."}}})}

    _brain.seen = set()
    result = dc.execute(
        "think", {"task": "What coffee do they like?"},
        switches, shortlist=["think"], store=store,
        base=str(tmp_path), asked="What coffee do they like?",
        generate_fn=_brain)
    assert result["ok"] is True, result
    assert "espresso" in (result.get("observation") or "").lower()


def test_think_action_shortlists_on_thinking_words():
    """A task that needs working through shortlists "think" —
    while the deterministic fast paths are untouched: an
    exact command still shortlists its own action, and a
    plain greeting shortlists nothing."""
    from tools import do_channel as dc
    switches = {"master": True, "automation": True}
    short = dc.shortlist_turn("figure out why the printer is offline",
                              switches)
    assert "think" in short
    assert dc.shortlist_turn("how are you doing today?",
                             switches) == []


def test_remember_fact_natural_preference_phrasing(tmp_path):
    """V40.23 GPU: the real 8B said "The user prefers coffee
    over tea." — that must store AS a preference, not a plain
    fact get_preferences cannot see."""
    store = fm.empty_store()
    ctx = {"base": str(tmp_path), "store": store,
           "store_path": str(tmp_path / "memories.json")}
    out = thinking.execute_tool(
        "remember_fact",
        {"fact": "The user prefers coffee over tea."}, ctx)
    assert out["ok"]
    prefs = fm.get_preferences(store)
    assert len(prefs) == 1
    assert prefs[0]["preferred"] == "coffee"
    assert prefs[0]["dispreferred"] == "tea"


def test_create_task_invented_project_uses_default_list(tmp_path):
    """V40.23 GPU: the real 8B invented project="Personal" for
    "add to my tasks" — the task must land on the owner's
    list, not in a stray shadow project."""
    tasks = tmp_path / "desktop" / "tasks.md"
    tasks.parent.mkdir(parents=True)
    ctx = {"base": str(tmp_path), "tasks_path": str(tasks)}
    out = thinking.execute_tool(
        "create_task",
        {"text": "Call mum", "project": "Personal"}, ctx)
    assert out["ok"]
    assert "- [ ] Call mum" in tasks.read_text(encoding="utf-8")
    assert not (tmp_path / "projects" / "Personal").exists()


def test_remember_fact_preferred_over_phrasing(tmp_path):
    """V40.24 GPU think.real t01: the real 8B phrased the
    fact "coffee preferred over tea" (t11's canonical "User
    prefers: tea over coffee" stored fine) — it must store
    AS a preference, not a plain fact."""
    for fact in ("coffee preferred over tea",
                 "Coffee is preferred to tea.",
                 "I prefer coffee over tea",
                 "User preference: coffee over tea"):
        store = fm.empty_store()
        ctx = {"base": str(tmp_path), "store": store,
               "store_path": str(tmp_path / "memories.json")}
        out = thinking.execute_tool(
            "remember_fact", {"fact": fact}, ctx)
        assert out["ok"], fact
        prefs = fm.get_preferences(store)
        assert len(prefs) == 1, (fact, prefs)
        assert prefs[0]["preferred"] == "coffee", fact
        assert prefs[0]["dispreferred"] == "tea", fact
    # A long clause merely containing the words is a plain
    # fact, not a structured preference.
    assert thinking._preference_pair(
        "the committee said the longer bridge design was "
        "preferred over the shorter one after the review "
        "meeting last spring") is None


def test_read_file_task_steered_to_real_note(tmp_path):
    """V40.24 GPU think.real t04: "What does the note say
    about the garden?" — the brain searched memory, then
    invented "path/to/garden_note.txt". The empty-memory
    observation must point at the files, and a failed read
    must name the real files so the brain can pick
    notes.txt next step."""
    (tmp_path / "notes.txt").write_text(
        "The garden needs watering every day.\n",
        encoding="utf-8")
    (tmp_path / "self").mkdir()
    (tmp_path / "self" / "secret.txt").write_text(
        "hidden\n", encoding="utf-8")
    ctx = {"base": str(tmp_path), "store": fm.empty_store()}
    out = thinking.execute_tool(
        "search_memory", {"query": "note about the garden"},
        ctx)
    assert out["ok"] and "list_files" in out["text"]
    out = thinking.execute_tool(
        "read_file", {"path": "path/to/garden_note.txt"}, ctx)
    assert not out["ok"]
    assert "notes.txt" in out["error"]
    assert "secret.txt" not in out["error"]
    out = thinking.execute_tool(
        "list_files", {"dir": "/home/user/Documents"}, ctx)
    assert not out["ok"] and "notes.txt" in out["error"]
    # The loop prompt carries the note/file rule too.
    assert "list_files with dir '.'" in thinking._SYSTEM
    assert "User prefers: X over Y" in thinking._SYSTEM
