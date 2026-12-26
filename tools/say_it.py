"""Say it like a person (Wren V40.7, Slice 2).

The one rule this module exists for: ONLY THE BRAIN produces spoken
words. Filters, checkers, pickers, and watchers produce FACTS and
CONTEXT — never sentences for chat. This module turns facts into a
prompt the brain answers in its own words, and turns the brain's
answer into chat words (or silence, when the brain has nothing to
say).

A sight becomes a THOUGHT first; only a thought worth speaking
becomes speech. A change TRIGGERS thinking, not speaking:
change -> think -> maybe speak. Wren speaks about something it sees
ONLY when (1) it does not understand something, (2) it needs help,
or (3) it genuinely wants to talk about it — never just because
something changed or appeared.

Pure Python, stdlib only. No model calls here: the caller supplies
``generate_fn(prompt)`` (``tools.brain.generate`` in production, a
stub in tests). A failed or empty generation is silence, never a
canned line.
"""

import re

# The three triggers for speaking about something seen (Bunny, V40.7).
SIGHT_TRIGGERS = (
    "does not understand something",
    "needs help",
    "genuinely wants to talk about it",
)

# What every phrasing prompt tells the brain, in the same words:
# speak like a person, only when it is genuinely worth saying.
_SPEAK_LIKE_A_PERSON = (
    "Say it in your own words, the way a person would say it to "
    "someone they live with — plain, warm, and short. Never narrate "
    "like a machine, never read a description out loud, and never "
    "announce that you are about to speak. If it is not genuinely "
    "worth saying out loud, reply with nothing at all."
)

# One prompt shape per kind of fact. Each prompt carries the facts
# and the instruction; the words themselves are always the brain's.
_PROMPTS = {
    "sight": (
        "You just noticed this: {facts}\n"
        "You speak about something you see only when you do not "
        "understand it, when you need help with it, or when you "
        "genuinely want to talk about it — never just because it "
        "changed or appeared.\n" + _SPEAK_LIKE_A_PERSON),
    "curiosity": (
        "Something you are curious about: {facts}\n"
        "Ask about it in your own words, like a person who is "
        "genuinely curious — only if you really want to know.\n"
        + _SPEAK_LIKE_A_PERSON),
    "heartbeat": (
        "Something you noticed while checking on things: {facts}\n"
        "Mention it in your own words if it matters to the person "
        "you live with, and only then.\n" + _SPEAK_LIKE_A_PERSON),
    "not_important": (
        "The person you live with just told you this is not "
        "important right now: {facts}\n"
        "Ask what IS important now, or whether they would rather "
        "talk about or do something else instead — in your own "
        "words, like a person would.\n" + _SPEAK_LIKE_A_PERSON),
    "resume": (
        "There is a half-finished job waiting: {facts}\n"
        "Ask in your own words whether to carry on with it.\n"
        + _SPEAK_LIKE_A_PERSON),
    "task_done": (
        "A task list just finished: {facts}\n"
        "Give a short, natural summary in your own words, like a "
        "person telling someone what got done — no lists, no "
        "report, just the shape of it.\n" + _SPEAK_LIKE_A_PERSON),
    "what_doing": (
        "Someone just asked what you are doing right now. The "
        "facts are: {facts}\n"
        "Answer in your own words, like a person would — say "
        "what you are doing and how much is left, or just say "
        "what you are up to if you are not doing anything. "
        "Never give a status report, never list steps, never "
        "sound like a machine reading a log.\n"
        + _SPEAK_LIKE_A_PERSON),
    "door_result": (
        "The owner asked: {facts}\n"
        "Explain what was found or done in your own words, "
        "like a person telling them — never read a report "
        "out loud, never use a label or a template. Keep "
        "every fact exactly: every number, amount, date, "
        "name, link, and quoted word stays as it is, nothing "
        "dropped and nothing invented. If the facts ask the "
        "owner a question or offer a choice, keep asking it.\n"
        + _SPEAK_LIKE_A_PERSON),
    "fallback": (
        "You were asked something and you have no reply to give "
        "right now. Say so in your own words, briefly and "
        "plainly — or say nothing at all if silence fits better.\n"
        + _SPEAK_LIKE_A_PERSON),
}


