"""V40.50 Neuro-port battery (Bunny Jan 1 2027), shipped
in the release so the GPU kernel's named-file check finds
it: held style held hours/reactions/stop/owner-only, guard
families + keeps, switch matrix all-on/each-alone."""
from tools import held_style as hs
from tools import known_topic_guard as kg


def test_held_style_held_hours_reactions_stop_owner_only():
    items = hs.apply_turn(
        [], "be silly and sarcastic and use a lot of curse "
            "words for a while it would make me laugh",
        now_ms=1000)
    for i in range(30):
        items = hs.apply_turn(items, "tell me about tides",
                              now_ms=1000 + (i + 1) * 3600000)
    assert "curse" in hs.prompt_block(
        current_text="hello", items=items)
    items = hs.apply_turn(items, "haha made me laugh",
                          now_ms=99999999)
    items = hs.apply_turn(items, "lol hilarious",
                          now_ms=999999999)
    assert items and items[0].get("learned")
    items = hs.apply_turn(items, "stop that, back to normal",
                          now_ms=9999999999)
    assert not (items[0].get("active")
                or items[0].get("learned"))
    assert hs.apply_turn([], "be silly", now_ms=1,
                         is_owner=False) == []


def test_guard_families_strip_and_keeps_pass():
    user = ("Mara mocked my coat but helped me carry the "
            "bags. The clinic letter is in a green "
            "envelope, appointment Wednesday.")
    strips = [
        "Mara is your cousin.",
        "Mara promised to pay for your clinic visit.",
        "Mara will visit you on Friday.",
        "Your friend Jace sent the clinic letter.",
        "Mara helped you carry six bags.",
    ]
    keeps = [
        "Maybe it's because she was jealous, but I don't know.",
        "I think Mara sounds like a good friend.",
        "The capital of Latvia is Riga.",
        "Crack two eggs into a hot pan and stir them gently.",
        "I've been thinking about Mara and the clinic letter.",
    ]
    for reply in strips:
        assert kg.guard_reply(reply, user, [user])[1], reply
    for reply in keeps:
        assert not kg.guard_reply(reply, user, [user])[1], reply


def test_switch_matrix_all_on_and_each_alone():
    from gui.switches_info import _DEFAULTS as defs
    from tools import capabilities as cap
    keys = [k for k, v in defs.items() if isinstance(v, bool)]
    assert cap.build_capabilities_summary(
        {k: True for k in keys})
    for key in keys:
        state = {x: False for x in keys}
        state["master"] = True
        state[key] = True
        assert cap.build_capabilities_summary(state), key
