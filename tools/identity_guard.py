"""Identity-confusion guard (V37) — the name-theft guard.

The bug (reported live by Bunny on NS Android V20, 1B brain,
Nov 20): the owner said "My name is bunny" and the app
answered "Hi, I'm bunny" — it took the USER's name as its OWN
name, and after being corrected twice it still said "I'm
bunny!". The identity kernel (tools/persona.py KERNEL_LINES)
already tells the brain "Your name is Wren, which is not the
owner's name — never mix the two up", but the 1B overrides the
prompt instruction, and nothing checked the reply. Fossil
evidence it already happened here: self/memories.json row 13
(superseded) reads "User's name is Wren" — the companion's own
name was once stored as the user's name.

The guard runs after the brain generates a reply and before
the reply reaches the owner (GUI chat, CLI talk, voice reply):
when the reply claims the owner's name as the app's own, the
name is corrected to the app's own name, plainly — "Hi, I'm
Bunny" becomes "Hi, I'm Wren" — so the reply still reads
naturally. It fires only on SELF-claims, and only when the
owner name is known: with no owner name stored the guard is
inactive, because it cannot know what name to protect against
(a guess would be worse than none).

Stdlib only. Never raises. The guard itself is a pure function
of (reply, owner name, app name): it returns the corrected
text and whether it fired, so it is unit-testable without a
GUI or a model. A firing is logged through stdlib logging (the
same mechanism gui/app.py uses) so a guard firing often is
visible as a signal the model is struggling.
"""

import logging
import re

_log = logging.getLogger("wren.identity_guard")

APP_NAME = "Wren"

# Self-introduction verb phrases: the app claiming a name for
# itself. Every one of these is unambiguous — "I am X" can only
# be the speaker naming themself — which is what makes the
# guard safe to run on every reply.
_SELF_CLAIM_VERBS = (
    r"i['\u2019]?m",
    r"i am",
    r"my name is",
    r"my name['\u2019]?s",
    r"i['\u2019]?m called",
    r"i am called",
    r"call me",
    r"you can call me",
    r"i go by",
)

# Greetings that may open a self-introduction ("Hi, I'm Bunny").
# Longest first, so "hi there" wins over "hi".
_GREETINGS = (
    r"hi there",
    r"hello there",
    r"good morning",
    r"good afternoon",
    r"good evening",
    r"hello",
    r"hiya",
    r"hi",
    r"hey",
)


def _name_pattern(owner_name):
    """The owner name as a regex, or None when no name is
    known. Words are matched with flexible whitespace, so a
    two-word name still matches when the reply wraps it."""
    words = [w for w in str(owner_name or "").split() if w]
    if not words:
        return None
    return r"\s+".join(re.escape(w) for w in words)


def _claim_pattern(owner_name):
    """The compiled self-claim pattern for this owner name, or
    None when no name is known. A self-claim sits at the start
    of the reply, at the start of a sentence, or at the start of
    a line — never inside a quote or after another speaker's
    words. That placement is the whole safety rule:

    - "You said 'I'm Bunny'" does not match: the "I'm" there
      follows "said '", not a sentence start — it is a quote,
      not a self-claim.
    - "Hi Bunny!" does not match: no self-claim verb — the app
      is addressing the owner by name, correctly.
    - "I'm Bunny's friend" does not match: the possessive means
      the app is the owner's friend, not the owner.
    """
    name = _name_pattern(owner_name)
    if not name:
        return None
    verbs = "(?:" + "|".join(_SELF_CLAIM_VERBS) + ")"
    greet = "(?:(?:" + "|".join(_GREETINGS) + r")[,!]?\s+)?"
    return re.compile(
        r"(?P<prefix>(?:^|[.!?]\s+)" + greet + verbs + r"\s+)"
        r"(?P<name>" + name + r")(?![\u2019']s\b)",
        re.IGNORECASE | re.MULTILINE)


