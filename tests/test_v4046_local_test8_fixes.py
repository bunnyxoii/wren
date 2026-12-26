"""V40.46 local-test8 hunt + situational tone (Bunny
Dec 26: silly/playful when situation calls for it; no
doubling up in code/scripts unless needed in two places).

Door gaps found by plain-words probes: everyday problems
("chain keeps falling off"), park said other ways ("never
mind that for now", "leave the gate, pills matter more"),
solved ("that did the trick"), priority ("tackle first"),
people patterns (keeps ignoring mum, always checks on me),
heard claims labelled heard/not trusted, important ("don't
lose track", "back of your mind", "might need again",
"remind me if I forget"), learn ("find out how", "I wonder
why"; "look up the capital" is a lookup, not learn-store).
Tone: existing playful kernel line strengthened in place,
short forms mid/low, never injected twice. Doors stay
single shared modules; CLI+GUI parity calls only.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools import problem_loop as pl
from tools import people_learning as peo
from tools import important_memory as im
from tools import learn as learnmod
from tools import persona
from tools import capabilities as capmod


def test_problem_plain_words():
    cases = {
        "my bike chain keeps falling off, it's driving me mad": "open",
        "never mind that for now, the baby is crying": "park",
        "actually forget the jar, mum needs help first": "park",
        "that did the trick, all fixed now": "solved",
        "what should we tackle first?": "priority",
        "leave the gate, the pills matter more": "park",
    }
    for text, kind in cases.items():
        assert kind in pl.detect(text)["kinds"], text
    assert pl.detect("the cat is asleep on the sofa") is None


def test_park_preempts_and_keeps(tmp_path):
    pl.open_problem("the garden gate is stuck", base=str(tmp_path))
    out = pl.observe_turn("leave the gate, the pills matter more",
                          base=str(tmp_path))
    assert out["action"] == "parked"
    assert pl.current_problems(str(tmp_path))[0]["status"] == "parked"


def test_people_patterns_and_heard_claim(tmp_path):
    assert peo.detect(
        "dad keeps ignoring mum when she talks, it hurts her"
    )["valence"] == "mean"
    assert peo.detect(
        "my friend always checks on me when I'm quiet"
    )["valence"] == "kind"
    out = peo.observe_turn("someone online said Violet is horrible",
                           is_owner=True, base=str(tmp_path))
    assert out["action"] == "stored"
    assert out["row"]["source"] == "heard"
    assert out["row"]["trusted"] is False
    assert peo.detect("the weather is nice today") is None


def test_important_plain_words():
    for text in ("don't lose track of the blue folder",
                 "keep that in the back of your mind for me",
                 "I might need that address again sometime",
                 "remind me if I forget to lock up"):
        assert im.candidate(text) == "important", text


def test_learn_plain_words_and_lookup_carveout():
    assert learnmod.learn_ask_topic("find out how rainbows form")
    assert learnmod.learn_ask_topic(
        "I wonder why the moon changes shape")
    assert learnmod.learn_ask_topic(
        "look up the capital of Peru") is None
    assert learnmod.learn_ask_topic("look up the weather") is None
    assert learnmod.learn_ask_topic("research why cats purr")


def test_situational_tone_all_tiers_once():
    caps = capmod.build_capabilities_summary({})
    caps_low = capmod.build_capabilities_summary({}, compact=True)
    low = persona.build_prompt(tier="low", capabilities=caps_low)
    mid = persona.build_prompt(tier="mid", capabilities=caps)
    high = persona.build_prompt(tier="high", capabilities=caps)
    assert len(low) < 2800 and len(mid) < 6000
    for kernel in (low, mid, high):
        assert "silly" in kernel and "serious" in kernel
        # No doubling up: tone line injected once per tier.
        assert kernel.count("Read the situation") <= 1
        assert kernel.count("when the situation calls for it") <= 1
    assert "Read the situation" in high
