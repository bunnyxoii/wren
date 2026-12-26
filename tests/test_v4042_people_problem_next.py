import json, re
from pathlib import Path
BASE = Path(__file__).resolve().parent.parent
from tools import important_memory as im
from tools import persona, awareness as aw

def test_candidate_gaps():
    assert im.candidate("Remind me every morning to take my pills") == "need"
    assert im.candidate("Don't stop reminding me about my pills, I still need that")
    assert im.candidate("The gallery thing is done, forget about holding onto it") == "retire"
    assert im.candidate("That's not important, just a funny meme I saw") is None
    assert im.candidate("My password is hunter2, remember that forever") is None

def test_explicit_release_retires_even_if_judge_neither(tmp_path):
    im.pin("My brother's gallery opening is March 14, please don't let me forget it",
           "need", base=str(tmp_path))
    r = im.observe_turn(
        "After all these topic switches lol, the gallery opening is over now, "
        "you don't need to hold onto that anymore. What are you still holding onto?",
        base=str(tmp_path), generate_fn=lambda p: "NEITHER")
    assert r["action"] == "retired"
    assert im.open_items(str(tmp_path)) == []

def test_kernel_people_problem_next():
    k = " ".join(persona.KERNEL_LINES).lower()
    assert "pay attention to people and why they do things" in k
    assert "base your opinions on that observed understanding" in k
    assert "try another way" in k and "choose to stop" in k
    assert "follow your person if you decide" in k
    assert "never stuck idle" in k

def test_people_observation_stored_and_seeded(tmp_path):
    base = str(tmp_path)
    def brain(prompt, facts):
        return {"words": "TOPIC_KIND: people\nTOPIC: why she checks twice\n"
                "THOUGHT: She checks the door twice when she is tired; "
                "I think tiredness makes her want certainty.\n"
                "OPINION: tired people double-check for certainty\n"
                "REASONS: I have noticed the pattern when she is tired\nSHARE: no"}
    loop = aw.AwarenessLoop(switches={"awareness": True}, base=base,
                            brain_decide=brain, rng=__import__("random").Random(1))
    # force people kind
    loop.rng.choice = lambda kinds: "people"
    ep = loop.wander_tick(force=True)
    assert ep["topic_kind"] == "people"
    obs = Path(base) / "self" / "people_observations.jsonl"
    assert obs.exists() and "double-check" in obs.read_text()
    assert "noticed about people" in loop._seeds()

def test_awareness_off_no_people_observation(tmp_path):
    loop = aw.AwarenessLoop(switches={"awareness": False}, base=str(tmp_path),
                            brain_decide=lambda p, f: {"words": "x"})
    assert loop.wander_tick(force=True) is None
    assert not (Path(tmp_path) / "self" / "people_observations.jsonl").exists()

def test_chatter_stderr_and_version():
    main = (BASE / "main.py").read_text()
    import re
    assert re.search(r'VERSION = "Wren V40\.\d+"', main)
    assert "file=sys.stderr" in main.split("Routed to")[1][:400]
