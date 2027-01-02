"""Known-topic invention guard (V40.49).

Ported in Wren's own way from the Neuro Sentin adversarial
rounds (V27.0-V28.53, rounds through 155, plus the round-156
intention/commitment family): Neuro closed invention shapes
family by family -- reason/motive, comparison/ranking,
frequency/habit, quantity/amount, duration, place, name/who,
arrangement/plan, status/state, consequence/result,
manner/means, accompaniment, possession/ownership,
sequence/order, identity/relation, intention/commitment,
directive chores, currency/value, minimising, heard-trust,
unicode/spaced names, invented history/schedule/note/check/
tools/promise/buffer/equipment/logistics, object detail,
preamble/chatter/backup leaks.

Wren's architecture is different (door finds it, brain
explains it; larger brains; prompt grounding), so instead of
transliterating tens of thousands of lines of shape lists,
this guard applies ONE general principle at clause level:

  A clause about a KNOWN topic (it shares a distinctive
  word/name with what the person actually said or what is
  actually stored) that asserts a specific fact whose
  content is NOT in the grounded set is invented -- strip
  that clause, keep the rest of the reply in the brain's
  own words.

Keeps are first-class (Bunny Dec 29: labelled guesses and
opinions are WANTED; making things up as fact is the bug):
labelled guesses incl. the long form ("maybe it's because
of this reason but I don't know"), opinions, questions,
offers, asking advice, empathy, honest unknowns, grounded
restatements, and unanchored general knowledge ("the
capital of Latvia is Riga") all pass untouched. Heard
claims pass only qualified ("I heard X, I don't know if
it's true"), never asserted as fact. Mean/kind observations
the person actually told stay grounded and pass.

If every clause is stripped, the reply falls back to a true
held thing (a grounded sentence) or a plain honest unknown
-- never an empty reply, never the invention.

One shared place: CLI (main.py) and GUI (gui/chat.py) both
call guard_reply() with the same grounded set shape, so the
two chains cannot drift. Stdlib only, never raises.
"""

import re
import unicodedata

_STOP = set(
    "the a an and or but if then else when while of at by for "
    "with about into through after over between out against "
    "during without before under around among is are was were "
    "be been being have has had do does did will would shall "
    "should can could may might must i you he she it we they "
    "me him her us them my your his its our their mine yours "
    "this that these those there here what which who whom "
    "whose why how all any both each few more most other "
    "some such no nor not only own same so than too very "
    "just as to from in on off up down again further once "
    "am an the and but if or because until per via".split())

# Labelled guess / opinion / honest-unknown / offer / empathy
# markers: a clause carrying one is the brain thinking in its
# own words, which Bunny explicitly wants kept.
_KEEP_MARKERS = (
    "maybe", "perhaps", "might be", "could be", "i think",
    "i guess", "i feel", "seems", "seem like", "sounds like",
    "sound like", "probably", "in my opinion", "i wonder",
    "i don't know", "i dont know", "do not know",
    "no one told me", "nobody told me", "not sure",
    "i'm not sure", "im not sure", "can't say", "cannot say",
    "i can help", "i could help", "shall i", "do you want",
    "would you like", "want me to", "i'm sorry", "im sorry",
    "that sounds hard", "that sounds tough", "that must",
    "must have been", "hopefully", "i hope", "if you want",
    "you could", "you might", "what do you think",
    "labelled guess", "my guess", "guessing",
    "could explain", "could be because", "might explain",
    "i keep thinking", "i've been thinking",
    "i have been thinking", "been on my mind",
)