def phrase_prompt(kind, facts):
    """The prompt that asks the brain to phrase ``facts`` (plain
    text) in its own words. ``kind`` is one of the keys of
    ``_PROMPTS``; an unknown kind is phrased as a sight. Never
    raises: a bad kind or empty facts still yields a prompt that
    asks the brain to say something only if it is worth saying."""
    try:
        facts = " ".join(str(facts or "").split()) or "nothing in particular"
    except Exception:
        facts = "nothing in particular"
    try:
        template = _PROMPTS.get(str(kind) or "sight") or _PROMPTS["sight"]
    except Exception:
        template = _PROMPTS["sight"]
    try:
        return template.format(facts=facts)
    except Exception:
        return _PROMPTS["sight"].format(facts=facts)


def strip_reasoning_tags(text):
    """Drop a reasoning model's thinking markup from ``text``.
    Reasoning brains (Qwen3 and friends) wrap their private
    thinking in <think>...</think> blocks; that markup is never
    spoken words and never stored — it is thinking out loud that
    the owner must never see. Removes paired blocks, an unclosed
    opening tag (and everything after it), and stray closing
    tags. Returns the cleaned text stripped, or \"\" when nothing
    usable is left. Never raises."""
    try:
        text = str(text or "")
    except Exception:
        return ""
    try:
        text = re.sub(r"<think(?:ing)?>.*?</think(?:ing)?>",
                      "", text, flags=re.I | re.S)
        text = re.sub(r"<think(?:ing)?>.*$", "", text, flags=re.I | re.S)
        text = re.sub(r"</think(?:ing)?>", "", text, flags=re.I)
        text = text.strip()
        # V40.37: thinking brains sometimes leave a lone stray
        # token on its own first line before the real reply
        # ("?", "-", a single CJK character — measured live on
        # the 14B). A one-character first line followed by more
        # text is an artifact, never the reply.
        text = re.sub(r"^\S\s*\n\s*\n", "", text)
        # V40.45 (GPU V40.44 thread14): "}\nOkay, let me think
        # through this. ..." — a lone brace/punctuation token
        # then reasoning narration, single newline, no blank
        # line. Strip the stray token and a leading reasoning
        # preamble sentence; the reply after it is the words.
        text = re.sub(r"^[{}()\[\]<>|~`^_=+*#/\\-]{1,3}\s*\n",
                      "", text)
        text = re.sub(
            r"^(?:okay|ok|alright|so|well)[,.]?\s+"
            r"(?:let me|let's|i need to|i should)\s+"
            r"(?:think|consider|work|figure)[^.\n]*\.\s*",
            "", text, flags=re.I)
        text = re.sub(
            r"^(?:let me think|thinking|reasoning)"
            r"(?: through this| about this|\.\.\.)?[:.]?\s+",
            "", text, flags=re.I)
        # V40.48 (GPU V40.47): untagged reasoning preamble —
        # "being Wren\n\nOkay, let's see. The user wants me
        # to answer two questions: ... First, the capital...
        # I know it's Reykjavik. But wait... Let me think...
        # Yes, Reykjavik is..." Strip a leading lowercase
        # fragment line, then reasoning-narration sentences
        # one by one while they match; the first sentence
        # that is not narration is the reply. Ordinary
        # replies ("Okay, that sounds good.") never match.
        text = re.sub(r"^[a-z][^.!?\n]{0,40}\n\s*\n", "", text)
        _narration = (
            r"(?:okay|ok|alright|so|well)[,.]?\s+"
            r"(?:let's see|let me|let's think|let's work|"
            r"i need to|i should|i'll think)\b[^.\n]*\.",
            r"the user (?:wants|is asking|asked|wants me|"
            r"is wondering)\b[^.\n]*\.",
            r"let me think[^.\n]*(?:\.\.\.|\.)",
            r"thinking (?:about|through) this\b[^.\n]*\.",
        )
        _after = (
            r"first,?\s+(?:the|i|let)\b[^.\n]*\.",
            r"i know (?:it'?s|that)\b[^.\n]*\.",
            r"but wait\b[^.\n]*\.",
            r"i should (?:make sure|check|verify)\b[^.\n]*\.",
            r"second,?\s+(?:the|i|let)\b[^.\n]*\.",
        )
        _stripped_any = False
        for _ in range(12):
            _hit = None
            for _pat in _narration + (_after if _stripped_any
                                     else ()):
                _m = re.match(_pat + r"\s*", text, flags=re.I)
                if _m:
                    _hit = _m
                    break
            if not _hit:
                break
            text = text[_hit.end():].lstrip()
            _stripped_any = True
            if not text:
                break
        # V40.48: an unasked trailing reminder/agenda list or
        # soak digest glued to a reply is door/internal text,
        # never the reply. A reply that IS the list (asked
        # for) is kept whole.
        text = re.sub(r"\n\s*Reminders:\s*\n(?:.*\n?)*$",
                      "", text)
        text = re.sub(r"\n\s*\[soak:[^\]]*\]\s*$", "", text)
        return text.strip()
    except Exception:
        return text.strip()


