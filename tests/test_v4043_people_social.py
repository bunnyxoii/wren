"""V40.43: social understanding + door-hunt fixes."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools import people_learning as pl
from tools import important_memory as im
from tools import learn
from tools import stored_self
from tools import persona


def test_mean_to_person_told(tmp_path):
    r = pl.observe_turn(
        "A man at the shop was really mean to me today, "
        "he yelled at me for no reason",
        is_owner=True, base=tmp_path)
    assert r["action"] == "stored"
    assert r["row"]["valence"] == "mean"
    assert r["row"]["source"] == "told_by_person"
    rows = (tmp_path / "self" / "people_observations.jsonl").read_text()
    assert "mean to me" in rows


def test_mean_to_cared_about_seen(tmp_path):
    r = pl.observe_turn(
        "I saw that woman being cruel to my sister",
        is_owner=True, base=tmp_path)
    assert r["action"] == "stored" and r["row"]["seen"] if "seen" in r["row"] else True
    assert r["row"]["valence"] == "mean"
    assert r["row"]["source"] == "seen"


def test_kind_to_wren(tmp_path):
    r = pl.observe_turn("Violet was so kind to you yesterday",
                        is_owner=True, base=tmp_path)
    assert r["action"] == "stored" and r["row"]["valence"] == "kind"


def test_stranger_claim_labelled_heard(tmp_path):
    r = pl.observe_turn("Sam was mean to her, trust me",
                        is_owner=False, base=tmp_path)
    assert r["action"] == "stored"
    assert r["row"]["source"] == "heard"
    assert r["row"]["trusted"] is False


def test_casual_no_store(tmp_path):
    assert pl.observe_turn("I love rainy days",
                           base=tmp_path)["action"] == "none"
    assert pl.observe_turn("the soup is hot",
                           base=tmp_path)["action"] == "none"


def test_stored_self_people_section(tmp_path):
    pl.observe_turn("A man was mean to me at the shop",
                    is_owner=True, base=tmp_path)
    block = stored_self.prompt_block(
        base=tmp_path, current_text="what do you think of people?")
    assert "mean to me" in block
    assert "how they treat" in block


def test_persona_social_kernel():
    text = " ".join(persona.KERNEL_LINES) if hasattr(
        persona, "KERNEL_LINES") else persona.build_prompt()
    assert "mean or kind to you" in text
    assert "everyday interactions" in text


def test_important_door_misses():
    assert im.candidate(
        "It matters a lot, please hold onto it") == "important"
    assert im.candidate(
        "Actually keep the pill reminder, the box isn't enough")
    assert im.candidate("My secret is I'm scared, don't tell anyone")
    assert im.candidate("Forget I said that, I was wrong") == "retire"
    assert im.candidate("That's not important, just a meme") is None


def test_learn_door_misses():
    assert learn.learn_ask_topic("Research why cats purr for me")
    assert learn.learn_ask_topic(
        "Look into why the moon looks bigger near the horizon")
    assert learn.learn_ask_topic("Look up how bees communicate")
    assert learn.learn_ask_topic("Don't learn about that") is None


def test_opinion_grounding(tmp_path):
    pl.observe_turn("A man was mean to me, my sister stood up for me",
                    is_owner=True, base=tmp_path)
    g = pl.opinion_grounding(
        "what is your opinion of my sister, and of that man?",
        base=tmp_path)
    assert "mean to me" in g and "Do NOT" in g
    assert pl.opinion_grounding("what is the capital of France?",
                                base=tmp_path) == ""