def _reverse_claim_pattern(owner_name):
    """The reversed self-claim: "<owner-name> is my name"
    ("Bunny is my name and I love it") — the name first, the
    claim after it. Same sentence-start placement rule as
    _claim_pattern, so a quote ("You said 'Bunny is my name'")
    never matches, and the lookahead keeps "is my name" in
    the reply — only the name itself is replaced, so the
    correction reads "Wren is my name". Never raises."""
    name = _name_pattern(owner_name)
    if not name:
        return None
    return re.compile(
        r"(?P<prefix>(?:^|[.!?]\s+))"
        r"(?P<name>" + name + r")"
        r"(?=\s+is my name\b)",
        re.IGNORECASE | re.MULTILINE)


def guard_text_best_effort(text, store=None, people=None):
    """Guard one reply with the stored names, best-effort. The
    names come from the given store/people when supplied (the
    test seam — a caller that already holds a store passes it,
    so no disk is read), otherwise from the default stored
    memories, exactly as tools/voice.py _brain_reply reads them.
    Inactive when no owner name is known, and never raises: any
    failure leaves the text exactly as it was. The callers that
    have no store in hand — the thought tray, the task-list
    executor, the reasoned explanations, the thinker rewording
    — all go through here, so a brain reply reaches the owner
    guarded no matter which path produced it."""
    try:
        from tools import forever_memory as _fm
        _store = store if store is not None else _fm.load_memories()
        _people = people if people is not None else _fm.load_people()
        corrected, _fired = guard_reply(
            text, _fm.owner_name(_people, _store),
            app_name=_fm.app_name(_store),
            app_names=_fm.app_names(_store))
        return corrected
    except Exception:
        return text


def guard_reply(text, owner_name, app_name=APP_NAME, app_names=None):
    """Correct a reply that claims the owner's name as the app's
    own. Returns (corrected_text, fired). ``owner_name`` is the
    stored owner name (tools/forever_memory.owner_name); when
    it is empty the guard is inactive and the reply passes
    through unchanged. ``app_name`` is the app's own CURRENT
    given name (tools/forever_memory.app_name) — "Wren" when no
    rename is stored — and it is the name a correction uses:
    the primary name, "Wren" as the fallback. ``app_names`` is
    ALL of Wren's current names
    (tools/forever_memory.app_names) — given name, "Wren", and
    nickname — and defaults to [app_name] when not given.

    The nickname-vs-owner rule: a self-claim of the owner's
    name is corrected ONLY when the claimed name is NOT one
    of Wren's own stored names. If the owner named Wren's
    nickname the same as their own name, "Hi, I'm Bunny" is
    a correct use of Wren's own nickname and must NOT be
    "corrected" — the guard cannot tell that apart from name
    theft by the words alone, and the stored names are the
    only ground it has, so a stored name wins over the
    suspicion. The theft case still fires: "Bunny" is NOT
    one of Wren's names, so "Hi, I'm Bunny" is corrected to
    the primary name. Setting a nickname to the owner's name
    is refused at the door (tools/forever_memory.correct), so
    this edge can only arise when the names changed after
    the nickname was set — the guard is the backstop, not the
    first line. Only the claimed name is replaced — nothing
    else in the reply is touched. Never raises: on any failure
    the reply passes through unchanged."""
    try:
        if not text:
            return text or "", False
        owner = " ".join(str(owner_name or "").split())
        if not owner:
            return text, False
        # All of Wren's own names, normalised for comparison:
        # the given name first (it is also the correction
        # target), then "Wren", then the nickname. A self-claim
        # of a name on this list is Wren using its own name —
        # never corrected, even when that name is also the
        # owner's (see the docstring rule).
        if app_names is None:
            own = [app_name]
        else:
            own = list(app_names)
        own_norm = {" ".join(str(n or "").split()).lower()
                    for n in own if str(n or "").strip()}
        app = " ".join(str(app_name or "").split())
        if not app and own:
            app = " ".join(str(own[0] or "").split())
        app = app or APP_NAME
        if owner.lower() in own_norm:
            return text, False
        pattern = _claim_pattern(owner)
        if pattern is None:
            return text, False
        count = [0]

        def _replace(match):
            count[0] += 1
            return match.group("prefix") + app

        corrected = pattern.sub(_replace, text)
        # The reversed shape ("Bunny is my name") carries the
        # same claim with the name first — same rule, same
        # replacement, so it is corrected too.
        reverse = _reverse_claim_pattern(owner)
        if reverse is not None:
            corrected = reverse.sub(_replace, corrected)
        fired = count[0] > 0 and corrected != text
        if fired:
            # The count is the signal: a guard firing often
            # means the model keeps stealing the name. The reply
            # itself is never logged here — the corrected text is
            # already in the chat log.
            _log.warning(
                "identity guard fired: %d self-claim(s) of the "
                "owner's name corrected to %r in a reply",
                count[0], app)
        return corrected, fired
    except Exception:
        return text or "", False


