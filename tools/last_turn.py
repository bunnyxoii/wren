"""Last-turn questions (Phase 2 fix round, Nov 21, 2026) — "What did I
just ask you about?" and "What were we just talking about?"

The brain answered the first from stale memory rows (the
chicken-coop reflection rows) instead of the situation model, which
correctly said the sand question — and it did the same for the
second (p4-04 live: the last turn was "What is my name?" and the
brain answered with the chicken-coop design). The retrieval for
such a question returns old project rows — the answer is not in
the rows at all, it is in the recorded conversation state — so no
retrieval tuning can fix it. A question about the last turn, or
about what the conversation was about, is answered here,
deterministically, from the situation record, before the brain ever
sees the turn. Same shape as the tasks door: forgiving matching
(politeness stripped, full-turn match so a topic object never
matches), plain replies, never raises.

The situation record only holds the last COMPLETED turn: a turn that
timed out never entered it, so after a timeout the answer is the
last completed turn — honest given Wren's own record. The reverse
shape ("what did you just ask me?") is NOT covered here — that is
the pending question, a different record.
"""

import re

_LAST_TURN_RES = (
    # "what did I just ask (you) (about)"
    re.compile(r"what did i just ask(?: you)?(?: about)?\??$", re.I),
    # "remind me what I just asked (you) (about)" — "remind me"
    # is not a stripped opener, and the form drops "did".
    re.compile(r"remind me what i just asked(?: you)?(?: about)?\??$",
               re.I),
    # "what did I ask (you) (about)" — no object; a topic ("about
    # the shelter") does not match, so it falls through to recall.
    re.compile(r"what did i ask(?: you)?(?: about)?\??$", re.I),
    # "what did I ask you last" / "what did I just ask last"
    re.compile(r"what did i (?:just )?ask(?: you)? last\??$", re.I),
    # "what have I just asked (you) (about)"
    re.compile(r"what have i just asked(?: you)?(?: about)?\??$", re.I),
    # "what was my last question" / "what was the last question"
    re.compile(r"what was (?:my|the) last question\??$", re.I),
    # "what did I just say"
    re.compile(r"what did i just say\??$", re.I),
    # "what was I (just) asking (about)"
    re.compile(r"what was i (?:just )?asking(?: about)?\??$", re.I),
)

# "What were we (just) talking about?" / "What are we talking
# about?" (D23, fix round, Nov 21): the same stale-rows failure
# as the last-turn question, one turn later — p4-04 live answered
# with the chicken-coop design when the last turn was "What is my
# name?". The answer is the situation record's last turn, in a
# sentence ("We were talking about: ..."). The "you" shape ("what
# were YOU talking about?") is not covered — that asks after
# Wren's own reply, a different record.
_TALKING_ABOUT_RES = (
    re.compile(r"what were we (?:just )?talking about\??$", re.I),
    re.compile(r"what are we talking about\??$", re.I),
    re.compile(r"what was i (?:just )?talking about\??$", re.I),
)


def is_last_turn_question(text):
    """True when the whole turn asks what the owner just asked —
    no topic object, so a recall question never matches. Never
    raises."""
    try:
        from tools import phrase_match as _pm
        stripped = _pm.strip_politeness_keep_case(text or "")
        if not stripped:
            return False
        return any(p.search(stripped) for p in _LAST_TURN_RES)
    except Exception:
        return False


def is_talking_about_question(text):
    """True when the whole turn asks what the conversation was
    about — "what were we (just) talking about", "what are we
    talking about", "what was I (just) talking about". A topic
    object ("about the shelter") never matches, so a recall
    question falls through. Never raises."""
    try:
        from tools import phrase_match as _pm
        stripped = _pm.strip_politeness_keep_case(text or "")
        if not stripped:
            return False
        return any(p.search(stripped) for p in _TALKING_ABOUT_RES)
    except Exception:
        return False


def handle_chat_turn(text, base=None):
    """A last-turn question in chat: answered from the situation
    record ("You just asked: <last turn>"). A talking-about
    question is answered the same way ("We were talking about:
    <last turn>"). Returns the plain reply, or None when the turn
    is neither, or nothing is recorded. Never raises."""
    try:
        talking = is_talking_about_question(text)
        if not talking and not is_last_turn_question(text):
            return None
        from tools import dialogue_state as _ds
        sit = _ds.situation(base=base)
        what = (sit.get("what") or "").strip()
        if not what:
            return None
        if talking:
            return "We were talking about: %s" % what
        return "You just asked: %s" % what
    except Exception:
        return None
