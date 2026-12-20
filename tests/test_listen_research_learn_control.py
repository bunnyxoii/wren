"""Plain-ask routing fixes (Dec 20 2026):

1. Listen quietly and remember: "just listen", "be quiet and
   remember", "don't reply, just remember", "hear me out",
   "don't interrupt" start a mode where dictated follow-ups
   are stored with NO reply (no brain), and "talk again"
   clears it. A spoken "remember this: ..." is a note, never
   a saved picture. Remember synonyms (keep in mind / don't
   forget / note to self / please remember <fact>) store;
   a negated remember stores nothing.
2. Research verbs (research / look into / dig into / check
   online / investigate / read up / find out / search the
   internet) reach research deterministically; device/app
   control naming the news/weather never does.
3. Learn about / study / teach yourself runs the existing
   learn_from_research trusted gate: persisted, or a plain
   refusal.
4. Control misroutes: bare "take control of my computer" is
   not a day run; "turn on the lights/TV/music" is an honest
   can't-yet, not an unknown switch.

All state in tmp trees; the brain and the web are faked.
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools import do_channel as dc  # noqa: E402
from tools import forever_memory as fm  # noqa: E402
from tools import learn as learnmod  # noqa: E402
from tools import listen_remember as listenmod  # noqa: E402
from tools import paraphrase  # noqa: E402
from tools import research  # noqa: E402
from tools import saved_pictures  # noqa: E402
from tools import switch_flip  # noqa: E402
from tools import voice_doors as vdoors  # noqa: E402
from tools import voice_notes as vn  # noqa: E402

ON = {"master": True, "network": True, "web": True,
      "memory_recall": True, "automation": True}


@pytest.fixture(autouse=True)
def _no_brain_no_embedder(monkeypatch):
    monkeypatch.setattr(dc, "_embed_shortlist", lambda text: None)
    monkeypatch.setattr(
        dc._brain, "generate",
        lambda *a, **k: {"ok": True, "text":
                         '{"action": "reply", "args": {},'
                         ' "guess": false}'})


def _rows(store):
    return [r.get("text") or "" for r in store.get("rows", [])]


# --- 1. listen quietly and remember --------------------------------

@pytest.mark.parametrize("ask", [
    "just listen",
    "be quiet and remember",
    "be quiet and just remember what I say",
    "don't reply, just remember",
    "don't reply just remember",
    "hear me out",
    "don't interrupt",
    "don't interrupt me",
    "listen quietly and remember",
    "just listen and remember",
])
def test_listen_start_asks(ask):
    assert listenmod.is_start_ask(ask), ask


@pytest.mark.parametrize("ask", [
    "just listen to the radio",
    "listen to this song",
    "be quiet",
    "I just listen to music all day",
    "don't just listen, answer me",
])
def test_not_listen_start_asks(ask):
    assert not listenmod.is_start_ask(ask), ask


def test_dictated_followups_stored_silently_then_talk_again(tmp_path):
    store = fm.empty_store()
    reply = listenmod.handle_chat_turn(
        "just listen", store=store, base=tmp_path)
    assert "listening quietly" in reply
    assert listenmod.is_on(base=tmp_path)
    # Dictated: stored, silence back, even a question/command.
    assert listenmod.handle_chat_turn(
        "my appointment is on Tuesday", store=store,
        base=tmp_path) == ""
    assert listenmod.handle_chat_turn(
        "what is the weather today?", store=store,
        base=tmp_path) == ""
    assert any("appointment is on Tuesday" in t
               for t in _rows(store))
    assert any("weather today" in t for t in _rows(store))
    # Talk again clears; the next turn is ordinary chat again.
    reply = listenmod.handle_chat_turn(
        "talk again", store=store, base=tmp_path)
    assert "talking again" in reply
    assert not listenmod.is_on(base=tmp_path)
    assert listenmod.handle_chat_turn(
        "hello there", store=store, base=tmp_path) is None


def test_start_ask_dictated_body_stored(tmp_path):
    store = fm.empty_store()
    reply = listenmod.handle_chat_turn(
        "don't reply, just remember: the gate code is 4417",
        store=store, base=tmp_path)
    assert reply
    assert any("gate code is 4417" in t for t in _rows(store))


def test_guest_never_starts_or_dictates(tmp_path):
    store = fm.empty_store()
    assert listenmod.handle_chat_turn(
        "just listen", store=store, base=tmp_path,
        speaker="guest") is None
    assert not listenmod.is_on(base=tmp_path)


def test_listen_mode_through_gui_chat_turn(tmp_path):
    from gui import chat as chatmod
    (tmp_path / "self").mkdir()
    (tmp_path / "runs").mkdir()
    paths = {"store": str(tmp_path / "self" / "memories.json"),
             "corrections": str(tmp_path / "self" / "corrections.json"),
             "people": str(tmp_path / "self" / "people.json"),
             "profile": str(tmp_path / "self" / "profile.json"),
             "chat_log": str(tmp_path / "runs" / "chat.jsonl")}
    r = chatmod.chat_turn("be quiet and remember", paths=paths)
    assert "listening quietly" in r["reply"]
    r = chatmod.chat_turn("the spare key is under the mat",
                          paths=paths)
    assert r["reply"] == ""
    store = fm.load_memories(paths["store"])
    assert any("spare key is under the mat" in t
               for t in _rows(store))
    r = chatmod.chat_turn("you can talk now", paths=paths)
    assert "talking again" in r["reply"]


def test_always_listening_remember_is_note_not_picture(tmp_path):
    (tmp_path / "self").mkdir()
    reply = vdoors.handle_voice_turn(
        "remember this: buy more tea", speaker="owner",
        base=str(tmp_path),
        command_turn_fn=lambda *a, **k: "PICTURE DOOR RAN")
    assert reply == "Noted."
    store = fm.load_memories(
        str(tmp_path / "self" / "memories.json"))
    notes = vn.list_notes(store)
    assert notes and "buy more tea" in notes[0]["text"]
    # No picture registry was created.
    assert not (tmp_path / "self" / "pictures.json").exists()


def test_saved_pictures_bare_remember_this_only(tmp_path):
    on = {"master": True, "save_pictures": True, "screen": True}
    # With words after it: not a picture ask at all.
    assert saved_pictures.handle_chat_turn(
        "remember this: buy more tea", switches=on,
        base=tmp_path) is None
    assert saved_pictures.handle_chat_turn(
        "remember this buy more tea", switches=on,
        base=tmp_path) is None


@pytest.mark.parametrize("ask,body", [
    ("keep in mind my sister lives in Ohio",
     "my sister lives in ohio"),
    ("keep in mind that the shop closes at five",
     "the shop closes at five"),
    ("don't forget my sister lives in Ohio",
     "my sister lives in ohio"),
    ("note to self: buy tea", "buy tea"),
    ("please remember my sister lives in Ohio",
     "my sister lives in ohio"),
    ("please remember the shop closes at five",
     "the shop closes at five"),
    ("remember my sister lives in Ohio",
     "my sister lives in ohio"),
])
def test_remember_synonyms_store(ask, body):
    store = fm.empty_store()
    result = vn.handle_turn(store, ask)
    assert result["action"] == "stored", ask
    assert any(body in t for t in _rows(store)), ask


@pytest.mark.parametrize("ask", [
    "don't remember this: buy tea",
    "please don't remember my sister lives in Ohio",
    "do not keep in mind the gate code",
    "never note to self the gate code",
])
def test_negated_remember_stores_nothing(ask):
    store = fm.empty_store()
    result = vn.handle_turn(store, ask)
    assert result["action"] == "not_stored", ask
    assert store["rows"] == [], ask
    assert vn.extract_note_text(ask) is None, ask


@pytest.mark.parametrize("ask", [
    "do you remember my sister?",
    "remember when we went fishing",
    "remember to water the plants",
    "remember the good old days",
    "I remember the storm",
])
def test_remember_chat_is_not_a_note(ask):
    assert vn.extract_note_text(ask) is None, ask


def test_always_listening_dictation_no_brain_no_double_file(tmp_path):
    from tools import always_listening as almod
    (tmp_path / "self").mkdir()
    switches = tmp_path / "self" / "switches.json"
    switches.write_text(json.dumps(
        {"master": True, "voice": True, "voice_session": True}),
        encoding="utf-8")
    texts = ["just listen",
             "the spare key is under the mat",
             "talk again"]
    prompts, spoken, remembered = [], [], []

    class _Session:
        def hear_turn(self, streams, ref_stream, clues):
            return {"label": "owner", "is_owner": True,
                    "addressee": "for Wren", "direction": "person",
                    "mode": "cancelled", "per_mic": [],
                    "status_line": "", "reason": ""}

        def end_session(self):
            return 0

    loop = almod.AlwaysListeningLoop(
        _Session(), lambda: ([[0.1] * 4000], None, ""),
        transcribe_fn=lambda samples: (texts.pop(0), "")
        if texts else ("", ""),
        reply_fn=lambda prompt: prompts.append(prompt) or "brain",
        speak_fn=lambda text: spoken.append(text),
        stop_speak_fn=lambda: None,
        remember_fn=lambda *a: remembered.append(a) or
        {"stored": None},
        history_fn=lambda speaker, text: None,
        mark_processed_fn=lambda speaker, text: None,
        switches_path=str(switches), trust_base=str(tmp_path))
    loop.run(max_turns=3)
    # No brain reply, and the memory judge never filed these.
    assert prompts == []
    assert remembered == []
    # One ack, silence for the dictated line, one clear ack.
    assert len(spoken) == 2
    assert "listening quietly" in spoken[0]
    assert "talking again" in spoken[1]
    store = fm.load_memories(
        str(tmp_path / "self" / "memories.json"))
    assert any("spare key is under the mat" in t
               for t in _rows(store))
    assert not listenmod.is_on(base=tmp_path)


# --- 2. research verbs ----------------------------------------------

@pytest.mark.parametrize("ask,query", [
    ("research black holes", "black holes"),
    ("research about black holes", "black holes"),
    ("look into black holes", "black holes"),
    ("dig into black holes", "black holes"),
    ("check online for black holes", "black holes"),
    ("check black holes online", "black holes"),
    ("investigate black holes", "black holes"),
    ("read up on black holes", "black holes"),
    ("find out about black holes", "black holes"),
    ("find out when the shop opens", "when the shop opens"),
    ("search the internet for black holes", "black holes"),
    ("search internet black holes", "black holes"),
    ("can you research black holes please", "black holes"),
])
def test_research_verbs_deterministic(ask, query):
    assert research.research_query(ask) == query, ask
    decision = dc.decide(ask, ON)
    assert decision["action"] == "research", ask
    assert decision["args"] == {"query": query}, ask


@pytest.mark.parametrize("ask", [
    "don't put the news on",
    "put the news on",
    "close the weather app",
    "open the news app",
    "control the TV and put the news on",
    "turn the TV to the news",
    "don't research black holes",
    "do not look up the news",
    "the news is depressing",
    "I did research on black holes yesterday",
])
def test_control_and_negatives_never_research(ask):
    assert dc.decide(ask, ON)["action"] == "reply", ask


def test_bare_news_question_still_researches():
    assert dc.decide("what's the news today", ON)["action"] == \
        "research"


# --- 3. learn about / study / teach yourself -------------------------

def _learn_tree(tmp_path, approved=True):
    (tmp_path / "self").mkdir(exist_ok=True)
    rows = [{"name": "Wikipedia",
             "url": "https://en.wikipedia.org",
             "covers": "general knowledge",
             "status": "approved" if approved else "proposed",
             "say_so": {"by": "owner", "date": "2026-12-20"}
             if approved else None}]
    (tmp_path / "self" / "sources.json").write_text(
        json.dumps({"sources": rows}), encoding="utf-8")
    return tmp_path


def _fake_search(query):
    return {"ok": True, "query": query, "date": "2026-12-20",
            "source": "test", "error": "",
            "results": [{
                "title": "Black hole",
                "url": "https://en.wikipedia.org/wiki/Black_hole",
                "snippet": "A black hole is a region of spacetime.",
                "source": "en.wikipedia.org"}]}


@pytest.mark.parametrize("ask", [
    "learn about black holes",
    "study black holes",
    "teach yourself about black holes",
])
def test_learn_ask_persists_from_trusted(tmp_path, ask):
    _learn_tree(tmp_path, approved=True)
    reply = learnmod.handle_chat_turn(
        ask, switches=ON, base=tmp_path,
        search_fn=_fake_search)
    assert reply and "Learned" in reply, ask
    store = fm.load_memories(
        str(tmp_path / "self" / "memories.json"))
    assert any("black hole is a region" in t.lower()
               for t in _rows(store)), ask


def test_learn_ask_untrusted_is_plain_refusal(tmp_path):
    _learn_tree(tmp_path, approved=False)
    reply = learnmod.handle_chat_turn(
        "learn about black holes", switches=ON, base=tmp_path,
        search_fn=_fake_search)
    assert reply and "approved" in reply
    store = fm.load_memories(
        str(tmp_path / "self" / "memories.json"))
    assert _rows(store) == []


def test_learn_ask_network_off_refuses_without_search(tmp_path):
    _learn_tree(tmp_path, approved=True)
    calls = []
    reply = learnmod.handle_chat_turn(
        "study black holes",
        switches=dict(ON, network=False), base=tmp_path,
        search_fn=lambda q: calls.append(q))
    assert reply and "network switch is OFF" in reply
    assert calls == []


@pytest.mark.parametrize("ask", [
    "I want to learn about black holes",
    "I need to study black holes",
    "teach me about black holes",
    "hello there",
])
def test_not_learn_asks(ask):
    assert learnmod.learn_ask_topic(ask) is None, ask


def test_learn_guest_and_negation(tmp_path):
    assert learnmod.handle_chat_turn(
        "learn about black holes", switches=ON, base=tmp_path,
        speaker="guest", search_fn=_fake_search) is None
    reply = learnmod.handle_chat_turn(
        "don't learn about black holes", switches=ON,
        base=tmp_path, search_fn=_fake_search)
    assert reply and "won't" in reply


# --- 4. control misroutes --------------------------------------------

def test_take_control_computer_is_not_a_day():
    assert paraphrase.canonical_day_intent(
        "take control of my computer") is None
    assert dc.decide("take control of my computer",
                     ON)["action"] != "day"
    reply = switch_flip.handle_chat_turn(
        "take control of my computer")
    assert reply and "can't just take control" in reply


def test_take_control_and_handle_work_is_still_a_day():
    assert paraphrase.canonical_day_intent(
        "take control of my pc and handle all my work "
        "for the day") is not None
    # The switch door leaves it to the day door.
    assert switch_flip.handle_chat_turn(
        "take control of my pc and handle all my work "
        "for the day") is None


@pytest.mark.parametrize("ask,thing", [
    ("turn on the lights", "lights"),
    ("turn the lights off", "lights"),
    ("turn on the TV", "tv"),
    ("turn off the television", "television"),
    ("turn on some music", "music"),
])
def test_turn_on_room_thing_honest_cant_yet(ask, thing):
    reply = switch_flip.handle_chat_turn(ask)
    assert reply and "can't turn" in reply, ask
    assert thing in reply, ask
    assert "don't know a switch" not in reply, ask