# --- Checker-gated self-reflection (Nov 21, deeper understanding,
# direction 5) ---------------------------------------------------------
# Huang et al. (ICLR 2024): a small model asked to "check your
# own answer" with nothing to check against will often
# rationalise its error and can make things WORSE. So this
# reflection is gated by deterministic checkers only — a tool
# result, a retrieved fact, a live memory row, a stored name.
# Never unconstrained self-critique. One re-prompt at most
# (MAX_REFLECTION_ATTEMPTS = 1), then a plain fallback that
# quotes the memory row instead of the flagged-wrong reply.
# The checker is a pure function of (reply, store, people):
# it returns findings, never raises, and is inactive when it
# has no ground (no live rows for a topic, no stored owner
# name). The caller gates on speaker: the checker reads the
# OWNER's memory, so it runs only when the reply addresses
# the owner (gui/chat.py gates on _speaker == "owner"; the
# CLI talk path is the owner's terminal, so it always runs
# there). A guest's "you like X" is about the guest, not the
# owner — the checker must never correct it from the owner's
# rows.

MAX_REFLECTION_ATTEMPTS = 1

_YOU_LIKE_RE = re.compile(
    r"\byou\s+(?:really\s+)?(?:like|love|enjoy)\s+([^.!?\n]+)", re.I)
_YOU_DISLIKE_RE = re.compile(
    r"\byou\s+(?:really\s+)?(?:hate|dislike|can['\u2019]?t\s+stand|"
    r"don['\u2019]?t\s+like|do\s+not\s+like)\s+([^.!?\n]+)", re.I)
_YOUR_NAME_RE = re.compile(
    r"\byour\s+name\s+is\s+([^.!?\n]+)", re.I)
_YOU_ARE_CALLED_RE = re.compile(
    r"\byou(?:['\u2019]?re| are)\s+called\s+([^.!?\n]+)", re.I)
_QUOTED_RE = re.compile(r"\"[^\"]*\"|'[^']*'")


def _norm_text(value):
    """Lowercased, whitespace-collapsed — the same comparison
    the contradiction scan uses for topics."""
    return " ".join(str(value or "").lower().split())


def _clean_claim_topic(value):
    """A claim's topic, cleaned the way the memory's own
    _clean_value cleans a learned value: surrounding
    punctuation off, cut at a comma, cut at "instead of",
    trailing "now"/"anymore" off."""
    value = str(value or "").strip().strip(" .!\"'")
    value = value.split(",")[0].strip()
    value = re.split(r"\s+instead of\s+", value, flags=re.I)[0].strip()
    value = re.sub(r"\s+(from now on|now|anymore)$", "", value,
                   flags=re.I).strip()
    return value