def phrase_with_brain(generate_fn, kind, facts):
    """Ask the brain, once, to phrase ``facts`` in its own words.
    Returns the brain's words stripped, or \"\" when the brain
    says nothing, fails, or gives back nothing usable. Silence is
    a real answer here — never a canned line. ``generate_fn`` takes
    a prompt string and returns a runner-style {\"ok\", \"text\"}
    dict (or a plain string). Reasoning markup (<think> blocks)
    is stripped before the words come back — thinking is never
    spoken. Never raises."""
    try:
        prompt = phrase_prompt(kind, facts)
    except Exception:
        return ""
    try:
        out = generate_fn(prompt)
    except Exception:
        return ""
    try:
        if isinstance(out, str):
            return strip_reasoning_tags(out)
        if isinstance(out, dict):
            if not out.get("ok", True):
                return ""
            return strip_reasoning_tags(out.get("text") or "")
    except Exception:
        return ""
    return ""


# --- Plain-speech check (for tests and guards) ----------------------

# Markers that never belong in something shown as Wren speaking:
# bracketed labels, "To Name:" headers, model names, error codes.
def has_canned_markers(text):
    """True when ``text`` carries a marker no spoken line should
    have: a bracketed label like \"[Stopped]\", a \"To Name:\"
    header, or a reasoning model's <think> markup. A plain
    sentence with a bracketed aside is still flagged — spoken
    words carry no labels at all. Never raises."""
    try:
        text = (text or "").strip()
    except Exception:
        return False
    if not text:
        return False
    if "[" in text or "]" in text:
        return True
    # Reasoning markup is thinking, never spoken words.
    lowered = text.lower()
    if "<think" in lowered or "</think" in lowered:
        return True
    # "To Bunny: ..." — a label header, not a sentence.
    if text.startswith("To ") and ":" in text.split("\n")[0][:40]:
        return True
    return False


def addresses_by_name_naturally(text, name):
    """True when ``name`` appears inside ``text`` as part of a
    sentence — \"Bunny, I like that\" — and not as a \"To Bunny:\"
    label header. Never raises."""
    try:
        text = (text or "").strip()
        name = (name or "").strip()
    except Exception:
        return False
    if not text or not name:
        return False
    if has_canned_markers(text):
        return False
    return name in text


# --- Door results: door finds it, brain explains it (V40.28) -----
# The chokepoint every major door handler's result goes through
# before it is shown as Wren speaking. The door's canned wording
# is FACTS for the brain, not the reply: the brain explains it in
# its own words by default. The canned wording itself is shown
# only as a labelled fallback when the brain is unavailable or
# its explanation drops a fact that must never be lost (a
# number, an amount, a link, the question being asked). Long or
# exact results (lists, file contents, citations) are never
# rephrased away: the brain adds a short own-words lead-in and
# the exact result follows verbatim.