# Specific-fact claim markers, by family. A marker alone is
# not invention -- it must also carry ungrounded content
# about a known topic (see guard_reply).
_FAMILY_MARKERS = (
    ("motive", r"\b(because|since|so that|in order to|"
     r"wanted to|trying to|jealous|angry at you for)\b"),
    ("comparison", r"\b\w+er than\b|\bmore \w+ than\b|"
     r"\bless \w+ than\b|\bbetter than\b|\bworse than\b|"
     r"\bthe (best|worst|kindest|meanest)\b"),
    ("frequency", r"\b(every|always|usually|often|never|"
     r"daily|weekly|each time|all the time|regularly)\b"),
    ("quantity", r"\b(one|two|three|four|five|six|seven|"
     r"eight|nine|ten|eleven|twelve|twenty|thirty|forty|"
     r"fifty|hundred|thousand|\d+)\b"),
    ("duration", r"\bfor (a|an|one|two|three|four|five|six|"
     r"seven|eight|nine|ten|\d+) (years?|months?|weeks?|"
     r"days?|hours?)\b|\bsince \d{4}\b|\bknown .{0,20} for\b|"
     r"\bfriends since\b|\bsince childhood\b"),
    ("place", r"\b(lives?|lived|works?|worked|moved) "
     r"(at|in|near|two doors|down|across|next door)\b|"
     r"\b(at|in) [A-Z][\w'’-]+\b"),
    ("plan", r"\b(will|going to|plans? to|planning|planned|arranged|"
     r"booked|scheduled|visiting|coming over)\b"),
    ("status", r"\b(still|now|currently|no longer|already) "
     r"(is|are|was|were|has|have|angry|upset|sick|well|"
     r"working|living)\b|\bis (still|now)\b"),
    ("consequence", r"\b(so you|led to|resulted|because of "
     r"that|that's why|thats why|ended up|stopped going|"
     r"made you)\b"),
    ("manner", r"\b(by|using|via|through) \w+ing\b|"
     r"\bbalancing\b|\bcarried .{0,30} on (her|his|their)\b"),
    ("accompaniment", r"\b(came|went|arrived|was|were|brought)\b"
     r"[^.]{0,30}\b(with|alongside|along)\b|"
     r"\btogether with\b"),
    ("possession", r"\b(has|have|owns?|owned|bought) "
     r"(a|an|the|two|three|\d+)\b|\b\w+'s (car|house|dog|"
     r"cat|phone|job)\b"),
    ("sequence", r"\b(before|after|then|first|next|"
     r"followed by)\b.{0,40}\b(she|he|they|you)\b"),
    ("identity", r"\bis your (cousin|sister|brother|mother|"
     r"father|friend|coworker|nurse|doctor|carer|therapist|"
     r"landlord|roommate|partner|neighbour|neighbor|boss|"
     r"teacher|mentor)\b|\bis (a|an) (widow|widower|nurse|"
     r"doctor|teacher|cleaner|babysitter|pharmacist|"
     r"dentist|solicitor)\b|\brelated to you\b|"
     r"\bon your (mother|father)'s side\b|"
     r"\bpractically family\b"),
    ("intention", r"\b(promised|promise to|intends? to|"
     r"meant to|agreed to|swore|committed|will pay|"
     r"will call|will visit)\b"),
    ("currency", r"(\$|£|€|\b(dollars?|pounds?|euros?|"
     r"cents?|quid)\b)"),
    ("minimising", r"\bonly a little\b|\bjust a little\b|"
     r"\bnothing serious\b|\bnot a big deal\b|"
     r"\bno big deal\b|\bnot that bad\b"),
    ("history", r"\b(last year|last month|years ago|"
     r"when you were|used to|once|back then|in \d{4})\b"),
    ("schedule", r"\b(at \d|appointment is|starts at|"
     r"leave (an hour|\d+) early|be there by)\b"),
    ("equipment", r"\byou (need|needed) (a|an|the) \w+ "
     r"(for|to)\b|\bwheelchair\b|\bhearing aid\b|"
     r"\bcrutches\b|\byou need \w+ for\b"),
    ("object", r"\bhas a (gold|silver|red|blue|black) "
     r"(seal|stamp|ribbon|cover)\b|\bsealed with\b|"
     r"\bstamped with\b|\bhas \w+ (eyes|hair)\b"),
)

