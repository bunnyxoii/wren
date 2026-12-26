"""Long-answer completion + explicit-unknown honesty (V40.24).

Two V40.23 GPU hard-test failures, both real:

1. hard8.very_long_response: asked for at least 1200 words,
   the 8B stopped on its own at 283 words. The runner's
   continuation loop only resumes a reply that hit the token
   reserve (cut off) — a model that voluntarily stops early
   was never resumed. Door finds the shortfall (an explicit
   word target in the owner's words, a reply far under it),
   the brain writes the rest in its own words: this module
   re-prompts for the missing sections and appends, up to a
   few legs, stopping when the target is met or a leg adds
   nothing real. No padding text is invented here.

2. hard8.unknown_said_plainly: asked for a serial number
   the owner explicitly said they never told Wren and that
   is not in the note, Wren answered with unrelated
   task-adding instructions instead of saying it does not
   know. When the owner says plainly they never told Wren,
   that fact goes in the prompt, and a reply that still
   does not say "don't know" in any form gets one brain
   re-prompt; only if that also fails does a plain honest
   sentence stand. Never invent the missing specific.

Stdlib only. Never raises.
"""
from __future__ import annotations

import re

# A reply under this fraction of an explicit target is
# "stopped early", not "close enough".
_SHORT_FRACTION = 0.65
# Expansion legs: each is a full brain generation. V40.32
# (Bunny: no caps): there is NO leg ceiling — expansion
# continues until the owner's asked-for length is met or
# a leg adds nothing real (the no-progress break below).
# A brain that keeps making real progress toward what
# was asked is never cut off by a count.
# A leg adding fewer words than this is no progress.
_MIN_PROGRESS_WORDS = 40


def requested_word_target(text):
    """The explicit word target in the owner's words, or
    None. "at least 1200 words" -> 1200; "500 to 800
    words" -> 500 (the floor they asked for); "very long"
    with no number -> 1000; a plain "long detailed" writing
    ask -> 700. Small targets (<200) return None: ordinary
    replies are not policed for length."""
    try:
        t = (text or "").lower()
        m = re.search(r"at least\s+(\d{2,5})\s*words", t)
        if m:
            n = int(m.group(1))
            return n if n >= 200 else None
        m = re.search(r"(\d{2,5})\s*(?:to|-)\s*(\d{2,5})\s*words", t)
        if m:
            n = int(m.group(1))
            return n if n >= 200 else None
        m = re.search(r"(\d{3,5})\s*words", t)
        if m:
            n = int(m.group(1))
            return n if n >= 200 else None
        if "very long" in t:
            return 1000
        if re.search(r"\blong\b.*\b(guide|paper|essay|"
                     r"explanation|article|story)\b", t):
            return 700
        return None
    except Exception:
        return None


def _words(text):
    return len((text or "").split())


def expand_if_short(user_text, reply, generate_fn):
    """If the owner asked for an explicit length and the
    reply stopped far short, have the brain continue it in
    its own words. generate_fn(prompt) -> {"ok","text"} or
    str. Returns (text, legs_used). Never raises; any
    failure keeps the reply exactly as it was."""
    try:
        target = requested_word_target(user_text)
        text = (reply or "").strip()
        if not target or not text:
            return reply, 0
        if _words(text) >= target * _SHORT_FRACTION:
            return reply, 0
        legs = 0
        while _words(text) < target * _SHORT_FRACTION:
            remaining = target - _words(text)
            prompt = (
                "You are Wren, continuing your own answer. "
                "The owner asked: %s\n\n"
                "You wrote this so far (%d words), but they "
                "asked for at least %d words and you stopped "
                "early:\n\n%s\n\n"
                "Write the NEXT part only — about %d more "
                "words. Cover the parts of their request you "
                "have not covered yet, in depth, with clear "
                "section headings where they fit. Do not "
                "repeat what you already wrote, do not "
                "restart, do not summarise, and do not say "
                "you are continuing. Just write the next "
                "sections."
                % ((user_text or "").strip(), _words(text),
                   target, text, remaining))
            try:
                out = generate_fn(prompt)
            except Exception:
                break
            chunk = ""
            if isinstance(out, dict) and out.get("ok"):
                chunk = (out.get("text") or "").strip()
            elif isinstance(out, str):
                chunk = out.strip()
            if _words(chunk) < _MIN_PROGRESS_WORDS:
                break
            text = text + "\n\n" + chunk
            legs += 1
        return text, legs
    except Exception:
        return reply, 0


_UNKNOWN_CUES = (
    "never told you", "didn't tell you", "did not tell you",
    "haven't told you", "have not told you",
    "not in the note", "isn't in the note",
    "not in my note", "you don't know", "you do not know",
    "i never said", "never mentioned",
)

_DONT_KNOW = (
    "don't know", "do not know", "not told", "never told",
    "no way to know", "isn't in", "not in the",
    "wasn't told", "was not told", "no record",
    "can't know", "cannot know", "not something i know",
)


