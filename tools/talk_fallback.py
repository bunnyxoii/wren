"""The talk-path fallback layer for Wren PC (Nov 15, 2026,
Stage 2) — the pieces both talk paths (main.py, gui/chat.py)
share, so the two copies cannot drift apart.

- YES_PHRASES / NO_PHRASES: the answers to a confirming
  question ("Did you mean ...?"). Only whole-turn answers
  count — "yes, open Chrome" is a new turn, not a yes.
- fuzzy_fallback(text, run, base): what runs when no
  deterministic door claimed the turn. Two layers, cheapest
  first (the research cascade, in deterministic form):
  1. Garbled proactive phrase: find_phrase_fuzzy over the
     proactive phrases. Distance 1 acts at once ("tock
     more" -> "talk more"); distance 2 asks first and
     stores the question in the dialogue state, so a "yes"
     next turn runs it.
  2. A typo'd door verb at the start of the turn ("dawr a
     cat", "remnd me tomorrow...", "trun on voice", "opne
     notepad") and typo'd time words in a reminder
     ("tomorow", "tonite"): the closed verb vocabulary is
     corrected at edit distance 1-2 (a swapped pair
     inside the verb is two edits) when the rest of the turn has the door's shape, and
     the corrected turn runs through the doors. Without
     this the action silently never happens and the brain
     chats as if it had.
  3. Paraphrase: score_paraphrase over the authored intents
     (plus her taught aliases). The "act" band acts at once;
     the "confirm" band asks first, same as above.
  ``run`` is a callable taking a canonical command and
  returning its reply (or None). The fallback returns
  (reply, acted_text): acted_text is the canonical that ran,
  or None when the fallback only asked a question — an ask
  is not an action, so the caller records nothing for it.
  Never raises.
"""

# Whole-turn answers to "Did you mean ...?" — kept tight
# on purpose: "yeah, do that" is a new turn, not a yes.
YES_PHRASES = (
    "yes", "yeah", "yep", "yes please", "please yes",
    "go ahead", "do it", "that's right", "that's it",
    "correct", "you got it",
)
NO_PHRASES = (
    "no", "nope", "no thanks", "not that", "no, not that",
    "wrong", "that's wrong", "not what i meant",
)


# Door verbs a typo can hide, each with the shape the rest
# of the turn must have for the correction to be safe. The
# shape guard is the anti-false-positive half: "point a
# sunset" correcting to "paint a sunset" is the owner being
# understood; a bare distance-1 word with no door shape
# after it is just a word.
_TYPO_VERBS = {
    "draw": ("a", "an", "me", "the"),
    "paint": ("a", "an", "me", "the"),
    "sketch": ("a", "an", "me", "the"),
    "write": ("a", "an", "me", "about"),
    "remind": ("me",),
    "turn": ("on", "off"),
    "open": None,  # any following word: an app name follows
}
_TYPO_TIME_WORDS = ("tomorrow", "tonight", "morning")
# Spellings distance alone cannot reach ("tonite" is 3 edits
# from "tonight") that are still plainly the same word.
_TYPO_TIME_ALIASES = {
    "tonite": "tonight", "tomorow": "tomorrow",
    "tommorow": "tomorrow", "tomarrow": "tomorrow",
    "mornin": "morning",
}


def _typo_corrected_turn(text):
    """The turn with a typo'd leading door verb (and, in a
    reminder, typo'd time words) corrected, or None when
    there is no safe correction. Distance 1-2, first
    letter must match, exactly one candidate verb. The
    owner's other words are never touched. Never raises."""
    try:
        import re as _re
        from tools import phrase_match as _pm
        clean = _pm.strip_politeness_keep_case(text or "")
        words = clean.split()
        if len(words) < 2:
            return None
        first = words[0].lower().strip(".,!?")
        second = words[1].lower().strip(".,!?")
        corrected = None
        if first in _TYPO_VERBS:
            corrected = clean
        else:
            # Distance 2 as well as 1: a swapped pair inside
            # the verb ("dawr" for "draw") is two edits, and
            # the shape guard plus a unique candidate is what
            # keeps it safe.
            cands = [v for v, shape in _TYPO_VERBS.items()
                     if _pm._fuzzy_word_distance(first, v)
                     in (1, 2)
                     and (shape is None or second in shape)]
            if len(cands) != 1:
                return None
            corrected = cands[0] + clean[len(words[0]):]
        # Time words inside a reminder: "remind me tomorow"
        # names no day the tracker knows, so the reminder
        # silently never lands. Correct distance-1 time
        # words anywhere in a remind turn, nothing else.
        if corrected.split()[0].lower() == "remind":
            out = []
            changed = corrected != clean
            for w in corrected.split():
                bare = w.lower().strip(".,!?")
                fix = ([_TYPO_TIME_ALIASES[bare]]
                       if bare in _TYPO_TIME_ALIASES else
                       [t for t in _TYPO_TIME_WORDS
                        if bare != t
                        and _pm._fuzzy_word_distance(bare, t)
                        == 1])
                if len(fix) == 1:
                    out.append(fix[0])
                    changed = True
                else:
                    out.append(w)
            if not changed:
                return None
            corrected = " ".join(out)
        return corrected if corrected != clean else None
    except Exception:
        return None