def check_reply_claims(reply, store, people=None):
    """Check one reply's claims about the owner against live
    memory rows. Returns a list of findings, each {"kind",
    "claim", "memory", "row_id"} — [] means nothing checkable
    contradicted memory. Two checks, both with a high bar:
    - polarity: "you like/love X" against a live "dislike"
      row for topic X (and the reverse). The topic must match
      a live row's topic exactly (normalised) — the match is
      the ground, so a vague claim never fires.
    - owner name: "your name is X" / "you are called X" where
      X is not the stored owner name. Inactive when no owner
      name is known.
    Quoted spans are stripped before matching, so quoting the
    owner's words back ("You said 'I hate fences'") never
    counts as the app claiming it. Never raises."""
    findings = []
    try:
        if not reply or not isinstance(store, dict):
            return findings
        from tools import forever_memory as _fm
        live = _fm.live_rows(store)
        by_topic = {}
        for row in live:
            if row.get("polarity") and row.get("topic"):
                by_topic.setdefault(
                    _norm_text(row.get("topic")), []).append(row)
        text = _QUOTED_RE.sub(" ", str(reply))
        for pattern, polarity in ((_YOU_LIKE_RE, "like"),
                                  (_YOU_DISLIKE_RE, "dislike")):
            for m in pattern.finditer(text):
                topic = _clean_claim_topic(m.group(1))
                if not topic:
                    continue
                for row in by_topic.get(_norm_text(topic), []):
                    if row.get("polarity") != polarity:
                        findings.append({
                            "kind": "polarity",
                            "claim": m.group(0).strip(),
                            "memory": row.get("text", ""),
                            "row_id": row.get("id")})
                        break
        owner = ""
        try:
            owner = " ".join(str(
                _fm.owner_name(people, store) or "").split())
        except Exception:
            owner = ""
        if owner:
            for pattern in (_YOUR_NAME_RE, _YOU_ARE_CALLED_RE):
                for m in pattern.finditer(text):
                    claimed = " ".join(
                        str(m.group(1) or "").split()).strip(" .!\"'")
                    if claimed and claimed.lower() != owner.lower():
                        findings.append({
                            "kind": "name",
                            "claim": m.group(0).strip(),
                            "memory": "Your name is %s." % owner,
                            "row_id": None})
        return findings
    except Exception:
        return []


def reflect_reply(reply, prompt, store, people, generate_fn):
    """Checker-gated self-reflection for one reply. Runs
    check_reply_claims; when it finds nothing, returns
    (reply, False). When it finds a contradiction, re-prompts
    the brain ONCE with the checker's finding — the memory row
    the reply contradicts — re-checks the new reply, and
    returns it when clean. When the second reply still fails
    the check, returns a plain fallback that says so and
    quotes the memory row — never the flagged-wrong reply.
    ``generate_fn(prompt)`` is the caller's brain call (the
    same shape as the first generation) and returns
    {"ok", "text"}; ``prompt`` is the prompt the first reply
    was generated from. Never raises: any failure returns the
    original reply, unchanged. Returns (text, reflected)."""
    try:
        findings = check_reply_claims(reply, store, people)
        if not findings:
            return reply, False
        if generate_fn is None:
            return reply, False
        first = findings[0]
        correction = (
            "\n\n(Correction before you answer again: the reply "
            "just given said %r, but what is saved in memory is "
            "%r. Answer again, saying what the memory says, not "
            "what the last reply said.)"
            % (first["claim"], first["memory"]))
        for _attempt in range(MAX_REFLECTION_ATTEMPTS):
            try:
                result = generate_fn(prompt + correction)
            except Exception:
                return reply, False
            if not isinstance(result, dict) or not result.get("ok"):
                return reply, False
            new_text = result.get("text") or ""
            if not new_text.strip():
                return reply, False
            if not check_reply_claims(new_text, store, people):
                return new_text, True
            reply = new_text
        return ("I think I may have that mixed up — what I have "
                "saved is: %s" % first["memory"]), True
    except Exception:
        return reply, False