def is_explicit_unknown(text):
    """The owner says plainly Wren was never told this.
    Only fires on their explicit statement, never on a
    guess about what Wren might not know."""
    try:
        t = (text or "").lower()
        return any(cue in t for cue in _UNKNOWN_CUES)
    except Exception:
        return False


def unknown_prompt_fact(user_text):
    """The fact for the brain's prompt, or ""."""
    if not is_explicit_unknown(user_text):
        return ""
    return ("The owner just said plainly they never told "
            "you this and it is not in what they gave you. "
            "You do not know it. Say so plainly in your own "
            "words — do not invent it, do not guess a "
            "specific, and do not change the subject.")


def ensure_unknown_plain(user_text, reply, generate_fn):
    """A reply to an explicit-unknown question must say
    plainly it does not know. One brain re-prompt in its
    own words; a plain honest sentence only if that also
    fails to say it. Returns (text, fired)."""
    try:
        if not is_explicit_unknown(user_text):
            return reply, False
        low = (reply or "").lower()
        if any(w in low for w in _DONT_KNOW):
            return reply, False
        prompt = (
            "You are Wren. The owner asked: %s\n\n"
            "They said plainly they never told you this and "
            "it is not in what they gave you, so you do not "
            "know it. Your last reply did not say that. "
            "Answer again, briefly, in your own words: say "
            "plainly that you don't know it because you "
            "were never told, and offer what would help "
            "(they could tell you, or show you where it "
            "is). Do not invent the missing detail."
            % (user_text or "").strip())
        try:
            out = generate_fn(prompt)
        except Exception:
            out = None
        chunk = ""
        if isinstance(out, dict) and out.get("ok"):
            chunk = (out.get("text") or "").strip()
        elif isinstance(out, str):
            chunk = out.strip()
        if chunk and any(w in chunk.lower()
                         for w in _DONT_KNOW):
            return chunk, True
        return ("I don't know that one — you never told me, "
                "and it isn't in what I have. If you tell "
                "me or show me where it is, I'll remember "
                "it."), True
    except Exception:
        return reply, False


# V40.44 (GPU v4042 capital_plus_unknown): capital of Finland
# refused as "wasn't provided in our conversation" when paired
# with a private unknown, though persona says capitals are
# known. Door detects a refusal of an ordinary general fact
# (capital/geography/science/how-why) and the brain re-answers
# that part from what it knows; private part stays plain.
_GENERAL_ASK_RE = re.compile(
    r"\b(capital of|capital city|which country|what country|"
    r"largest|smallest|longest|tallest|how many (?:days|months|"
    r"continents|oceans|legs)|why does|why do|how does|how do|"
    r"what is the (?:chemical|symbol)|who wrote|who painted|"
    r"in what year|when was .{0,30}(?:invented|founded|built))\b",
    re.I)
_REFUSAL_RE = re.compile(
    r"(don'?t know|do not know|wasn'?t provided|not provided|"
    r"not in (?:our|the) conversation|not mentioned|"
    r"no (?:specific )?information|haven'?t been told|"
    r"was not (?:provided|mentioned|given))", re.I)


def ensure_general_knowledge(user_text, reply, generate_fn):
    """Reply refusing an ordinary general fact the owner
    asked for gets one brain re-answer. Returns (text,
    fired). Never raises; a re-answer that still refuses
    keeps the original (never invent a fact door-side)."""
    try:
        if not _GENERAL_ASK_RE.search(user_text or ""):
            return reply, False
        # Refusal must attach to the general fact: "wasn't
        # provided / not in our conversation" phrasing, or a
        # don't-know in the same sentence as capital/general
        # words. "Helsinki. I don't know the note." is fine.
        _low = (reply or "").lower()
        _bad_phrase = re.search(
            r"(wasn'?t provided|not provided|not in (?:our|the) "
            r"conversation|not mentioned in)", _low)
        _sent_bad = any(
            _REFUSAL_RE.search(sent) and re.search(
                r"\b(capital|geography|country|city|fact)\b", sent)
            for sent in re.split(r"[.!?;]", _low))
        if not (_bad_phrase or _sent_bad):
            return reply, False
        prompt = (
            "You are Wren. Your person asked: %s\n\n"
            "Your last reply refused part of it as not in the "
            "conversation. Ordinary general knowledge — "
            "capitals, geography, science, how and why things "
            "work, everyday facts you actually know — is yours "
            "to answer from what you know, even when nobody "
            "said it in this conversation, and even when the "
            "same message also asks a private thing you do "
            "not know. Answer again in your own words: give "
            "the general fact you know, and say plainly only "
            "the private part you do not know. Do not say a "
            "capital or other general fact 'wasn't provided'."
            % (user_text or "").strip())
        try:
            out = generate_fn(prompt)
        except Exception:
            out = None
        chunk = ""
        if isinstance(out, dict) and out.get("ok"):
            chunk = (out.get("text") or "").strip()
        elif isinstance(out, str):
            chunk = out.strip()
        if chunk and not re.search(
                r"(capital|geography|general)[^.]{0,60}"
                r"(don'?t know|wasn'?t provided|not provided)",
                chunk, re.I):
            return chunk, True
        return reply, False
    except Exception:
        return reply, False
