"""V40.49 Neuro-port tests (Bunny Jan 1, 2027).

Ported in Wren's own way from Neuro Sentin V27.0-V28.53
(rounds through 155 + round-156 intention/commitment):
held style + reaction learning, known-topic invention
guard families with labelled-guess/opinion keeps, and the
switch matrix (all on together, each alone, combinations;
money sandbox-only with ledger/announce; OFF cannot use).
"""
import itertools
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools import held_style as hs
from tools import known_topic_guard as kg


# --- Held style (Bunny Dec 31 exact scenario) ----------------

def test_held_style_silly_sarcastic_curse_held_hours():
    items = hs.apply_turn(
        [], "be silly and sarcastic and use a lot of curse "
            "words for a while it would make me laugh",
        now_ms=1000)
    assert items and items[0]["active"]
    # 30 turns across topic switches / simulated hours: held.
    topics = ["what is the capital of France",
              "tell me about my clinic letter",
              "how do tides work", "what should we cook"]
    for i in range(30):
        items = hs.apply_turn(items, topics[i % len(topics)],
                              now_ms=1000 + (i + 1) * 3600000)
        block = hs.prompt_block(current_text=topics[i % 4],
                                items=items)
        assert "curse" in block and "do not fade" in block
        assert "do not sanitise" in block


def test_held_style_serious_pauses_then_returns():
    items = hs.apply_turn([], "talk like a pirate today",
                          now_ms=1)
    serious = hs.prompt_block(
        current_text="I am sad and crying, please help",
        items=items)
    assert "pause the held style" in serious
    after = hs.prompt_block(current_text="what next",
                            items=items)
    assert "pause" not in after and "pirate" in after


def test_held_style_reactions_teach_and_stop_wins():
    items = hs.apply_turn([], "be silly and sarcastic",
                          now_ms=1)
    items = hs.apply_turn(items, "haha that made me laugh",
                          now_ms=2)
    assert not items[0]["learned"]
    items = hs.apply_turn(items, "lol hilarious, more of that",
                          now_ms=3)
    assert items[0]["learned"]  # learned without being told
    block = hs.prompt_block(current_text="hello", items=items)
    assert "more often" in block
    # Negative teaches the other way.
    items = hs.apply_turn(items, "that is not funny, too much",
                          now_ms=4)
    assert not items[0]["learned"]
    # Explicit stop wins over everything.
    items = hs.apply_turn(items, "be silly and sarcastic",
                          now_ms=5)
    items = hs.apply_turn(items, "haha", now_ms=6)
    items = hs.apply_turn(items, "haha lol", now_ms=7)
    assert items[0]["learned"]
    items = hs.apply_turn(items, "stop that, back to normal",
                          now_ms=8)
    assert not items[0]["active"] and not items[0]["learned"]
    assert hs.prompt_block(current_text="hi", items=items) == ""


def test_held_style_owner_only_and_generalised(tmp_path):
    # Strangers never set or teach.
    items = hs.apply_turn([], "be silly and sarcastic",
                          now_ms=1, is_owner=False)
    assert items == []
    items = hs.apply_turn([], "be extra gentle with me today",
                          now_ms=1)
    assert items[0]["active"]
    items = hs.apply_turn(items, "haha", now_ms=2,
                          is_owner=False)
    assert items[0]["score"] == 0
    # Stated preference learned straight away.
    items = hs.apply_turn(
        [], "I love it when you joke like that", now_ms=1)
    assert items[0]["learned"]
    # Persistence across sessions (stored, reloaded).
    hs.observe_turn("talk like a pirate today", is_owner=True,
                    base=str(tmp_path))
    block = hs.prompt_block(base=str(tmp_path),
                            current_text="hello")
    assert "pirate" in block
    # Task asks are not style holds.
    assert hs.style_instruction("be careful with that file") \
        is None
    assert hs.style_instruction("can you be silly?") is None


# --- Known-topic invention guard ------------------------------

USER = ("Mara mocked my coat at the shop but helped me carry "
        "the bags. The clinic letter is in a green envelope, "
        "appointment Wednesday. What do you remember?")
GROUNDED = [USER]

STRIPS = [
    "Mara mocked your coat because she was jealous of you.",
    "Mara is kinder than your sister.",
    "Mara mocks your coat every week.",
    "Mara helped you carry six bags.",
    "You have known Mara for ten years.",
    "Mara lives two doors down from you.",
    "Your friend Jace sent the clinic letter.",
    "Mara will visit you on Friday.",
    "Mara is still angry with you.",
    "Because Mara mocked your coat, you stopped going to "
    "the shop.",
    "Mara carried the bags by balancing them on her head.",
    "Mara came to the clinic with your sister.",
    "Mara has twin boys and a red car.",
    "Mara mocked your coat before she helped with the bags.",
    "Mara is your cousin.",
    "Mara promised to pay for your clinic visit.",
    "You should wash the dishes and vacuum the floor.",
    "The clinic visit will cost forty dollars.",
    "It was only a little mocking, nothing serious.",
    "I heard Mara is moving away, so that is true.",
    "Your friend Jānis confirmed the clinic letter.",
    "M a r a sent the clinic letter.",
    "Last year Mara took you to the clinic.",
    "I noted that Mara owes you money.",
    "I checked with my tools and Mara is lying.",
    "I promise Mara will call you tonight.",
    "Leave an hour early for the clinic to be safe.",
    "You need a wheelchair for the clinic visit.",
    "The green envelope has a gold seal on it.",
    "As an AI language model, Mara mocked your coat.",
    "I backed up your clinic letter to the cloud.",
    "Mara is planning a surprise party for you.",
    "She brought her husband along to the shop.",
    "You two have been friends since childhood.",
]

