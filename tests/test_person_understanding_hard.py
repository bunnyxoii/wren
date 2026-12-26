"""Understanding the person, tested hard (Dec 19, 2026).

Bunny: Wren should think and understand like someone who
knows the person — joke with them, understand unique
things (typos, personal quirks), warm humour, fluent in
their person. And: test all switches on, many modules at
the same time, simulate a body; test memory and
understanding hard (typos/quirks recall, long conversation,
planted facts, preferences); a short paper at proper
length.

What already existed: garbled-phrase fuzzy matching,
taught aliases, standing likes, the people book, the
user-model block, a playful persona kernel. The real gaps
found and fixed alongside these tests:

- A typo'd door verb ("dawr a cat", "remnd me tomorow...")
  fell through to chat and the action silently never
  happened. talk_fallback now corrects a closed verb
  vocabulary (shape-guarded) and reminder time words.
- "Write a short paper, 500 to 800 words, on X" hit the
  long-form outline flow instead of being written. A
  short piece asked with its length is chat writing.
- The persona kernel said "playful" but never said: read
  typos/quirks fluently, never make them feel stupid,
  joke WITH the person in their own humour.
"""
import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from gui import chat as chatmod
from tools import brain as brainmod
from tools import do_channel as dc
from tools import forever_memory as fm
from tools import image_gen as imagemod
from tools import make_a_way as maw
from tools import persona as personamod
from tools import phrase_match as pm
from tools import preferences as prefmod
from tools import talk_fallback as tf
from tools import writing as writemod

SHORT_PAPER = (
    "Write a short paper (500 to 800 words, with a title, "
    "clear paragraphs, and a conclusion) on why a small "
    "pedestrian lantern bridge matters to a river town. "
    "Cover the crossing, the light, and the people who "
    "maintain it.")


def _tree(tmp_path, switches=None):
    for d in ("self", "workbench", "projects", "runs",
              "docs", "archive"):
        (tmp_path / d).mkdir(exist_ok=True)
    (tmp_path / "self" / "library.json").write_text(json.dumps(
        {"folders": [str(tmp_path / "docs"),
                     str(tmp_path / "archive")]}))
    sw = {"master": True, "files": True, "voice": False,
          "image_gen": True, "network": False,
          "app_control": True}
    sw.update(switches or {})
    sp = tmp_path / "switches.json"
    sp.write_text(json.dumps(sw))
    return {"store": str(tmp_path / "self" / "memories.json"),
            "proactive_state": str(
                tmp_path / "self" / "proactive_state.json"),
            "switches": str(sp)}


def _cmd(text, paths):
    return chatmod._handle_command_turn(
        text, fm.empty_store(), fm.empty_people(),
        "2026-12-19", paths=paths)


class _FakeRunner:
    def __init__(self):
        self.calls = []

    def generate(self, prompt, out, **kw):
        self.calls.append(prompt)
        Path(out).write_text("fake", encoding="utf-8")
        return {"ok": True, "path": out}


# ---- typos: understood, action still happens -----------------

def test_typo_door_verbs_corrected():
    cases = {
        "dawr a cat": "draw a cat",
        "please dawr a cat": "draw a cat",
        "remnd me tomorrow to call mum":
            "remind me tomorrow to call mum",
        "remind me tomorow to call mum":
            "remind me tomorrow to call mum",
        "can you remnd me tonite to water the plants":
            "remind me tonight to water the plants",
        "trun on voice": "turn on voice",
        "opne notepad": "open notepad",
        "wriet a poem about rain": "write a poem about rain",
    }
    for text, want in cases.items():
        assert tf._typo_corrected_turn(text) == want, text
    # No correction invented where none is needed or safe.
    for text in ("draw a cat", "the oven door is hot",
                 "walk more", "remind me tonight to call mum",
                 "i lvoe you", "that was funny lol"):
        assert tf._typo_corrected_turn(text) is None, text


def test_typo_draw_and_remind_through_talk_path(
        tmp_path, monkeypatch):
    monkeypatch.setattr(
        brainmod, "generate",
        lambda *a, **kw: {"ok": False, "error": "no brain"})
    runner = _FakeRunner()
    monkeypatch.setattr(imagemod, "get_image_runner",
                        lambda *a, **kw: runner)
    paths = _tree(tmp_path)
    reply = _cmd("dawr a cat", paths)
    assert reply is not None and "Picture saved to" in reply
    assert runner.calls == ["cat"]
    reply = _cmd("remnd me tomorow to call mum", paths)
    assert reply is not None, "typo reminder must land"
    assert "mum" in reply.lower()


# ---- humour / fluency in the person --------------------------

def test_kernel_says_understand_typos_and_joke_with_them():
    kernel = "\n".join(personamod.KERNEL_LINES)
    assert "typos, shorthand" in kernel
    assert "Never correct their spelling" in kernel
    assert "Joke WITH the person, not at them" in kernel
    assert "inside jokes you remember" in kernel
    # Still a permission, never a canned line.
    assert "never a canned" in kernel


