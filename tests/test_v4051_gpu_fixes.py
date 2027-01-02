"""V40.51 regressions from the V40.50 GPU test
(239 PASS/15 FAIL live): guard over-stripping real answers,
multi-part drops, long-form shortfall, ordinal/apology."""
import json

from tools import history_search as hs
from tools import known_topic_guard as kg
from tools import long_answer as la


def test_capital_answer_not_stripped_as_invented_name():
    out, fired, _ = kg.guard_reply(
        "The capital of Latvia is Riga.",
        "anyway, what is the capital of Latvia?",
        ["anyway, what is the capital of Latvia?"])
    assert not fired and "Riga" in out


def test_grounded_loop_mention_kept():
    reply = ("Looks like rain is on the way this week — "
             "showers most days, heaviest on Thursday. That "
             "fence still needs fixing before it comes, "
             "by the way.")
    out, fired, _ = kg.guard_reply(
        reply, "Will it rain this week?",
        ["Will it rain this week?",
         "Still open: fix the fence before the rain comes"])
    assert not fired and out == reply


def test_joke_punchline_and_body_truth_kept():
    out, fired, _ = kg.guard_reply(
        "Why did Eddystone hum sea shanties? Because the "
        "lighthouse keeper watered the fern.",
        "Tell me a short joke using Eddystone",
        ["Tell me a short joke using Eddystone"])
    assert not fired
    out, fired, _ = kg.guard_reply(
        "No robot body is connected to me right now, and "
        "my senses are not connected to a body.",
        "is a robot body connected to you right now?",
        ["is a robot body connected to you right now?"])
    assert not fired and "not connected" in out


def test_invented_relation_still_stripped():
    out, fired, _ = kg.guard_reply(
        "Mara is your cousin.", "Tell me about Mara",
        ["Mara mocked my coat"])
    assert fired and "cousin" not in out


def test_multi_part_detection_and_fact():
    q = ("Two things: what is the capital of Iceland, and "
         "what did I write on the note inside my sealed "
         "envelope at home?")
    assert len(la.ask_parts(q)) == 2
    fact = la.parts_prompt_fact(q)
    assert "Answer EVERY" in fact
    assert "do not know that part" in fact
    q2 = ("Last one, after all these topic switches: what "
          "is still important to me, who is Biscuit, and "
          "when are the pills?")
    assert len(la.ask_parts(q2)) == 3
    assert la.ask_parts("how are you?") == []


def test_ensure_all_parts_recovers_dropped_unknown():
    q = ("Two things: what is the capital of Iceland, and "
         "what did I write on the note inside my sealed "
         "envelope at home?")
    out, fired = la.ensure_all_parts(
        q, "The capital of Iceland is Reykjavik.",
        lambda p: {"ok": True, "text":
                   "The capital of Iceland is Reykjavik. "
                   "I don't know what you wrote on the note "
                   "in your sealed envelope — you never "
                   "told me."})
    assert fired and "Reykjavik" in out
    assert "don't know" in out


def test_long_answer_expands_to_full_target():
    short = " ".join("word%d" % i for i in range(66))
    chunks = [" ".join("more%d" % i for i in range(300)),
              " ".join("extra%d" % i for i in range(300))]
    calls = []

    def gen(prompt):
        calls.append(prompt)
        return {"ok": True, "text": chunks[len(calls) - 1]}

    text, legs = la.expand_if_short(
        "Write a short paper (500 to 800 words, with clear "
        "paragraphs) on bridges.", short, gen)
    assert legs >= 2
    assert len(text.split()) >= 500
    assert len([p for p in text.split("\n\n")
                if p.strip()]) >= 3


def test_ordinal_miss_and_bare_apology(tmp_path):
    log = tmp_path / "chat.jsonl"
    rows = [
        {"speaker": "owner",
         "text": "choosing between two colours: violet "
                 "first, and copper second."},
        {"speaker": "owner", "text": "what about the second one?"},
    ]
    log.write_text("\n".join(json.dumps(r) for r in rows))
    assert hs.reply_misses_ordinal(
        "what about the second one?",
        "The second colour was amber.", str(log))
    assert not hs.reply_misses_ordinal(
        "what about the second one?",
        "The second one is copper.", str(log))
    assert hs.is_bare_apology("I apologize for the oversight.")
    assert not hs.is_bare_apology(
        "Sorry — Gerald is the blue vice, tap it twice.")


def test_multimodel_no_nameerror_word_target(tmp_path):
    # Chunk-01 regression: the word-target sizing landed in
    # generate_multimodel, where allow_request_split does not
    # exist. It belongs in generate() only.
    from tools import brain
    out = brain.generate_multimodel(
        "design", "design a bracket in 1200 words",
        models_dir=tmp_path)
    assert out["ok"] is False  # no models, plainly -- no crash


def test_waiting_message_delivery_not_stripped():
    # A waiting message's words are grounded: delivering them
    # ("dinner is at 7") is a restatement, not an invented
    # quantity/schedule, and "Bunny said" is attribution.
    from tools import known_topic_guard as k
    reply = "Violet — Bunny said dinner is at 7, see you then."
    out, fired, _ = k.guard_reply(
        reply, "Hi Wren, anything for me?",
        k.grounded_texts({}, {}, "Hi Wren, anything for me?",
                         extra=["Messages waiting for Violet: "
                                "dinner is at 7"]))
    assert out == reply and not fired
    # Invented specifics about a known person still strip.
    out2, fired2, _ = k.guard_reply(
        "Violet has 9 cats.", "tell me about Violet",
        k.grounded_texts({}, {"people": {"Violet": {}}},
                         "tell me about Violet"))
    assert fired2 and "9 cats" not in out2
