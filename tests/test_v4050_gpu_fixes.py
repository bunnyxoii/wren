"""V40.50 regressions from the V40.49 GPU test (233/247)."""
from tools import history_search as hs
from tools import known_topic_guard as kg
from tools import persona
from tools import capabilities as capmod

FILLER = ("The harbour log lists tides, rope stores, lantern "
          "oil, gull counts and the price of salt fish, page "
          "after page of ordinary detail. ")

def test_huge_part_fact_survives_excerpt():
    turn = (FILLER * 6 + "Its cargo shed holds copper bells "
            "waiting for a buyer. " + FILLER * 6)
    out = hs._excerpt(turn, {"cargo", "shed", "harbour"})
    assert "copper bells" in out
    assert len(out) <= 380

def test_search_turns_excerpts_buried_fact():
    turns = [{"speaker": "owner", "date": "2027-01-01",
              "text": FILLER * 6 + "The gale tore the roof "
              "off the lifeboat house. " + FILLER * 6}]
    found = hs.search_turns(turns, "what did the gale do "
                            "to the lifeboat house")
    assert found and "lifeboat" in found[0]["text"]

def test_guard_fallback_never_echoes_question():
    reply = "Mara is your cousin and promised to pay."
    user = "What did I tell you about my houseplants?"
    grounded = [user, "Mara mocked my coat. What did I "
                "tell you about my houseplants and my "
                "favourite fern?"]
    out, fired, _ = kg.guard_reply(reply, user, grounded)
    assert fired
    assert "What did I tell you" not in out

def test_guard_fallback_uses_overlapping_grounded():
    reply = "Mara is your cousin."
    user = "Tell me about Mara and the clinic letter"
    grounded = [user, "Mara helped carry the bags. The "
                "clinic letter is in a green envelope."]
    out, fired, _ = kg.guard_reply(reply, user, grounded)
    assert "clinic" in out or "Mara helped" in out

def test_persona_general_knowledge_all_tiers():
    for tier in ("low", "mid", "high"):
        caps = capmod.build_capabilities_summary(
            {}, compact=(tier == "low"))
        txt = persona.build_prompt(tier=tier, capabilities=caps)
        assert "only know what you were told" in txt, tier
    caps = capmod.build_capabilities_summary({})
    assert len(persona.build_prompt(tier="mid",
                                    capabilities=caps)) < 6000
    caps_low = capmod.build_capabilities_summary({}, compact=True)
    assert len(persona.build_prompt(tier="low",
                                    capabilities=caps_low)) < 2800