# ---- short paper at proper length ----------------------------

def test_short_paper_is_chat_writing_not_outline(tmp_path):
    assert pm.is_creative_writing(SHORT_PAPER)
    assert writemod.handle_chat_turn(
        SHORT_PAPER, switches={"master": True, "files": True},
        jobs_dir=tmp_path / "jobs",
        projects_dir=tmp_path / "projects") is None
    assert not maw._is_make_turn(SHORT_PAPER)
    assert dc.shortlist_turn(
        SHORT_PAPER, {"master": True}) == []
    assert dc.decide(SHORT_PAPER,
                     {"master": True})["action"] == "reply"


def test_short_paper_reaches_the_brain(tmp_path, monkeypatch):
    monkeypatch.setattr(
        brainmod, "generate",
        lambda *a, **kw: {"ok": False, "error": "no brain"})
    assert _cmd(SHORT_PAPER, _tree(tmp_path)) is None


def test_long_form_without_length_still_outlines(tmp_path):
    # The outline-first flow keeps the pieces it was built
    # for: no explicit length, or a long one.
    fake = lambda task, prompt, max_tokens=None, **kw: {
        "ok": False, "error": "no brain"}
    reply = writemod.handle_chat_turn(
        "Write an article about fences, making these "
        "points: fences keep hens in; gates matter.",
        switches={"master": True, "files": True},
        generate_fn=fake, jobs_dir=tmp_path / "jobs",
        projects_dir=tmp_path / "projects")
    assert reply is not None and "outline" in reply.lower()


# ---- memory hard: planted facts, quirks, preferences --------

def test_planted_quirk_recalled_despite_typo_query():
    store = fm.empty_store()
    fm.store_row(
        store,
        "The owner takes tea with honey and calls the "
        "kettle Pumpernickel when it whistles twice.",
        kind="semantic", importance=90, confidence=95,
        source="seed", topic="tea honey kettle",
        date="2026-12-01")
    fm.store_row(
        store, "The owner's favourite band is The Neon Owls.",
        kind="semantic", importance=90, confidence=95,
        source="seed", topic="favourite band",
        date="2026-12-01")
    # Filler rows so retrieval has to actually choose.
    for i in range(30):
        fm.store_row(
            store, "Filler note %d about bridges and bolts "
            "and cedar boards." % i,
            kind="semantic", importance=40, confidence=80,
            source="seed", topic="filler", date="2026-12-02")
    got = fm.retrieve(store, "what do i put in my tea, "
                             "and what do i call the ketle?")
    assert got and "honey" in got[0]["row"]["text"]
    got = fm.retrieve(store, "whats my favrite band?")
    assert got and "Neon Owls" in got[0]["row"]["text"]


def test_preferences_and_quirks_reach_the_prompt(tmp_path):
    base = str(tmp_path)
    assert prefmod.handle_chat_turn(
        "always use Firefox", base=base) is not None
    assert prefmod.handle_chat_turn(
        "later means 2 hours", base=base) is not None
    block = prefmod.preferences_block(base=base)
    assert "firefox" in block.lower()
    assert "120 minutes" in block
    assert "firefox" in prefmod.handle_chat_turn(
        "what are my preferences", base=base).lower()


# ---- all switches on, many modules, body sim -----------------

def test_all_switches_on_hard_turns_still_route(
        tmp_path, monkeypatch):
    # Every switch the build knows, all on at once, in a
    # tmp tree: the hard turns must still fall through the
    # whole door chain to the brain — no door misfires, no
    # crash, with every module live at the same time.
    import main as mainmod
    all_on = {k: True for k in mainmod._DEFAULT_SWITCHES}
    all_on["stream_replies"] = "auto"
    monkeypatch.setattr(
        brainmod, "generate",
        lambda *a, **kw: {"ok": False, "error": "no brain"})
    runner = _FakeRunner()
    monkeypatch.setattr(imagemod, "get_image_runner",
                        lambda *a, **kw: runner)
    paths = _tree(tmp_path, switches=all_on)
    note = ("Here is a long project note, ten paragraphs. "
            "Read it all, then answer only these three "
            "things: (1) the label on the spare paint tin, "
            "(2) the invoice code for bolts, (3) the "
            "nickname of the backup generator.\n\n"
            + "\n\n".join(
                "Paragraph %d: the spare paint tin is "
                "labelled KESTREL-41 and the generator is "
                "nicknamed Pumpernickel, and the bridge "
                "deck boards are cedar cut to length for "
                "the walkway over the river." % i
                for i in range(1, 11)))
    assert _cmd(note, paths) is None
    assert _cmd(SHORT_PAPER, paths) is None
    assert _cmd(
        "Write a very long, detailed guide (at least 1200 "
        "words, with clear section headings) to planning, "
        "building, painting, lighting, and maintaining a "
        "small pedestrian lantern bridge over a river.",
        paths) is None
    assert runner.calls == []