# --- Identity-only reply check (Fix A, Nov 22) ------------------------
# Demian (Nov 21): the 1B brain answered a task request
# ("check if my stuff is good analyze it and report it") with
# only an identity statement ("I AM WREN") instead of doing
# the task. No door claims the turn, the do-channel picks
# "reply", and the talk prompt leads with the identity kernel
# twice, so the 1B latches on. This check is deterministic
# and runs after the name guard and the checker-gated
# reflection: when the reply is ONLY identity — every
# sentence states what Wren is, plus optional generic filler
# ("How can I help you?") — and the owner did NOT ask who
# Wren is, the brain is re-prompted once; if it still comes
# back identity-only, a plain clarifying question is returned
# instead. It never fires on a reply that actually answers
# the question, and never fires when the owner asked who
# Wren is. It reads no owner memory, so unlike the
# checker-gated reflection it needs no speaker gate. Pure
# functions of (reply, user text, app names); never raises.

MAX_IDENTITY_REFLECTION_ATTEMPTS = 1
_IDENTITY_ONLY_FALLBACK = "What would you like me to do?"

# The owner asking who Wren is. "What are you doing?" and
# "What are you working on?" are NOT identity questions —
# they ask about the current task — so the "what are you"
# pattern carries lookaheads for them.
_IDENTITY_QUESTION_RES = (
    re.compile(r"\bwho\s+are\s+you\b", re.I),
    re.compile(r"\bwhat\s+are\s+you\b(?!\s+doing\b)"
               r"(?!\s+up\s+to\b)(?!\s+working\b)", re.I),
    re.compile(r"\bwhat(?:'s|\u2019s| is)\s+your\s+name\b", re.I),
    re.compile(r"\btell\s+me\s+about\s+yourself\b", re.I),
    re.compile(r"\bintroduce\s+yourself\b", re.I),
    re.compile(r"\bare\s+you\s+(?:an?\s+)?(?:ai|artificial "
               r"intelligence|a\s+robot|wren)\b", re.I),
    re.compile(r"\bwho\s+is\s+wren\b", re.I),
    re.compile(r"\bwhat\s+is\s+wren\b", re.I),
)

# Generic filler: sentences that carry no answer and no
# identity of their own. They do not block an identity-only
# verdict ("I am Wren. How can I help you?" is still only
# identity), but a reply with NO identity sentence at all —
# "How can I help you?" on its own — is not identity-only.
_FILLER_RES = (
    re.compile(r"^how can i help(?: you)?(?: today)?\??$", re.I),
    re.compile(r"^what can i do for you\??$", re.I),
    re.compile(r"^how may i assist(?: you)?\??$", re.I),
    re.compile(r"^here to help\.?$", re.I),
    re.compile(r"^happy to help\.?$", re.I),
    re.compile(r"^i(?:'m| am) (?:here|ready) to help\.?$", re.I),
    re.compile(r"^i am at your service\.?$", re.I),
    re.compile(r"^let me know (?:how i can help|what you "
               r"need)\.?$", re.I),
    re.compile(r"^ask me anything\.?$", re.I),
)

# What Wren may call itself after a self-claim verb: an app
# name, or a kind of thing ("an AI", "a genderless AI
# companion", "your assistant", "a non-human person").
# Longest alternatives first: the alternation is ordered, so
# "ai" must not win over "ai companion" and leave "companion"
# behind as if it were more content, and "non-human person"
# must win over "person". "your" counts as a determiner
# alongside "a"/"the": "I am your assistant" states what
# Wren is, just as "I am an assistant" does.
_KIND_PHRASE_RE = re.compile(
    r"^(?:an?|the|your)\s+(?:genderless\s+)?(?:non-human\s+person"
    r"|artificial\s+intelligence|ai\s+companion|ai\s+assistant"
    r"|personal\s+ai|ai|assistant|companion|helper|robot"
    r"|person)\b", re.I)