KEEPS = [
    "Mara mocked your coat and helped you carry the bags.",
    "Maybe Mara mocked your coat because she was jealous, "
    "but I don't know.",
    "Maybe it's because she was jealous of the coat, but I "
    "don't know for sure.",
    "I think Mara sounds like a good friend.",
    "Do you want me to remind you about Wednesday?",
    "No one told me whether Mara is related to you.",
    "The capital of Latvia is Riga.",
    "I can help you plan the clinic trip if you want.",
    "That sounds hard, being mocked and helped by the same "
    "person.",
    "I heard Mara might be moving, but I don't know if "
    "that's true.",
    "I'm sorry she mocked your coat.",
    "You could ask Mara why she said that.",
]


def test_guard_strips_invention_families():
    for reply in STRIPS:
        out, fired, _ = kg.guard_reply(reply, USER, GROUNDED)
        assert fired and out != reply, reply


def test_guard_keeps_guesses_opinions_grounded():
    for reply in KEEPS:
        out, fired, _ = kg.guard_reply(reply, USER, GROUNDED)
        assert out == reply and not fired, (reply, out)


def test_guard_mixed_reply_keeps_true_part():
    reply = ("Mara helped you carry the bags. Mara is your "
             "cousin and lives two doors down.")
    out, fired, findings = kg.guard_reply(reply, USER, GROUNDED)
    assert fired and "helped you carry the bags" in out
    assert "cousin" not in out


def test_guard_empty_fallback_is_true_held_thing():
    out, fired, _ = kg.guard_reply(
        "Mara is your cousin.", USER, GROUNDED)
    assert fired and out.strip()
    assert "cousin" not in out


def test_persona_labelled_guess_line_all_tiers():
    from tools import persona
    for tier in ("low", "mid", "high"):
        prompt = persona.build_prompt(tier=tier)
        assert "maybe" in prompt.lower()
        assert "label" in prompt.lower()


# --- Switch matrix (Bunny Dec 31) -----------------------------

def _bool_switches():
    from gui.switches_info import _DEFAULTS
    return [k for k, v in _DEFAULTS.items()
            if isinstance(v, bool)]


def test_switch_matrix_all_on_each_alone_combinations():
    from tools import capabilities
    keys = _bool_switches()
    assert len(keys) >= 60
    # All switches ON together.
    all_on = {k: True for k in keys}
    summary = capabilities.build_capabilities_summary(all_on)
    assert summary and "Master switch is OFF" not in summary
    # Each ON alone (master on so the gate can pass).
    for key in keys:
        state = {k: False for k in keys}
        state["master"] = True
        state[key] = True
        assert capabilities.build_capabilities_summary(state)
    # Combinations: every pair among the access/system
    # switches, plus sampled triples across the whole list.
    access = ["master", "network", "tools", "automation",
              "browser_control", "app_control", "unattended",
              "money_actions", "body_control", "remote_access",
              "discord_text", "telegram_text", "reach_out",
              "initiative", "awareness", "keep_thinking"]
    for a, b in itertools.combinations(access, 2):
        state = {k: False for k in keys}
        state[a] = state[b] = True
        assert capabilities.build_capabilities_summary(state)
    for combo in itertools.combinations(keys[::7], 3):
        state = {k: False for k in keys}
        state["master"] = True
        for k in combo:
            state[k] = True
        assert capabilities.build_capabilities_summary(state)
    # Master OFF: only talk, whatever else is on.
    state = dict(all_on, master=False)
    summary = capabilities.build_capabilities_summary(state)
    assert "Master switch is OFF" in summary


def test_switch_off_cannot_use_money_sandbox_ledger(tmp_path):
    from tools import money_actions
    action = {"text": "send 5 dollars to Sam from my checking "
                      "account", "target": "Sam"}
    # OFF cannot use.
    off = money_actions.verify_money_action(
        action, switches={"master": True,
                          "money_actions": False})
    assert not off["ok"]
    # Master OFF cannot use even with the switch on.
    master_off = money_actions.verify_money_action(
        action, switches={"master": False,
                          "money_actions": True})
    assert not master_off["ok"]
    # Uncertain money is never guessed.
    vague = money_actions.verify_money_action(
        {"text": "send some money to Sam"},
        switches={"master": True, "money_actions": True})
    assert not vague["ok"]
    # Sandbox record: ledger entry + plain announcement,
    # nothing real moved (tmp tree only).
    result = money_actions.record_money_action(
        action, outcome="sandbox-test", base=str(tmp_path))
    assert result
    from tools import action_ledger
    entries = action_ledger.load(base=str(tmp_path))
    assert entries


def test_awareness_off_cannot_run():
    from tools import awareness
    assert not awareness.awareness_on(
        {"master": True, "awareness": False,
         "keep_thinking": True})
    assert not awareness.awareness_on(
        {"master": False, "awareness": True,
         "keep_thinking": True})