DOOR_FALLBACK_LABEL = "Plain result (my brain could not explain it just now):"
_EXACT_CHARS = 1200
_EXACT_LINES = 12
_SALIENT_RE = re.compile(
    r"https?://\S+|\S+@\S+\.\S+|\$?\d[\d,]*(?:\.\d+)?%?")


def _salient_tokens(text):
    """Numbers, amounts, links and addresses that an explanation
    must never drop or alter."""
    return [tok.rstrip(".,;:") for tok in _SALIENT_RE.findall(text or "")]


def _labelled_fallback(door_result):
    return DOOR_FALLBACK_LABEL + "\n" + str(door_result).strip()


def explain_door_result(user_text, door_result, generate_fn=None):
    """Explain one door result in the brain's own words.

    ``generate_fn(prompt)`` is the brain seam (runner-style dict
    or plain string), or None when no brain is available.
    Returns {"text", "source", "brain_attempted"} where source
    is "brain", "brain_lead_in" (exact result kept verbatim
    under a brain lead-in), "canned_fallback" (the labelled
    plain result), or "empty" (silence stays silence — a door
    that deliberately said nothing is never filled in).
    Never raises."""
    result = str(door_result or "")
    if not result.strip():
        return {"text": result, "source": "empty",
                "brain_attempted": False}
    if generate_fn is None:
        return {"text": _labelled_fallback(result),
                "source": "canned_fallback",
                "brain_attempted": False}
    exact = (len(result) > _EXACT_CHARS
             or result.count("\n") >= _EXACT_LINES
             or "```" in result)
    facts = ("Owner asked: %s\nWhat the door found or did: %s"
             % (" ".join(str(user_text or "").split()) or "(not stated)",
                result.strip()))
    if exact:
        facts += ("\nThis result is long or exact, so it will be "
                  "shown word for word under your words. Give "
                  "only a short lead-in in your own words saying "
                  "what it is — do not repeat or summarise the "
                  "result itself.")
    words = phrase_with_brain(generate_fn, "door_result", facts)
    if not words:
        # V40.44 (GPU hard8 unknown): one retry before the
        # labelled plain-result fallback — a transient empty
        # explanation must not become the reply.
        words = phrase_with_brain(generate_fn, "door_result",
                                  facts)
    if not words:
        return {"text": _labelled_fallback(result),
                "source": "canned_fallback",
                "brain_attempted": True}
    if exact:
        return {"text": words.rstrip() + "\n" + result.strip(),
                "source": "brain_lead_in",
                "brain_attempted": True}
    # The explanation must carry every salient fact and keep
    # any question the door was asking; otherwise the labelled
    # plain result is safer than a varied-but-wrong reply.
    # Facts the door introduced (not ones the owner just said —
    # an answer need not repeat the question's own numbers).
    asked = set(_salient_tokens(user_text))
    missing = [tok for tok in _salient_tokens(result)
               if tok not in asked and tok not in words]
    if missing or ("?" in result and "?" not in words):
        return {"text": _labelled_fallback(result),
                "source": "canned_fallback",
                "brain_attempted": True}
    return {"text": words, "source": "brain",
            "brain_attempted": True}


def explain_door_result_with_brain(user_text, door_result,
                                   brain_module):
    """``explain_door_result`` wired to a brain module (the
    talk paths' shared adapter): the brain explains by default
    when a model is routed; with no model routed the canned
    wording comes back unlabelled in the text but labelled in
    the result — source "canned_fallback", brain_attempted
    False — so callers can mark it rule-only instead of
    dressing it up as the brain's words, and exact results
    stay exact on a brainless machine. A routed brain that
    fails or drops a fact yields the labelled plain result.
    Never raises."""
    result = str(door_result or "")
    if not result.strip():
        return {"text": result, "source": "empty",
                "brain_attempted": False}
    try:
        route = brain_module.route("chat")
        model = route.get("model") if isinstance(route, dict) else None
    except Exception:
        model = None
    if not model:
        return {"text": result, "source": "canned_fallback",
                "brain_attempted": False}

    def _gen(prompt):
        return brain_module.generate("chat", prompt, max_tokens=300)

    return explain_door_result(user_text, result, generate_fn=_gen)