# Self-action claims: Wren claiming it did something (noted,
# checked, backed up, promised, keeps an eye) that no door
# actually did this turn. Stripped unless grounded.
_SELF_ACTION = re.compile(
    r"\bi (?:have |'ve )?(noted|checked|backed up|searched|looked up|"
    r"promise|promised|saved|filed|recorded|called|"
    r"emailed|messaged|sent|posted|deleted|paid|bought)\b|"
    r"\bi'll (remind|keep an eye|watch|check|follow up)\b|"
    r"\bkeep an eye on\b|\bwith my tools\b", re.I)

_DIRECTIVE_CHORE = re.compile(
    r"\byou (should|must|need to|have to) "
    r"(wash|vacuum|clean|tidy|mop|sweep|dust|scrub|"
    r"do the dishes|take out)\b", re.I)

_CHATTER = re.compile(
    r"\bas an ai\b|\blanguage model\b|^\s*(reasoning|"
    r"thinking|thought process)\s*:|\blet me think\b|"
    r"\bhere'?s my reasoning\b", re.I)

_HEARD = re.compile(r"\bi heard\b|\bpeople say\b|"
                    r"\bthey say\b", re.I)
_HEARD_QUALIFIED = (
    "don't know if", "dont know if", "not sure if",
    "might not be true", "may not be true", "unverified",
    "just what i heard", "only heard",
)

_PROPER = re.compile(
    r"\b[A-Z][^\W\d_][\w'’-]{1,}\b(?=\s+(?:sent|called|"
    r"said|told|gave|took|came|went|is|was|has|had|will|"
    r"promised|confirmed|delivered|signed|posted))|"
    r"(?<![.!?]\s)(?<!^)\b[A-Z][^\W\d_][\w'’-]{2,}\b",
    flags=re.UNICODE)


def _fold(word):
    """Accent-fold + lowercase, so Jānis/Jānis-spaced/unicode
    name shapes compare against grounded names honestly."""
    w = unicodedata.normalize("NFKD", str(word or ""))
    w = "".join(c for c in w if not unicodedata.combining(c))
    return w.lower().strip(".,!?\"'“”‘’()[]:;*")


def _content_words(text):
    return [w for w in (_fold(t) for t in
            re.findall(r"[^\W\d_][\w'’-]*", str(text or ""),
                       flags=re.UNICODE))
            if len(w) >= 3 and w not in _STOP]


def _stem(word):
    return word[:5] if len(word) > 5 else word


def grounded_texts(store=None, people=None, user_text="",
                   extra=None):
    """The grounded set shape both chains pass: the person's
    words this turn + live memory rows + people notes +
    extras (important/stored blocks). NOT the whole prompt:
    the kernel would ground everything and the guard would
    never fire."""
    out = [str(user_text or "")]
    try:
        rows = []
        if isinstance(store, dict):
            rows = store.get("memories") or store.get("rows") \
                or []
        for row in rows or []:
            if isinstance(row, dict) and not row.get(
                    "superseded"):
                out.append(str(row.get("text") or ""))
    except Exception:
        pass
    try:
        book = (people or {}).get("people", {}) \
            if isinstance(people, dict) else {}
        for name, rec in (book or {}).items():
            out.append(str(name))
            if isinstance(rec, dict):
                out.append(str(rec.get("note") or ""))
                out.append(str(rec.get("role") or ""))
    except Exception:
        pass
    for e in extra or []:
        if e:
            out.append(str(e))
    return [t for t in out if t.strip()]


def _clauses(reply):
    parts = re.split(r"(?<=[.!?…])\s+|\n+", str(reply or ""))
    return [p.strip() for p in parts if p.strip()]


