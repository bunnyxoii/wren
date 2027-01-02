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
_SHORT_FRACTION = 1.0  # V40.51: full asked floor, not 65%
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
        def _paras(t):
            return len([x for x in t.split("\n\n")
                        if x.strip()])
        _want_paras = 4 if "paragraph" in (user_text or "").lower() else 0
        if _words(text) >= target and _paras(text) >= _want_paras:
            return reply, 0
        legs = 0
        _retries = 0
        while _words(text) < target or _paras(text) < _want_paras:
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
                # V40.51 two-strike: one retry with a changed
                # approach (short tail only) before giving up.
                if _retries >= 1:
                    break
                _retries += 1
                _tail = text[-1500:]
                try:
                    out = generate_fn(
                        "You are Wren, continuing your own "
                        "answer. The owner asked: %s\n\n"
                        "The end of what you wrote:\n%s\n\n"
                        "Write the next section only, at least "
                        "250 words, with its own heading and "
                        "paragraph breaks, covering what you "
                        "have not covered yet. Do not repeat "
                        "or restart."
                        % ((user_text or "").strip(), _tail))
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


# --- V40.51 multi-part completeness (GPU V40.50) -------------
# Several live fails were one part answered and the rest
# dropped: capital answered, sealed-envelope unknown dropped;
# topic-switch triple question answered one part; people-why
# pattern answered, reason dropped. Door finds the parts,
# brain answers every one in its own words.
_PART_SPLIT_RE = re.compile(
    r"\b(?:and|also)\s+(?=(?:what|who|when|where|why|how|"
    r"which|is|are|do|does|did|can|could|tell me)\b)", re.I)
_PRIVATE_UNKNOWN_RE = re.compile(
    r"\b(sealed|locked|inside my|in my (?:shed|envelope|"
    r"drawer|notebook)|note inside|never told|haven't told|"
    r"have not told)\b", re.I)


def ask_parts(user_text):
    """The distinct asks in one message, or [] when it is a
    single ordinary ask. Conservative: explicit "two
    things", 2+ question marks, or question clauses joined
    by and/also or commas."""
    try:
        t = " ".join(str(user_text or "").split())
        if not t:
            return []
        low = t.lower()
        explicit = bool(re.search(
            r"\b(two|three|four|2|3|4) things\b", low))
        parts = []
        if t.count("?") >= 2:
            parts = [x.strip() for x in
                     re.findall(r"[^?]+\?", t) if x.strip()]
        else:
            body = re.sub(r"^[^:]{0,40}things\s*:\s*", "",
                          t, flags=re.I)
            cand = [x.strip(" ,") for x in
                    _PART_SPLIT_RE.split(body) if x.strip()]
            cand = [y.strip(" ,") for x in cand for y in
                    re.split(r",\s*(?=(?:what|who|when|where|"
                             r"why|how|which)\b)", x,
                             flags=re.I) if y.strip()]
            # comma-separated question list: "what is still
            # important..., who is Biscuit, and when...?"
            if len(cand) < 2 and ("?" in t or explicit):
                cand = [x.strip() for x in re.split(
                    r",\s*(?=(?:what|who|when|where|why|how|"
                    r"which)\b)", body, flags=re.I)
                    if x.strip()]
            qwords = ("what", "who", "when", "where", "why",
                      "how", "which", "is ", "are ", "do ",
                      "does", "did", "can", "could")
            asks = []
            for c in cand:
                cl = c.lower()
                if cl.startswith(qwords) or explicit:
                    asks.append(c)
                elif re.search(r":\s*(what|who|when|where|"
                               r"why|how|which)\b", cl):
                    asks.append(c.split(":", 1)[1].strip())
                elif "?" in c and re.search(
                        r"\b(what|who|when|where|why|how|"
                        r"which)\b", cl):
                    asks.append(re.sub(
                        r"^[^:]{0,60}:\s*", "", c))
            if len(asks) >= 2:
                parts = asks
        if explicit and len(parts) < 2:
            # "Two things: X, and Y" already split above; if
            # not, the whole message is still multi-part.
            return [t]
        return parts if len(parts) >= 2 else []
    except Exception:
        return []


def parts_prompt_fact(user_text):
    """Checklist fact for the prompt when a message asks
    several things, else "". Brain still answers in its
    own words; the door only lists what was asked."""
    parts = ask_parts(user_text)
    if len(parts) < 2:
        return ""
    lines = ["This message asks %d things. Answer EVERY "
             "one of them, in your own words, before you "
             "finish -- do not drop any part:" % len(parts)]
    for i, part in enumerate(parts, 1):
        lines.append("%d. %s" % (i, part[:220]))
    if _PRIVATE_UNKNOWN_RE.search(user_text or ""):
        lines.append("One part is a private thing you were "
                     "never given: say plainly you do not "
                     "know that part, and still answer the "
                     "part you do know.")
    return "\n".join(lines)


def ensure_all_parts(user_text, reply, generate_fn):
    """Multi-part ask answered with one short part (or the
    private-unknown part dropped) gets ONE brain re-answer
    with the checklist. Accepts only a fuller reply; never
    invents door-side. Returns (text, fired)."""
    try:
        parts = ask_parts(user_text)
        if len(parts) < 2:
            return reply, False
        text = (reply or "").strip()
        low = text.lower()
        sentences = [x for x in re.split(r"[.!?]+", text)
                     if x.strip()]
        needs_unknown = bool(
            _PRIVATE_UNKNOWN_RE.search(user_text or "")
            and not any(w in low for w in _DONT_KNOW))
        too_short = _words(text) < 30 or len(sentences) < 2
        if not (needs_unknown or too_short):
            return reply, False
        prompt = (
            "You are Wren. Your person asked: %s\n\n%s\n\n"
            "Your last reply answered only part of it: %s\n\n"
            "Answer again in your own words, covering every "
            "part above. Answer what you know from the "
            "conversation and your general knowledge; for a "
            "private part you were never given, say plainly "
            "you do not know it. Do not invent specifics."
            % ((user_text or "").strip(),
               parts_prompt_fact(user_text), text[:600]))
        try:
            out = generate_fn(prompt)
        except Exception:
            out = None
        chunk = ""
        if isinstance(out, dict) and out.get("ok"):
            chunk = (out.get("text") or "").strip()
        elif isinstance(out, str):
            chunk = out.strip()
        if not chunk:
            return reply, False
        if needs_unknown and not any(
                w in chunk.lower() for w in _DONT_KNOW):
            return reply, False
        if _words(chunk) <= _words(text) and not needs_unknown:
            return reply, False
        return chunk, True
    except Exception:
        return reply, False