def fuzzy_fallback(text, run, base=None):
    """The fallback for a turn no door claimed. Returns
    (reply, acted_text_or_None). Never raises."""
    try:
        from tools import dialogue_state as _ds
        from tools import paraphrase as _para
        from tools import phrase_match as _pm
        from tools import proactive_state as _ps
        # 1. Garbled proactive phrase ("tock more").
        found = _pm.find_phrase_fuzzy(
            text, _ps.all_proactive_phrases(), topic_guard=True)
        if found is not None:
            phrase, _s, _e, dist = found
            canon = _ps.canonical_for_phrase(phrase)
            if canon is None:
                return None, None
            if dist <= 1:
                reply = run(canon)
                if reply is None:
                    return None, None
                return reply, canon
            _ds.set_pending(
                "fuzzy", "Did you mean %r?" % phrase, canon,
                heard=text or "", base=base)
            return "Did you mean %r?" % phrase, None
        # 2. Garbled switch name ("turn on voic"). The flip
        # door itself only matches exact names, so a garbled
        # name falls through to here. The vocabulary is
        # closed (the switch list), distance 1 acts at once,
        # distance 2 asks first. A corrected turn that names
        # a never-flippable switch still hits the flip door's
        # plain refusal — nothing is flipped by guessing.
        from tools import switch_flip as _flip
        _clean = _pm.strip_politeness_keep_case(text or "")
        _fm = _flip._FLIP_RE.search(_clean)
        if _fm is not None and not _pm.negated_before(
                _clean, _fm.start()):
            _name_text = _clean[_fm.end():].strip(
                " \t,;:.").strip()
            if _name_text:
                _names = set()
                for _k, _l in _flip._switch_entries():
                    _names |= _flip._match_names(_k, _l)
                _found = _pm.find_phrase_fuzzy(
                    _name_text, sorted(_names), topic_guard=False)
                if _found is not None:
                    _phrase, _s2, _e2, _dist = _found
                    _corrected = (_clean[:_fm.end()] + " " +
                                  _phrase).strip()
                    if _dist <= 1:
                        _reply = run(_corrected)
                        if _reply is None:
                            return None, None
                        return _reply, _corrected
                    _ds.set_pending(
                        "fuzzy",
                        "Did you mean %r?" % _corrected,
                        _corrected, heard=text or "", base=base)
                    return "Did you mean %r?" % _corrected, None
        # 2b. A typo'd door verb / reminder time word (Dec
        # 19: "dawr a cat", "remnd me tomorow..."). The
        # corrected turn runs through the doors; if no door
        # claims it either, the turn carries on as chat —
        # the correction never invents an action on its own.
        _corrected = _typo_corrected_turn(text)
        if _corrected is not None:
            _reply = run(_corrected)
            if _reply is not None:
                return _reply, _corrected
        # 3. Paraphrase of a known intent.
        scored = _para.score_paraphrase(text, base=base)
        if scored is not None:
            canon, _score, _margin, band = scored
            if band == "act":
                reply = run(canon)
                if reply is None:
                    return None, None
                return reply, canon
            _ds.set_pending(
                "paraphrase", "Did you mean %r?" % canon, canon,
                heard=text or "", base=base)
            return "Did you mean %r?" % canon, None
        return None, None
    except Exception:
        return None, None