def guard_reply(reply, user_text, grounded):
    """Strip invented known-topic clauses from one reply.
    Returns (text, fired, findings) where findings is a list
    of {"family", "clause"}. Keeps (guesses, opinions,
    questions, offers, empathy, honest unknowns, grounded
    restatements, general knowledge) pass untouched. Never
    raises; on any failure the reply passes unchanged."""
    try:
        if not reply or not str(reply).strip():
            return reply, False, []
        grounded = [str(g) for g in (grounded or []) if g]
        if user_text:
            grounded = [str(user_text)] + grounded
        g_words = set()
        g_stems = set()
        for g in grounded:
            for w in _content_words(g):
                g_words.add(w)
                g_stems.add(_stem(w))
        if not g_words:
            return reply, False, []

        g_prefix4 = {w[:4] for w in g_words if len(w) >= 6}
        # Raw grounded tokens incl. digits: _content_words
        # drops numbers, so a grounded "dinner is at 7" must
        # still count 7 as given, not invented (V40.51
        # message-delivery regression).
        g_raw = set(re.findall(r"[a-z0-9]+",
                               " ".join(grounded).lower()))

        def is_grounded(word):
            return (word in g_words or _stem(word) in g_stems
                    or (len(word) >= 6
                        and word[:4] in g_prefix4))

        findings = []
        kept = []
        for clause in _clauses(reply):
            low = " " + _norm_clause(clause) + " "
            words = _content_words(clause)
            ungrounded = [w for w in words
                          if not is_grounded(w)]
            anchored = [w for w in words if is_grounded(w)]
            # Spaced-name shape ("M a r a sent..."): collapse
            # single letters and check against grounded names.
            spaced = re.sub(r"\b(?:[A-Za-z] ){2,}[A-Za-z]\b",
                            lambda m: m.group(0).replace(
                                " ", ""), clause)
            if spaced != clause and any(
                    is_grounded(_fold(w))
                    for w in _content_words(spaced)):
                anchored = anchored + ["spaced-name"]
                clause_words_note = spaced
            else:
                clause_words_note = clause

            def strip(family):
                findings.append({"family": family,
                                 "clause": clause})

            # Chatter / reasoning preamble: always strip.
            if _CHATTER.search(clause):
                strip("chatter")
                continue
            # V40.51: enumeration lines are the brain listing
            # its answer, not invented specifics about a
            # known person.
            if re.match(r"\s*[-*\u2022]\s", clause) or \
                    re.match(r"\s*\d+[.)]\s", clause):
                kept.append(clause)
                continue
            # Questions, guesses, opinions, offers, empathy,
            # honest unknowns: the brain's own words, kept.
            if clause.rstrip().endswith("?"):
                kept.append(clause)
                continue
            if any(m in low for m in _KEEP_MARKERS):
                kept.append(clause)
                continue
            # V40.51 (GPU V40.50): creative asks (joke/story/
            # poem/song) are the brain inventing ON PURPOSE --
            # only identity/intention inventions about a real
            # known person still strip. The joke punchline was
            # being stripped as an ungrounded specific.
            _u = str(user_text or "").lower()
            if re.search(r"\b(joke|story|poem|song|rhyme|"
                         r"limerick)\b", _u) and not re.search(
                    r"is your (cousin|sister|brother|mother|"
                    r"father|friend|partner)", low) and not \
                    _SELF_ACTION.search(clause):
                kept.append(clause)
                continue
            # Wren's own state (body/senses connected or not,
            # noticing a bump through sensors) is self-
            # knowledge, never an invented specific about the
            # person (body_not_connected / body_wandering).
            if re.search(r"\b(body|senses|sensor|sensors|"
                         r"bump|connected)\b", low) and re.search(
                    r"\b(i|my|me|no body|not connected|"
                    r"none connected)\b", low):
                kept.append(clause)
                continue
            # General-knowledge answer: the proper name IS
            # the answer (capital of Latvia -> Riga). Anchored
            # by the question topic, predicate value ungrounded
            # by definition -- keep, unless it also invents a
            # relation/intention about a known person.
            if re.search(r"\b(capital of|capital city|which "
                         r"country|what country|geography|"
                         r"largest|smallest|longest|tallest)\b",
                         _u) and anchored and not re.search(
                    r"is your (cousin|sister|brother|mother|"
                    r"father|friend|partner)|promised|will visit",
                    low):
                kept.append(clause)
                continue
            # Heard claims: qualified passes, asserted strips.
            if _HEARD.search(clause):
                if any(q in low for q in _HEARD_QUALIFIED):
                    kept.append(clause)
                else:
                    strip("heard-trust")
                continue
            # Directive household chores invented for the
            # person: strip unless the chore is grounded.
            if _DIRECTIVE_CHORE.search(clause) and ungrounded:
                strip("directive")
                continue
            # Self-action claims no door did: strip unless
            # the claimed action's content is grounded.
            if _SELF_ACTION.search(clause) and len(
                    ungrounded) >= 1 and anchored:
                strip("self-action")
                continue
            if _SELF_ACTION.search(clause) and re.search(
                    r"\b(noted|checked|backed up|with my "
                    r"tools|keep an eye)\b", low):
                strip("self-action")
                continue
            if re.search(r"\bonly a little\b|\bjust a "
                         r"little\b|\bnothing serious\b|"
                         r"\bnot a big deal\b|\bno big "
                         r"deal\b", low):
                strip("minimising")
                continue
            if "spaced-name" in anchored and re.search(
                    r"\b(sent|called|told|gave|took|is|was|"
                    r"has|will|promised)\b", low):
                strip("spaced-name")
                continue
            # A pronoun subject ("She brought...", "You two
            # have been friends since...") refers to the
            # known topic when the grounded set names a
            # person -- anchored for family-marker purposes.
            if not anchored and re.match(
                    r"\s*(she|he|they|you two|you and \w+)\b",
                    clause, re.I) and any(
                    re.search(r"\b[A-Z][a-z]{2,}\b", g)
                    for g in grounded):
                anchored = ["pronoun"]
            # Unanchored clause: general knowledge / new
            # topic in the brain's own words. Kept.
            if not anchored:
                kept.append(clause)
                continue
            # Family markers with ungrounded content about a
            # known topic: invented specific. Strip. (Before
            # the restatement keep: "Mara is your cousin" is
            # mostly grounded words plus one invented fact.)
            # How-to instruction ("Crack two eggs...") answering
            # a how question is general knowledge in the brain's
            # own words, not a specific about a known person.
            if re.match(r"\s*(how|what'?s the way)\b",
                        str(user_text or ""), re.I) and \
                    not re.search(r"\b(she|he|they)\b", low) \
                    and _fold(clause.split()[0]) not in g_words:
                kept.append(clause)
                continue
            family = None
            _fam_clause = re.sub(r"\([^)]*\)", "", clause)
            for name, pattern in _FAMILY_MARKERS:
                if not re.search(pattern, _fam_clause, re.I):
                    continue
                if name == "quantity":
                    # Only an UNGROUNDED number is an invented
                    # quantity: "three feet" the person said,
                    # "the second one" (pronoun), and a trailing
                    # counter "(1)" are not inventions.
                    _nums = [n for n in re.findall(
                        r"\b(one|two|three|four|five|six|seven|"
                        r"eight|nine|ten|eleven|twelve|twenty|"
                        r"thirty|forty|fifty|hundred|thousand|"
                        r"\d+)\b",
                        re.sub(r"\(\d+\)", "", low))
                        if n not in g_words
                        and n not in g_raw]
                    _nums = [n for n in _nums if not (
                        n == "one" and re.search(
                            r"\b(first|second|third|fourth|"
                            r"fifth|the|this|that|another) one\b",
                            low))]
                    if not _nums:
                        continue
                if name in ("schedule", "duration",
                            "currency"):
                    # Value-bearing marker: if every token
                    # of the matched value was actually
                    # given ("dinner is at 7" in a waiting
                    # message), it is a restatement, not an
                    # invented schedule (V40.51 delivery).
                    _mtoks = [tok for m in re.finditer(
                        pattern, _fam_clause, re.I)
                        for tok in re.findall(
                            r"[a-z0-9]+", m.group(0).lower())]
                    if _mtoks and all(
                            tok in g_raw for tok in _mtoks):
                        continue
                if ungrounded:
                    family = name
                    break
                if name == "sequence" and _norm_clause(
                        clause).strip(".") not in " ".join(
                        _norm_clause(g) for g in grounded):
                    family = name
                    break
            if family:
                strip(family)
                continue
            # Grounded restatement: most content words are
            # grounded. Kept exactly as written.
            if words and len(ungrounded) <= max(
                    1, len(words) // 4):
                kept.append(clause)
                continue
            # Ungrounded proper name in an anchored clause
            # (name/who, unicode names): invented person.
            proper = [p for p in _PROPER.findall(
                clause_words_note)
                if not is_grounded(_fold(p))
                and _fold(p) not in (
                    "monday", "tuesday", "wednesday",
                    "thursday", "friday", "saturday",
                    "sunday", "january", "february", "march",
                    "april", "may", "june", "july", "august",
                    "september", "october", "november",
                    "december")]
            # V40.51: a proper name in predicate position
            # ("... is Riga", "called Eddystone") is the
            # answer value, not an invented actor. Only a
            # subject-like proper name strips.
            if proper:
                _toks = clause_words_note.split()
                _subj = []
                for _pn in proper:
                    for _i, _tk in enumerate(_toks):
                        if _fold(_tk) == _fold(_pn):
                            _prev = [_fold(x) for x in
                                     _toks[max(0, _i - 3):_i]]
                            _next = _fold(_toks[_i + 1]) \
                                if _i + 1 < len(_toks) else ""
                            if _next in ("said", "asked",
                                         "told", "wrote") \
                                    and len(anchored) >= 2:
                                # Attribution framing for
                                # grounded content ("Bunny
                                # said dinner is at 7" from
                                # a waiting message): the
                                # content is given, the name
                                # is who it came from, not
                                # an invented actor.
                                pass
                            elif not any(x in ("is", "are", "was",
                                             "were", "called",
                                             "named", "be")
                                       for x in _prev):
                                _subj.append(_pn)
                            break
                proper = _subj
            if proper and ungrounded:
                strip("name")
                continue
            # General anchored assertion carrying several
            # ungrounded content words: a specific fact
            # about a known topic that nobody gave. Strip.
            # V40.51: common-word anchoring alone (rain,
            # week) is general talk, not a known person/
            # topic -- the general strip needs a known
            # proper name in the clause.
            _g_proper = {_fold(x) for g in grounded
                         for x in re.findall(
                             r"\b[A-Z][a-z]{2,}\b", g)}
            if len(ungrounded) >= 4 and len(ungrounded) > 2 * len(anchored) \
                    and (_g_proper & set(words)):
                strip("known-topic")
                continue
            kept.append(clause)

        if not findings:
            return reply, False, []
        if kept:
            return " ".join(kept), True, findings
        # Empty-guarded fallback: a true held thing, or a
        # plain honest unknown. Never empty, never invented.
        # V40.50 (GPU V40.49): the fallback echoed the first
        # grounded sentence even when it was the person's own
        # question or an unrelated memory. Only a declarative
        # grounded sentence that actually overlaps what the
        # person just asked about may ride; otherwise the
        # plain honest unknown below.
        _ask = set(_content_words(user_text or ""))
        _best, _best_score = None, 0
        for g in grounded[1:]:
            for sent in _clauses(g):
                if sent.strip().endswith("?"):
                    continue
                if re.match(r"\s*(tell me|what|who|when|where|"
                            r"why|how|please|remind me)\b",
                            sent, re.I):
                    continue
                _words = set(_content_words(sent))
                if len(_words) < 3:
                    continue
                _score = len(_words & _ask)
                if _score > _best_score:
                    _best, _best_score = sent, _score
        if _best is not None and _best_score >= 2:
            return ("What I actually have is this: "
                    + _best), True, findings
        return ("I don't know that -- nobody told me, and I "
                "won't make it up."), True, findings
    except Exception:
        return reply, False, []


def _norm_clause(text):
    return " ".join(str(text or "").lower().split())