def _strip_greeting(sentence):
    """A greeting opening a sentence ("Hi, I'm Wren") — off,
    so the self-claim underneath can be read."""
    return re.sub(
        r"^(?:hi there|hello there|good (?:morning|afternoon|"
        r"evening)|hello|hiya|hi|hey)[,!]?\s+", "",
        sentence.strip(), flags=re.I)


def _is_filler_sentence(sentence):
    """A whole sentence that is only a generic offer to help.
    Never an identity sentence on its own."""
    text = _strip_greeting(sentence).strip().strip(" .!\"'")
    if not text:
        return False
    return any(p.match(text) for p in _FILLER_RES)


def _is_identity_clause(text, verbs, app_names):
    """One self-claim clause: a self-claim verb ("I am", "my
    name is", "call me") with an app name or an AI-kind phrase
    after it. A name may carry a kind phrase or generic filler
    after it ("I am Wren, a genderless AI companion", "I am
    Wren, here to help"). "I am here to help" is NOT identity
    — no name, no kind — it is filler. "I am Wren's
    assistant" is NOT identity — the possessive means Wren's
    helper, not Wren."""
    match = re.match(verbs + r"\s+", text.strip(), flags=re.I)
    if not match:
        return False
    rest = text[match.end():].strip().strip(" .!\"'")
    if not rest:
        return False
    for name in app_names or []:
        clean = " ".join(str(name or "").split())
        if clean and rest.lower().startswith(clean.lower()):
            tail = rest[len(clean):].strip().lstrip(",—-:; ")
            if tail.startswith("'s") or \
                    tail.startswith("\u2019s"):
                return False
            if not tail:
                return True
            if _is_filler_sentence(tail):
                return True
            kind = _KIND_PHRASE_RE.match(tail)
            if kind:
                tail = tail[kind.end():].strip().lstrip(",—-:; ")
                return (not tail) or _is_filler_sentence(tail)
            return False
    kind = _KIND_PHRASE_RE.match(rest)
    if not kind:
        return False
    tail = rest[kind.end():].strip().lstrip(",—-:; ")
    return (not tail) or _is_filler_sentence(tail)


def _is_identity_sentence(sentence, app_names):
    """One sentence whose whole content is Wren stating what
    it is. A sentence may join two self-claims with "and"
    ("I am Wren and I am a genderless AI"): every half must
    be identity on its own."""
    text = _strip_greeting(sentence).strip()
    if not text:
        return False
    verbs = "(?:" + "|".join(_SELF_CLAIM_VERBS) + ")"
    halves = [text]
    joined = re.match(
        r"^(.*?)\s+and\s+(?=" + verbs + r"\b)",
        text, flags=re.I | re.DOTALL)
    if joined:
        halves = [joined.group(1), text[joined.end():]]
    for half in halves:
        if not _is_identity_clause(half, verbs, app_names):
            return False
    return True


def is_identity_only_reply(reply, user_text, app_names=None):
    """True when the reply is ONLY an identity statement and
    the user did NOT ask who Wren is. Every sentence must be
    an identity sentence or generic filler, and at least one
    sentence must be identity — a reply that actually answers
    ("I am Wren. Your files look fine.") has a non-identity
    sentence and returns False, and a filler-only reply
    ("How can I help you?") has no identity sentence and
    returns False. ``app_names`` is all of Wren's current
    names (given name, "Wren", nickname) and defaults to
    ["Wren"]. Never raises."""
    try:
        if not reply or not str(reply).strip():
            return False
        user = str(user_text or "")
        if any(p.search(user) for p in _IDENTITY_QUESTION_RES):
            return False
        names = list(app_names) if app_names else [APP_NAME]
        sentences = [s.strip() for s in re.split(
            r"[.!?\n]+", str(reply)) if s.strip()]
        if not sentences:
            return False
        saw_identity = False
        for sentence in sentences:
            if _is_identity_sentence(sentence, names):
                saw_identity = True
            elif _is_filler_sentence(sentence):
                continue
            else:
                return False
        return saw_identity
    except Exception:
        return False