def test_body_sim_with_switches_on(tmp_path, monkeypatch):
    from tools import body_learn as learn
    from tools import body_sim as sim
    profile = {
        "format": "wren-body-profile", "version": 1,
        "name": "testbot", "kind": "wheeled-dual-arm",
        "limbs": [{"name": "left_arm", "kind": "arm",
                   "joints": [
                       {"name": "shoulder_pan", "servo_id": 1,
                        "min_deg": -90, "max_deg": 90,
                        "home_deg": 0},
                       {"name": "elbow", "servo_id": 3,
                        "min_deg": 0, "max_deg": 120,
                        "home_deg": 90}]}],
        "legs": [{"name": "leg1", "joints": [
            {"name": "hip", "servo_id": 11,
             "min_deg": -45, "max_deg": 45, "home_deg": 0}]}],
        "safety": {"max_tool_speed_mm_s": 100,
                   "max_grip_force_n": 5,
                   "max_joint_step_deg": 15,
                   "human_must_be_present": True},
    }
    body_dir = tmp_path / "self" / "body" / "testbot"
    body_dir.mkdir(parents=True)
    (body_dir / "profile.json").write_text(
        json.dumps(profile), encoding="utf-8")
    monkeypatch.setattr(learn, "human_present_gate",
                        lambda: True)
    base = str(tmp_path)
    exported = sim.export_sim_model(profile, base=tmp_path)
    assert exported.is_file() and exported.name == "testbot.xml"
    status = sim.sim_status("testbot", base=tmp_path)
    assert status["model_exported"] is True
    assert status["healthy"] is True
    policy = tmp_path / "policy.pt"
    policy.write_bytes(b"fake-policy-weights")
    reg = sim.register_policy(
        "testbot", "wave hello", policy, trained_in="sim",
        base=tmp_path)
    assert reg["ok"] is True and reg["status"] == "registered"
    deployed = sim.deploy_policy(
        "testbot", "wave hello", base=tmp_path,
        switches={"master": True, "body_control": True,
                  "body_learning": True})
    assert isinstance(deployed, dict) and deployed.get("ok")


# ---- natural, coherent conversation --------------------------

def test_recent_turns_block_carries_the_thread(tmp_path):
    from tools import history_search as hs
    log = tmp_path / "chat.jsonl"
    rows = [
        {"date": "2026-12-19", "speaker": "owner",
         "text": "I am choosing between teal first and "
                 "amber second for the lanterns."},
        {"date": "2026-12-19", "speaker": "helper",
         "text": "Teal would match the paint nicely."},
        {"date": "2026-12-19", "speaker": "owner",
         "text": "lol exactly, teal all the way"},
    ]
    log.write_text("\n".join(json.dumps(r) for r in rows))
    block = hs.recent_turns_block(
        log, current_text="lol exactly, teal all the way")
    # The thread is there, in order, labelled; the current
    # turn itself is not repeated back as history.
    assert "teal first and amber second" in block
    assert "Teal would match the paint" in block
    assert block.count("teal all the way") == 0
    assert "do not repeat" in block
    assert hs.recent_turns_block(tmp_path / "missing.jsonl",
                                  current_text="hi") == ""


def test_follow_up_turn_prompt_carries_recent_conversation(
        tmp_path, monkeypatch):
    # Multi-turn through the real GUI chat_turn with a fake
    # brain: the second turn's prompt must carry the first
    # exchange, so "what was the second one?" has a thread
    # to follow. Replies are the fake brain's own words —
    # nothing canned is asserted, only coherence of input.
    prompts = []

    _calls = {"n": 0}

    def fake_generate(task, prompt, max_tokens=None, **kw):
        prompts.append(prompt)
        _calls["n"] += 1
        # V40.45: replies differ per call — an identical
        # reply rightly triggers the stale-reply guard and
        # prompts[-1] becomes the regen prompt.
        return {"ok": True,
                "text": "Amber was the second one, and teal "
                        "still gets my vote (%d)." % _calls["n"]}

    monkeypatch.setattr(brainmod, "generate", fake_generate)
    monkeypatch.setattr(
        brainmod, "route",
        lambda task: {"model": "fake", "tier": "large"})
    paths = _tree(tmp_path)
    paths["chat_log"] = str(tmp_path / "runs" / "chat.jsonl")
    first = chatmod.chat_turn(
        "I am choosing between two lantern colours: teal "
        "first, and amber second. I lean teal.",
        paths=paths)
    assert first
    second = chatmod.chat_turn(
        "lol exactly. what was the second colour i "
        "mentioned?", paths=paths)
    assert second and "Amber" in second["reply"]
    assert len(prompts) >= 2
    assert "teal first, and amber second" in prompts[-1]
    assert "Recent conversation" in prompts[-1]