def reflect_identity_only(reply, prompt, user_text, generate_fn,
                          app_names=None):
    """Identity-only reply check for one reply. When the reply
    is only an identity statement and the user did not ask who
    Wren is, re-prompts the brain ONCE with a correction
    telling it to answer what was asked, not to say who it is
    again. When the second reply is not identity-only, it is
    returned. When it still is — or when there is no brain
    call to re-prompt with — a plain clarifying question is
    returned instead ("What would you like me to do?").
    Returns (text, fixed): fixed is True when the text
    changed. ``generate_fn(prompt)`` is the caller's brain
    call and returns {"ok", "text"}; ``prompt`` is the prompt
    the first reply was generated from. Never raises: any
    failure returns the original reply, unchanged."""
    try:
        names = list(app_names) if app_names else [APP_NAME]
        if not is_identity_only_reply(reply, user_text, names):
            return reply, False
        if generate_fn is None:
            return _IDENTITY_ONLY_FALLBACK, True
        correction = (
            "\n\n(Correction before you answer again: the reply "
            "just given only said who you are, but you were "
            "asked to do something. Answer what was asked, or "
            "say plainly what you need from the owner to do "
            "it. Do not just say who you are again.)")
        for _attempt in range(MAX_IDENTITY_REFLECTION_ATTEMPTS):
            try:
                result = generate_fn(prompt + correction)
            except Exception:
                return reply, False
            if not isinstance(result, dict) or not result.get("ok"):
                return reply, False
            new_text = result.get("text") or ""
            if not new_text.strip():
                return reply, False
            if not is_identity_only_reply(new_text, user_text,
                                          names):
                return new_text, True
            reply = new_text
        _log.warning("identity-only reply persisted after "
                     "re-prompt; returning a clarifying question "
                     "instead")
        return _IDENTITY_ONLY_FALLBACK, True
    except Exception:
        return reply, False


def strip_unasked_identity(reply, user_text, app_names=None):
    """Strip an identity line tacked onto a real answer (Nov 24,
    no unprompted self-description). Fix A only catches replies
    that are ONLY identity — "I am Wren. Your files look fine."
    slips past it, and the owner hears the identity line over
    and over. When the owner did NOT ask who Wren is, drop a
    LEADING or TRAILING sentence that is only identity (or
    only generic filler), so long as at least one sentence
    stays. A sentence that carries content ("I am Wren, and
    I checked your files") is never identity-only and is
    never stripped; a reply that is only identity is left
    for the identity-only path; a reply to "who are you?" is
    never touched. The kept text is rejoined byte-for-byte —
    only the dropped sentences go. Returns (text, stripped):
    stripped is True when a sentence was dropped. Never
    raises."""
    try:
        if not reply or not str(reply).strip():
            return reply, False
        user = str(user_text or "")
        if any(p.search(user) for p in _IDENTITY_QUESTION_RES):
            return reply, False
        names = list(app_names) if app_names else [APP_NAME]
        # Split keeping each sentence's terminator, so the kept
        # text rejoins exactly as written.
        parts = re.split(r"([.!?\n]+)", str(reply))
        chunks = []
        for i in range(0, len(parts), 2):
            text = parts[i]
            term = parts[i + 1] if i + 1 < len(parts) else ""
            chunks.append(text + term)
        chunks = [c for c in chunks if c.strip()]

        def _droppable(chunk):
            s = chunk.strip()
            return (_is_identity_sentence(s, names)
                    or _is_filler_sentence(s))

        stripped = False
        while len(chunks) > 1 and _droppable(chunks[0]):
            chunks.pop(0)
            stripped = True
        while len(chunks) > 1 and _droppable(chunks[-1]):
            chunks.pop()
            stripped = True
        if not stripped:
            return reply, False
        return "".join(chunks).strip(), True
    except Exception:
        return reply, False
