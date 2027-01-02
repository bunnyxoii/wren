"""Full-history keyword search for the talk path (2026-11-09).

Wren saved every word of every conversation in runs/chat.jsonl,
but nothing in the talk path ever searched it — a talk turn only
ever retrieved distilled memory facts. So a fact that was never
pulled out as a memory row (or was pulled out worded differently)
was unreachable, however plainly it sat in the log. This module
is the look-back: when the owner asks about the past, or names a
known person or project, search the whole saved conversation for
the exact turns and hand a few of them to the brain as labelled
conversation — never as memory rows.

Ported natively from Android's ChatHistoryRecall (same word sets,
same discipline: a match needs a CONTENT word — pronouns,
question scaffolding and the question's own verbs are not topic
evidence, or "did we talk about madonna" matches a turn just
because both contain "did" / "talk" / "about"). One deliberate
divergence (2026-11-11): SCAFFOLD also holds "does" — it is the
same scaffolding as "did", and without it a "What does X ...?"
query matched every newer turn sharing only "does" and crowded
the topic turn out of the 3-turn block. The Android port needs
the same word added.

Pure logic, no brain, no file writes. The only file read is the
chat log itself, and a missing or corrupt log reads as empty —
never a crash, never a lost reply. The search is a keyword scan
over plain text: milliseconds even on thousands of turns, so a
false trigger costs nothing and the reply stays fast.

Whole-conversation thread (Bunny, Dec 19, 2026): Wren must hold
a real back-and-forth the way a person does — remembering what
the whole conversation is about and answering from it, never
falling back to a default answer or the model's general
knowledge, even an hour or a day after the conversation started.
The recent-turns block only carries the last few turns, so a
follow-up after a topic switch ("what about the second one?",
"back to the shed — actually make it blue instead") reached the
brain with no thread to follow. Referential follow-ups and
corrections now trigger the look-back too, and a turn that
strongly matches older conversation (two shared content words,
or one long distinctive word) pulls those exact turns in even
when it does not sound like a question about the past. Door
finds the turns; the brain explains in its own words.
"""

import difflib
import hashlib
import json
import os
import re
from pathlib import Path

# Android's ChatHistoryRecall sets, ported exactly.
STOP = {"the", "a", "an", "and", "or", "of", "to", "in", "is", "it",
        "i", "you", "do", "what", "that"}
VERBS = {"like", "likes", "liked", "love", "loves", "favourite",
         "favorite", "remember", "told", "tell", "said", "say", "know",
         "user", "preference"}
PRONOUNS = {"my", "me", "mine", "your", "yours", "we", "us", "our",
            "ours", "he", "she", "they", "him", "her", "them", "his",
            "hers", "their"}
SCAFFOLD = {"did", "does", "talk", "talked", "talking", "about",
            # V40.37: demonstratives/auxiliaries are not topic
            # evidence — "we already talked about this, what was
            # the name of my boat?" matched unrelated turns on
            # "this" alone and crowded out the NO-record answer.
            "this", "that", "these", "those", "there", "here",
            "was", "were", "been", "have", "has", "had", "will",
            "would", "can", "could", "just", "really", "again"}

# Android's one question definition (first word, or a trailing ?).
QUESTION_FIRST_WORDS = {
    "do", "does", "did", "is", "are", "was", "were", "can", "could",
    "what", "which", "who", "when", "where", "why", "how",
}
QUESTION_CONTRACTIONS = ("how's", "what's", "who's", "where's",
                         "when's", "why's")

# Words that make a question a question ABOUT THE PAST.
PAST_WORDS = {"remember", "said", "say", "told", "was", "were", "did",
              "when", "before", "earlier", "ago", "last", "yesterday",
              "used", "happened", "ever"}

# Time / event words: only a trigger inside a question — "last
# summer was hot" is a statement about now, not a look-back, and
# must not pay for a search on every turn that mentions a season.
TIME_WORDS = {"yesterday", "today", "tomorrow", "last", "week",
              "month", "year", "summer", "winter", "spring", "fall",
              "autumn", "morning", "night", "ago", "earlier", "before",
              "when"}

def _excerpt(text, query_words=None, cap=300):
    """Quote a long turn by its distinctive sentences, not its
    head (V40.50, GPU V40.49 huge-info): a fact buried after
    pages of filler was cut off by head-truncation, so the
    brain never saw it. Door finds the sentences that carry
    the turn's distinctive content (query overlap first, then
    proper names / numbers / rare long words); the brain
    explains from them. Short turns pass whole."""
    text = " ".join((text or "").split())
    if len(text) <= cap:
        return text
    sents = [x.strip() for x in re.split(r"(?<=[.!?])\s+", text)
             if x.strip()]
    if len(sents) <= 1:
        return text[:cap].rstrip() + "…"
    from collections import Counter
    freq = Counter()
    for sent in sents:
        freq.update(set(content_words(sent)))
    qw = set(query_words or ())
    def score(sent):
        words = content_words(sent)
        rare = sum(1 for w in words if freq[w] == 1 and len(w) >= 6)
        proper = len(re.findall(r"\b[A-Z][a-z]{2,}\b", sent[1:]))
        nums = len(re.findall(r"\d", sent))
        return (3 * len(words & qw) + rare + 2 * proper + nums)
    ranked = sorted(range(len(sents)),
                    key=lambda i: (-score(sents[i]), i))
    picked, used = [], 0
    for i in ranked:
        if score(sents[i]) <= 0 and picked:
            break
        add = len(sents[i]) + 1
        if picked and used + add > cap:
            continue
        picked.append(i); used += add
        if used >= cap:
            break
    if not picked:
        return text[:cap].rstrip() + "…"
    out = " … ".join(sents[i] for i in sorted(picked))
    return out[:cap + 40].rstrip() + ("…" if len(out) > cap else "")


MAX_TURNS = 3          # a few turns, not one — and never the whole log
MAX_TURN_CHARS = 300   # one turn is quoted short, never a wall of text

# Referential follow-ups and corrections (Dec 19, 2026): turns
# whose meaning lives in earlier conversation even though they
# name no topic of their own — "the second one", "that one",
# "back to...", "actually, instead...". Whole phrases, matched
# on word boundaries, so ordinary chat containing "one" or
# "actually" in passing is not enough on its own: the phrase
# must point back at something already said.
REFERENTIAL_PHRASES = (
    "second one", "first one", "third one", "fourth one",
    "last one", "other one", "that one", "this one",
    "those ones", "these ones", "same one", "the one we",
    "the one you", "the one i", "what about it",
    "what about that", "what about them", "what about this",
    "and then what", "back to the", "back to that",
    "as i was saying", "like i said", "like you said",
    "not that one", "instead of that", "change that to",
    "do that again", "the other thing", "that thing we",
    "the thing we", "what we picked", "what we chose",
    "what we decided", "we decided", "we picked",
)
CORRECTION_PHRASES = (
    "no wait", "i meant", "actually make it",
    "actually change", "forget that", "scratch that",
    "instead make", "make it instead",
)

_WORD_RE = re.compile(r"[a-z0-9]+")


def tokens(text):
    """Lowercase word tokens, single letters and stopwords dropped."""
    return [t for t in _WORD_RE.findall((text or "").lower())
            if len(t) > 1 and t not in STOP]


def content_words(text):
    """Real topic words: verbs, pronouns and question scaffolding stripped."""
    return {t for t in tokens(text)
            if t not in VERBS and t not in PRONOUNS and t not in SCAFFOLD}


def is_question(text):
    """Android's question definition: trailing ?, or a question first word."""
    lower = (text or "").strip().lower()
    if not lower:
        return False
    if lower.endswith("?"):
        return True
    first = lower.split(None, 1)[0]
    return (first in QUESTION_FIRST_WORDS
            or first.startswith(QUESTION_CONTRACTIONS))


def is_past_question(text):
    """A question about the past: a question shape plus a past word."""
    if not is_question(text):
        return False
    return bool(set(tokens(text)) & PAST_WORDS)


def names_mentioned(text, names):
    """Known names (people, projects) mentioned as whole words, not substrings.

    "Marisol" must not fire on "marisolate". A multi-word name
    ("Mary Jane") matches as a whole phrase.
    """
    lower = (text or "").lower()
    found = []
    for name in names or []:
        clean = (name or "").strip().lower()
        if not clean:
            continue
        if re.search(r"\b" + re.escape(clean) + r"\b", lower):
            found.append(name)
    return found


def is_referential_followup(text):
    """A turn that points back at earlier conversation without
    naming its topic: "what about the second one?", "back to
    the shed", "no wait, I meant the other one". Its meaning
    is in the thread, so the thread must reach the brain —
    otherwise the model guesses or defaults (Bunny, Dec 19).
    """
    lower = " " + " ".join((text or "").lower().split()) + " "
    return any((" " + phrase + " ") in lower
               or (" " + phrase + "?") in lower
               or (" " + phrase + ",") in lower
               or (" " + phrase + ".") in lower
               for phrase in REFERENTIAL_PHRASES + CORRECTION_PHRASES)


# Plain-language recall cues (Bunny, Dec 24 2026 02:30-02:31):
# "if Wren isn't thinking of something... You should be able
# to say we talked about this or how do you not remember or
# anything in plain language someone could say and Wren should
# know to check the other memory" / "we already talked about
# this .... Or anything so wren would know to look through
# the other memory stuff". Intent, not exact phrases: the
# door recognises the recall intent (typos included), finds
# candidate turns in the other memory, and the BRAIN decides
# what it means and explains in its own words. Casual talk
# with no recall intent does not trigger a memory dump.
_RECALL_KEYWORDS = ("remember", "talked", "told", "forget",
                    "forgot", "already", "before", "earlier",
                    "discussed", "mentioned", "familiar")
_RECALL_PHRASES = (
    "we talked", "we already talked", "talked about this",
    "talked about that", "already talked", "we discussed",
    "we went over", "went over this", "i told you",
    "told you about", "told you this", "you told me",
    "remember when", "remember that", "remember this",
    "do you remember", "dont you remember", "don't you remember",
    "how do you not remember", "why dont you remember",
    "why don't you remember", "you dont remember",
    "you don't remember", "did you forget", "you forgot",
    "thing from before", "that thing from", "the thing we",
    "that thing we", "you know the thing", "you know what i mean",
    "ring a bell", "sound familiar", "sounds familiar",
    "think back", "look back", "check your memory",
    "look through your memory", "search your memory",
    "we said", "like we said", "as we said", "we covered",
    "covered this", "been through this", "come on you know",
    "you know this", "from before", "the other day we",
    "last time we", "when we talked", "what did we decide",
    "what did we say", "what was that thing",
)


def _fuzzy_has(words, keyword):
    for w in words:
        if w == keyword:
            return True
        if len(w) >= 4 and difflib.SequenceMatcher(
                None, w, keyword).ratio() >= 0.78:
            return True
    return False


def is_recall_cue(text):
    """True when a turn, in any plain words (typos included),
    asks Wren to recall / look through its other memory.
    Door-side intent recognition only — the brain decides
    and explains. Never raises."""
    try:
        raw = " ".join((text or "").lower().split())
        if not raw:
            return False
        words = ["you" if w == "u" else w for w in _WORD_RE.findall(raw)]
        norm = " " + " ".join(words) + " "
        if any((" " + ph + " ") in norm or norm.strip().startswith(ph)
               for ph in _RECALL_PHRASES):
            return True
        # Fuzzy families: (remember/forget) addressed to Wren,
        # (talked/told/discussed) + (already/before/earlier/this/that/we)
        rememberish = (_fuzzy_has(words, "remember")
                       or _fuzzy_has(words, "forget")
                       or _fuzzy_has(words, "forgot"))
        talkish = (_fuzzy_has(words, "talked")
                   or _fuzzy_has(words, "told")
                   or _fuzzy_has(words, "discussed")
                   or _fuzzy_has(words, "mentioned"))
        backish = (_fuzzy_has(words, "already")
                   or _fuzzy_has(words, "before")
                   or _fuzzy_has(words, "earlier")
                   or "this" in words or "that" in words)
        if rememberish and ("you" in words or "we" in words
                            or "when" in words or "?" in raw):
            return True
        if talkish and backish and ("we" in words or "you" in words
                                    or "i" in words):
            return True
        if _fuzzy_has(words, "familiar") and "you" in words:
            return True
        return False
    except Exception:
        return False


def should_search_history(text, people_names=None, project_names=None):
    """Does this turn warrant a look back through the whole conversation?

    Fires when the owner asks about the past, or names a known
    person or project (in any turn — the earlier turns about that
    person are relevant context for the reply, not just for
    questions), or mentions a time or event inside a question,
    or points back at the thread itself (a referential
    follow-up or a correction — Dec 19, 2026). Ordinary chat
    with no thread reference never fires on its own; a strong
    topic match against older turns is handled separately in
    history_block_for_turn.
    """
    if not (text or "").strip():
        return False
    if is_recall_cue(text):
        return True
    if is_past_question(text):
        return True
    if is_referential_followup(text):
        return True
    if names_mentioned(text, people_names):
        return True
    if names_mentioned(text, project_names):
        return True
    if is_question(text) and set(tokens(text)) & TIME_WORDS:
        return True
    return False


def load_turns(chat_log_path):
    """Every saved turn, oldest first. A missing or corrupt log reads as empty."""
    turns = []
    try:
        with open(chat_log_path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(row, dict):
                    # A non-object line (a bare number, a string,
                    # a list) is not a turn — skipping it keeps
                    # one bad line from killing the whole look-back.
                    continue
                text = (row.get("text") or "").strip()
                if not text:
                    continue
                turns.append({
                    "date": row.get("date") or "",
                    "time": row.get("time") or "",
                    "speaker": row.get("speaker") or "",
                    "text": text,
                })
    except OSError:
        return []
    return turns


def _synonym_words(words):
    """Synonyms of a content-word set, stemmed both sides via
    forever_memory's table (V40.28 semantic-ish retrieval:
    "earn" reaches a turn saying "salary", "car" reaches
    "truck"). Exact words stay exact in search_turns — a
    synonym match ranks below an exact match and never
    counts as the question's own word. Never raises."""
    try:
        from tools import forever_memory as _fm
        out = set()
        for w in words or ():
            out |= set(_fm._SYNONYMS.get(_fm._stem(w), ()))
        return out
    except Exception:
        return set()


def _stemmed(words):
    try:
        from tools import forever_memory as _fm
        return {_fm._stem(w) for w in words or ()}
    except Exception:
        return set(words or ())


def search_turns(turns, query, limit=MAX_TURNS, min_shared=1):
    """The turns sharing the most content words with the query.

    Ranked by exact shared-word count, then synonym-shared
    count, then newest first (a newer turn about the same
    thing is usually the one the owner means — and a
    correction is newer than what it corrects). The question
    itself is excluded. A turn sharing fewer than
    `min_shared` content words (exact + synonym combined,
    with at least the exact/long-word strength below) never
    matches; one long distinctive exact word (7+ letters)
    counts as strong on its own when min_shared is 2, and a
    single synonym-only overlap never triggers the
    untriggered strong-match look-back. Returns at most
    `limit` turns, each capped at MAX_TURN_CHARS, with its
    exact-log pointer (index) carried for the thread record.
    """
    query_words = content_words(query)
    if not query_words:
        return []
    # V40.48 (GPU V40.47 Gerald recall): rank by how
    # distinctive the shared words are, not just how many —
    # common words ("called", "workshop" in a workshop-heavy
    # log) crowded the planted turn out of the block.
    import math as _math
    _df = {}
    for _t in turns or []:
        for _w in content_words(_t.get("text") or ""):
            _df[_w] = _df.get(_w, 0) + 1
    _n = max(1, len(turns or []))
    def _idf(w):
        return _math.log(1.0 + _n / (1.0 + _df.get(w, 0)))
    query_synonyms = _synonym_words(query_words)
    query_text = (query or "").strip()
    scored = []
    for i, turn in enumerate(turns or []):
        text = turn.get("text") or ""
        if text.strip() == query_text:
            continue
        turn_words = content_words(text)
        shared = query_words & turn_words
        syn_shared = query_synonyms & _stemmed(turn_words)
        # A synonym that is also an exact shared word is exact.
        syn_shared -= _stemmed(shared)
        strong = len(shared) >= min_shared or (
            min_shared > 1
            and any(len(w) >= 7 for w in shared)) or (
            len(shared) + len(syn_shared) >= max(min_shared, 2)
            and bool(shared or len(syn_shared) >= 2)) or (
            min_shared == 1 and bool(syn_shared))
        if not strong:
            continue
        scored.append((sum(_idf(w) for w in shared),
                       len(shared), len(syn_shared), i, turn))
    scored.sort(key=lambda s: (s[0], s[1], s[2], s[3]),
                reverse=True)
    out = []
    for _score, _shared, _syn, _i, turn in scored[:limit]:
        text = _excerpt((turn.get("text") or "").strip(),
                        query_words)
        out.append({"date": turn.get("date") or "",
                    "time": turn.get("time") or "",
                    "speaker": turn.get("speaker") or "",
                    "text": text, "index": _i})
    return out


def format_history_block(turns):
    """The found turns as a labelled prompt block, or "" when none.

    Labelled as conversation — exact words from the chat log,
    never as memory rows — so the brain (and the owner, if the
    words are ever quoted back) can tell the two sources apart.
    """
    if not turns:
        return ""
    # V40.38: oldest first, newest last — search ranking put
    # a correction before the choice it corrected, hiding
    # which came later (GPU thread24.second_one answered the
    # older lantern choice instead of the newest boathouse
    # one). Turns without an index keep their given order.
    turns = sorted(turns, key=lambda t: t.get("index")
                   if isinstance(t.get("index"), int) else -1)
    lines = ["From our earlier conversation (exact words, not "
             "memories; oldest first, newest last):"]
    for turn in turns:
        who = "you" if turn.get("speaker") == "owner" else "me"
        when = turn.get("date") or ""
        if turn.get("time"):
            when = (when + " " + turn["time"]).strip()
        lines.append("- [%s, %s] %s" % (when, who, turn.get("text") or ""))
    lines.append("Answer from this conversation — what was actually "
                 "said and decided here — not from general knowledge "
                 "and never with a default answer. If a later turn "
                 "corrected an earlier one, the correction is what "
                 "stands: answer with the corrected value only, and "
                 "do not repeat the superseded value or name the "
                 "superseded option as the pick, unless the owner "
                 "asks what it changed from. A follow-up that names "
                 "no topic of its own ('what about the second one?', "
                 "'that one') points at the MOST RECENT choice or "
                 "correction in these turns, not an older one.")
    # V40.40 (local test Dec 24): this line made the brain
    # refuse ordinary general knowledge ("capital of Norway"
    # paired with an unknown shed colour) because Oslo was
    # not in the turns. The not-in-turns rule is only for
    # facts about the owner/conversation.
    lines.append("If a fact about the owner or this conversation "
                 "is not in these turns, say so plainly instead of "
                 "guessing. Ordinary general knowledge you actually "
                 "know is still yours to answer in your own words "
                 "even when it is not in these turns — answer what "
                 "you know, and say plainly only the part you "
                 "do not know.")
    lines.append("These are exact words from earlier — what was said "
                 "then, not a rule you must keep. You may change your "
                 "mind when you have a better reason.")
    return "\n".join(lines)


def history_block_for_turn(text, people_names=None, project_names=None,
                           chat_log_path=None, limit=5):
    """The whole look-back in one call: trigger, load, search, format.

    Returns "" when the log cannot be read or nothing matches —
    the caller just prepends the block when it is non-empty, and
    the reply path is unchanged otherwise. Never raises.

    A triggered search (past question, named person/project,
    referential follow-up, correction) matches on one content
    word, as before. An untriggered turn still gets a
    strong-match look-back over the turns OLDER than the recent
    window (the recent block already carries those): two shared
    content words, or one long distinctive word, pulls the exact
    older turns in — so returning to a subject after a topic
    switch, an hour or a day later, answers from the
    conversation instead of the model's general knowledge
    (Bunny, Dec 19, 2026). A weak one-word overlap in ordinary
    chat pulls nothing.
    """
    try:
        if chat_log_path is None:
            return ""
        turns = load_turns(chat_log_path)
        # V40.44: ordinal follow-up / corrected value resolve
        # door-side first — most recent pair / new value only,
        # older pairs and superseded values cannot win.
        _ord_block, _chosen = resolve_ordinal_choice(text, turns)
        _corr_block = correction_block(text, chat_log_path)
        _resolved = "\n\n".join(
            b for b in (_ord_block, _corr_block) if b)
        if _resolved and not is_recall_cue(text):
            if should_search_history(text, people_names,
                                     project_names):
                _found = search_turns(turns, text, limit=limit)
                _hist = format_history_block(_found)
                return _resolved + ("\n\n" + _hist if _hist else "")
            return _resolved
        if is_recall_cue(text):
            # Plain-language recall cue: look through the other
            # memory. Topic words search first; a cue naming no
            # topic ("we already talked about this") gets the
            # most recent older turns as candidates — the brain
            # decides which, if any, is the thing meant.
            found = search_turns(turns, text, limit=max(limit, 5))
            # Topic named but absent from every older turn:
            # explicit not-found, no recent-turn candidates to
            # invent from (V40.35: invented a boat name).
            # V40.37: whole-word topic check only — a substring
            # check let generic "this" (in "this might be...")
            # count as the topic being present, so unrelated
            # turns were handed over instead of NO record.
            _topic = content_words(text) - {
                "name", "again", "right", "thing", "before", "how",
                "why", "when", "where", "who",
                "already", "talked", "remember", "this", "that",
                "these", "those", "was", "were", "what"}
            _older_words = set()
            for _t in turns:
                if _t.get("text", "").strip() != (text or "").strip():
                    _older_words |= content_words(_t.get("text") or "")
            if _topic and not (_topic & _older_words):
                return ("You looked through your other memory "
                        "for this and found NO record of it — it "
                        "is not in the earlier conversation. Say "
                        "so plainly in your own words and ask for "
                        "a hint. Never invent a name or detail, "
                        "never pretend you talked about it, and never "
                        "say anything like 'as an AI I don't "
                        "remember'.")
            if _topic:
                # Only turns actually about the named topic may
                # ride — never generic-word neighbours.
                found = [f for f in found
                         if _topic & content_words(f.get("text") or "")]
                # V40.48: the newest turns about the topic
                # always ride a recall cue — the thing just
                # talked about must not be crowded out by
                # older same-topic turns (Gerald, GPU V40.47).
                _have = {f.get("index") for f in found}
                _newest = []
                for _i in range(len(turns) - 1, -1, -1):
                    _t = turns[_i]
                    if (_t.get("text") or "").strip() == \
                            (text or "").strip():
                        continue
                    if _topic & content_words(_t.get("text") or ""):
                        _newest.append(_i)
                    if len(_newest) >= 3:
                        break
                for _i in _newest:
                    if _i not in _have:
                        _t = turns[_i]
                        found.append({
                            "date": _t.get("date") or "",
                            "time": _t.get("time") or "",
                            "speaker": _t.get("speaker") or "",
                            "text": _excerpt(
                                _t.get("text") or "", _topic),
                            "index": _i})
            if not found:
                older = [t for t in turns
                         if t.get("text", "").strip()
                         != (text or "").strip()]
                found = [{"date": t.get("date") or "",
                          "time": t.get("time") or "",
                          "speaker": t.get("speaker") or "",
                          "text": _excerpt(t.get("text") or "",
                                           _topic),
                          "index": i}
                         for i, t in enumerate(older[-8:], start=max(0, len(older)-8))]
            block = format_history_block(found)
            note = ("Your person is asking you to recall — in "
                    "plain words, they mean: look through your "
                    "other memory (earlier conversation, stored "
                    "self, important/need, lived episodes) for "
                    "the thing they mean, even if you were not "
                    "thinking of it. Answer from what you find, "
                    "in your own words. If you genuinely cannot "
                    "find it, say so plainly and ask for a hint "
                    "— never pretend, never give a default or "
                    "model-only answer, and never say anything "
                    "like 'as an AI I don't remember'.")
            return (block + "\n" + note) if block else note
        if should_search_history(text, people_names, project_names):
            found = search_turns(turns, text, limit=limit)
        else:
            older = turns[:-RECENT_MAX_TURNS] \
                if len(turns) > RECENT_MAX_TURNS else []
            found = search_turns(older, text, limit=limit,
                                 min_shared=2)
        return format_history_block(found)
    except Exception:
        return ""


RECENT_MAX_TURNS = 16
RECENT_MAX_CHARS = 3600


def recent_window_for_budget(prompt_budget):
    """(max_turns, max_chars) for the recent-thread block.
    V40.33 need-based: the window scales
    with the brain's need-sized prompt budget — a large brain
    holds far more of the conversation itself instead of
    a fixed 16 turns / 3600 chars. Weak budgets keep the
    small window. The prompt trimmer remains the physical
    safety net."""
    try:
        budget = int(prompt_budget or 0)
    except Exception:
        budget = 0
    if budget <= 3600:
        return RECENT_MAX_TURNS, RECENT_MAX_CHARS
    # Thread may use up to a quarter of the prompt budget
    # (chars ~= 4/token), turns to match.
    max_chars = budget  # budget/4 tokens * 4 chars
    return max(RECENT_MAX_TURNS, max_chars // 225), max_chars


def recent_turns_block(chat_log_path, current_text=None,
                       max_turns=RECENT_MAX_TURNS,
                       max_chars=RECENT_MAX_CHARS):
    """The last few turns of the conversation as a labelled
    prompt block, or "" when there are none (Dec 19, 2026:
    natural, coherent conversation). The talk prompt carried
    memory rows and a triggered history search, but never
    the conversation itself — so a follow-up ("and then?",
    "lol, exactly", "what about the second one?") reached
    the brain with nothing to follow up from, unless a
    memory row happened to be distilled from it. The recent
    turns are the thread: what was just said, by whom, in
    order, capped short so they never crowd out the reply.
    The current turn is excluded (it is the prompt itself,
    and both talk paths log it before the brain runs).
    Labelled as already-said, never to be repeated back.
    Never raises."""
    try:
        if not chat_log_path:
            return ""
        turns = load_turns(chat_log_path)
        current = (current_text or "").strip()
        # The current turn, already logged by the caller, is
        # the prompt itself — never also a "recent" turn.
        # Any person speaker counts (owner, a named guest in
        # the room), not only "owner"; Wren's own last reply
        # is never the current turn.
        if turns and current and \
                turns[-1].get("speaker") != "helper" and \
                (turns[-1].get("text") or "").strip() == current:
            turns = turns[:-1]
        # Private messages for another person ("Tell Violet
        # that dinner is at 7") and their confirmations never
        # ride the recent thread into someone else's prompt --
        # the delivery door alone carries them, to their person.
        turns = [t for t in turns if not re.match(
            r"\s*tell\s+[A-Z][\w'-]*\s+(that\b|:)",
            t.get("text") or "", re.I)
            and not re.search(
                r"pass that on to [A-Z]",
                t.get("text") or "")]
        turns = turns[-max_turns:]
        if not turns:
            return ""
        header = ("Recent conversation, oldest first — this "
                  "is the thread you are in the middle of, "
                  "whenever it started. Answer the NEW message "
                  "— the one after these turns — naturally, "
                  "from what was actually said here. Your "
                  "previous reply below answered the previous "
                  "message; it is never the answer to the new "
                  "one, so do not repeat it or any of these "
                  "turns back, and do not fall back to a "
                  "default answer. If the new message changes "
                  "the topic, follow the new topic.")
        rendered = []
        for turn in turns:
            _speaker = (turn.get("speaker") or "").strip()
            if _speaker == "helper":
                who = "You said"
            elif _speaker in ("", "owner"):
                who = "They said"
            else:
                who = "%s said" % _speaker
            when = turn.get("date") or ""
            if turn.get("time"):
                when = (when + " " + turn["time"]).strip()
            text = _excerpt(turn.get("text") or "",
                            content_words(current))
            rendered.append(
                "- [%s] %s: %s" % (when, who, text) if when
                else "- %s: %s" % (who, text))
        # Newest first into the budget, then rendered oldest
        # first (Round 2): filling oldest-first let a few
        # long older turns crowd the NEWEST turns — the ones
        # a follow-up actually follows — out of the block
        # entirely. The newest turn always rides, even if it
        # alone busts a tiny budget.
        picked = []
        used = len(header)
        for line in reversed(rendered):
            if picked and used + len(line) + 1 > max_chars:
                break
            picked.append(line)
            used += len(line) + 1
        if not picked:
            return ""
        recent_block = "\n".join(
            [header] + list(reversed(picked)))
        # V40.28: the rolling thread record rides with the
        # recent window — decisions/corrections/open loops
        # and the summary of what left the window, with
        # exact-log pointers. Updating it here is what wires
        # it into every talk turn with no caller change; it
        # is append-only, idempotent and guarded, so a
        # record failure never breaks the reply. The record
        # block is separate (blank line) so the prompt
        # trimmer can reserve it ahead of static blocks.
        try:
            _record = update_thread_record(chat_log_path)
            _record_block = thread_record_block(_record)
        except Exception:
            _record_block = ""
        if _record_block:
            return _record_block + "\n\n" + recent_block
        return recent_block
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# Rolling thread record (V40.28 THREAD)
#
# The recent window, however large, still ends. What must not
# end is the thread's shape: what was decided, what was
# corrected (the correction stands), what is still open, and
# a rolling summary of the older conversation — each entry
# carrying an exact-log pointer (turn index + date/time +
# hash) back to the words themselves in runs/chat.jsonl.
# The record is persisted (self/thread_record.json beside the
# tree that owns the log), append-only, and never deleted:
# a superseded decision stays in the record marked as
# superseded, an open loop stays until a later entry closes
# it in words. Casual and task turns are kept in separate
# lanes so a long casual chat cannot bury a task decision
# and a task run cannot bury the casual thread. Extraction
# is deterministic (the door finds it); the brain explains
# and decides in its own words from the record + exact turns.
# Updating is idempotent: re-scanning the same log adds
# nothing twice (dedupe on kind + pointer index + hash).
# ---------------------------------------------------------------------------

THREAD_RECORD_NAME = "thread_record.json"
_SUMMARY_CHUNK_TURNS = 12
_ENTRY_MAX_CHARS = 280

_TASK_MARKERS = re.compile(
    r"\b(build|built|fix|fixed|make|made|write|wrote|code|"
    r"coding|file|files|run|running|test|tests|testing|"
    r"install|download|upload|ship|deploy|buy|order|send|"
    r"email|research|look up|search for|plan|planned|task|"
    r"project|app|program|script|bug|error|deadline|"
    r"appointment|meeting|remind|reminder|schedule|"
    r"workbench|github|drive|kaggle|gpu)\b", re.I)
_DECISION_RE = re.compile(
    r"\b(we (?:decided|picked|chose|agreed)|decided on|"
    r"let'?s go with|go with|the one we (?:picked|chose|"
    r"decided)|picked for|chose for|it is settled|"
    r"final choice|we will use|we'?ll use)\b", re.I)
_CORRECTION_RE = re.compile(
    r"\b(no wait|i meant|actually,? (?:make|change|it|the)|"
    r"forget that|scratch that|instead make|make it instead|"
    r"not that one|change that to|correction:|"
    r"the other one)\b", re.I)
_OPEN_LOOP_RE = re.compile(
    r"\b(still need|still needs|need to|needs to|"
    r"don'?t forget|remind me|to-?do|unfinished|"
    r"later we|we still have to|have to finish|"
    r"not done yet|still open|waiting on|"
    r"when you get a chance)\b", re.I)


def classify_lane(text):
    """ "task" when the turn is about doing/building/fixing/
    arranging something, else "casual". A lane is a filing
    distinction, never a judgment: both lanes are kept and
    both reach the brain, separately labelled."""
    return "task" if _TASK_MARKERS.search(text or "") else "casual"


def thread_record_path(chat_log_path):
    """Where the rolling record lives for a chat log:
    self/thread_record.json in the tree that owns
    runs/chat.jsonl; beside the log otherwise (tests)."""
    p = Path(chat_log_path)
    if p.parent.name == "runs":
        return p.parent.parent / "self" / THREAD_RECORD_NAME
    return p.parent / THREAD_RECORD_NAME


def _turn_hash(turn):
    raw = "%s|%s|%s|%s" % (turn.get("date") or "",
                           turn.get("time") or "",
                           turn.get("speaker") or "",
                           turn.get("text") or "")
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _pointer(index, turn):
    return {"index": index, "date": turn.get("date") or "",
            "time": turn.get("time") or "",
            "speaker": turn.get("speaker") or "",
            "hash": _turn_hash(turn)}


def empty_thread_record():
    return {"version": 1, "entries": [], "summary_chunks": [],
            "covered_until": -1, "scanned_until": -1,
            "scanned_hash": ""}


def load_thread_record(record_path):
    """The persisted record, or an empty one. A corrupt file
    reads as empty here; update_thread_record quarantines it
    (never deletes) before writing a fresh one."""
    try:
        data = json.loads(
            Path(record_path).read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return empty_thread_record()
        out = empty_thread_record()
        if isinstance(data.get("entries"), list):
            out["entries"] = [e for e in data["entries"]
                              if isinstance(e, dict)]
        if isinstance(data.get("summary_chunks"), list):
            out["summary_chunks"] = [
                c for c in data["summary_chunks"]
                if isinstance(c, dict)]
        for key in ("covered_until", "scanned_until"):
            try:
                out[key] = int(data.get(key, -1))
            except (TypeError, ValueError):
                out[key] = -1
        out["scanned_hash"] = str(data.get("scanned_hash") or "")
        return out
    except Exception:
        return empty_thread_record()


def _extract_entries(turns, start_index=0):
    """Decision / correction / open-loop entries from turns,
    deterministic, each with its exact-log pointer and lane.
    A correction supersedes earlier standing decisions in
    the same lane (marked, never deleted) when it names the
    same topic words — conservatively, only on a shared
    content word, so an unrelated correction never retires
    a decision it was not about."""
    entries = []
    for i, turn in enumerate(turns or [], start=start_index):
        text = " ".join((turn.get("text") or "").split())
        if not text:
            continue
        lane = classify_lane(text)
        kinds = []
        if _CORRECTION_RE.search(text):
            kinds.append("correction")
        if _DECISION_RE.search(text):
            kinds.append("decision")
        if _OPEN_LOOP_RE.search(text):
            kinds.append("open_loop")
        for kind in kinds:
            entries.append({
                "kind": kind, "lane": lane,
                "text": text[:_ENTRY_MAX_CHARS],
                "pointer": _pointer(i, turn),
                "status": "standing" if kind == "decision"
                          else "open" if kind == "open_loop"
                          else "recorded",
            })
    return entries


def _summary_chunk(turns, start, end):
    """One rolling-summary chunk over turns[start:end+1]:
    an extractive gist (each turn clipped, in order) with
    the exact-log range pointer. The gist is a signpost,
    never a replacement: the exact words stay in the log
    at the pointer."""
    pieces = []
    lanes = {"casual": 0, "task": 0}
    for turn in turns[start:end + 1]:
        text = " ".join((turn.get("text") or "").split())
        if not text:
            continue
        lanes[classify_lane(text)] += 1
        who = "you" if turn.get("speaker") == "owner" else "me"
        pieces.append("%s: %s" % (who, text[:90]))
    gist = "; ".join(pieces)[:700]
    first, last = turns[start], turns[end]
    return {
        "gist": gist, "lanes": lanes,
        "pointer": {
            "start_index": start, "end_index": end,
            "start_date": first.get("date") or "",
            "start_time": first.get("time") or "",
            "end_date": last.get("date") or "",
            "end_time": last.get("time") or "",
            "hash": hashlib.sha256(
                "|".join(_turn_hash(t)
                         for t in turns[start:end + 1]
                         ).encode("utf-8")).hexdigest()[:16],
        },
    }


def update_thread_record(chat_log_path, turns=None,
                         record_path=None):
    """Fold the chat log into the persisted rolling record
    and return it. Append-only and idempotent; never
    deletes an entry or a chunk; a corrupt record file is
    quarantined aside (kept), never overwritten from blank.
    Never raises — on any failure the in-memory record is
    returned and the reply path carries on."""
    try:
        if turns is None:
            turns = load_turns(chat_log_path)
        path = Path(record_path) if record_path else \
            thread_record_path(chat_log_path)
        # Corrupt-file guard: existing unreadable bytes are
        # moved aside, never destroyed.
        if path.exists():
            try:
                json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                try:
                    kept = path.with_name(
                        path.name + ".corrupt-"
                        + hashlib.sha256(
                            path.read_bytes()).hexdigest()[:8])
                    if not kept.exists():
                        os.replace(path, kept)
                except Exception:
                    return load_thread_record(path)
        record = load_thread_record(path)
        seen = {(e.get("kind"),
                 (e.get("pointer") or {}).get("index"),
                 (e.get("pointer") or {}).get("hash"))
                for e in record["entries"]}
        # Append-only fast path: only scan turns past the
        # last scanned pointer, verified by its hash. A log
        # that shrank or changed under the pointer rescans
        # whole (dedupe keeps it idempotent, nothing is
        # ever removed from the record).
        scanned = record.get("scanned_until", -1)
        if 0 <= scanned < len(turns) and \
                record.get("scanned_hash") == \
                _turn_hash(turns[scanned]):
            scan_from = scanned + 1
        elif scanned >= len(turns) and turns and \
                record.get("scanned_hash") == \
                _turn_hash(turns[-1]):
            scan_from = len(turns)
        else:
            scan_from = 0
        fresh = [e for e in _extract_entries(
                    turns[scan_from:], start_index=scan_from)
                 if (e["kind"], e["pointer"]["index"],
                     e["pointer"]["hash"]) not in seen]
        if turns:
            record["scanned_until"] = len(turns) - 1
            record["scanned_hash"] = _turn_hash(turns[-1])
        if fresh:
            record["entries"].extend(fresh)
            record["entries"].sort(
                key=lambda e: (e.get("pointer") or {})
                .get("index", 0))
            # Corrections retire same-lane, same-topic
            # standing decisions — marked, never deleted.
            for entry in fresh:
                if entry.get("kind") != "correction":
                    continue
                corr_words = content_words(entry.get("text") or "")
                for other in record["entries"]:
                    if other.get("kind") != "decision" or \
                            other.get("status") != "standing" or \
                            other.get("lane") != entry.get("lane"):
                        continue
                    if (other.get("pointer") or {}).get(
                            "index", 0) >= \
                            (entry.get("pointer") or {}).get(
                                "index", 0):
                        continue
                    if corr_words & content_words(
                            other.get("text") or ""):
                        other["status"] = "superseded"
                        other["superseded_by"] = \
                            entry.get("pointer")
        # Rolling summary over turns that have left the
        # recent window and are not covered yet.
        covered = record.get("covered_until", -1)
        horizon = len(turns) - RECENT_MAX_TURNS - 1
        changed = bool(fresh) or scan_from < len(turns)
        while covered < horizon:
            end = min(covered + _SUMMARY_CHUNK_TURNS, horizon)
            record["summary_chunks"].append(
                _summary_chunk(turns, covered + 1, end))
            covered = end
            changed = True
        record["covered_until"] = covered
        if changed:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(record, indent=2),
                           encoding="utf-8")
            os.replace(tmp, path)
        return record
    except Exception:
        try:
            return load_thread_record(
                record_path or thread_record_path(chat_log_path))
        except Exception:
            return empty_thread_record()


def _pointer_label(pointer):
    pointer = pointer or {}
    when = " ".join(x for x in (pointer.get("date") or "",
                                pointer.get("time") or "")
                    if x).strip()
    return "[log #%s%s]" % (pointer.get("index", "?"),
                            (" " + when) if when else "")


def thread_record_block(record, max_chars=1400):
    """The rolling record as a labelled prompt block:
    standing decisions, corrections and open loops (casual
    and task lanes labelled separately), then the latest
    rolling-summary chunks — every line with its exact-log
    pointer. "" when the record is empty. Fitted newest-
    first into max_chars; corrections/decisions/open loops
    outlive summary gist. Never raises."""
    try:
        entries = [e for e in (record or {}).get("entries", [])
                   if isinstance(e, dict)]
        chunks = [c for c in
                  (record or {}).get("summary_chunks", [])
                  if isinstance(c, dict) and c.get("gist")]
        if not entries and not chunks:
            return ""
        header = ("Thread record — rolling summary, decisions, "
                  "corrections and open loops from our whole "
                  "conversation (pointers are exact chat-log "
                  "turns; a correction stands over what it "
                  "corrected — answer with the corrected value "
                  "only, never name the superseded option as "
                  "the pick; a topic-less follow-up points at "
                  "the most recent choice or correction):")
        lines = []  # (keep_priority, order, text)
        order = 0
        # V40.45: distinct priorities — at equal priority
        # newest-first fit let an open loop crowd the
        # correction/decision out of the small decide
        # block (amber decision dropped, GPU V40.44).
        for kind, label, pri in (
                ("correction", "Correction", 5),
                ("decision", "Decision", 4),
                ("open_loop", "Open loop", 3)):
            picked = [e for e in entries
                      if e.get("kind") == kind and
                      e.get("status") != "superseded"][-4:]
            for e in picked:
                order += 1
                lines.append((pri, order,
                              "- %s (%s thread) %s: %s"
                              % (label, e.get("lane") or "casual",
                                 _pointer_label(e.get("pointer")),
                                 e.get("text") or "")))
        for chunk in chunks[-2:]:
            order += 1
            ptr = chunk.get("pointer") or {}
            lines.append((1, order,
                          "- Rolling summary [log #%s-#%s %s]: %s"
                          % (ptr.get("start_index", "?"),
                             ptr.get("end_index", "?"),
                             ptr.get("start_date") or "",
                             chunk.get("gist") or "")))
        # Newest/highest-priority first into the budget,
        # rendered in record order.
        kept, used = [], len(header)
        for pri, ord_, line in sorted(
                lines, key=lambda t: (-t[0], -t[1])):
            if kept and used + len(line) + 1 > max_chars:
                continue
            kept.append((ord_, line))
            used += len(line) + 1
        if not kept:
            return ""
        kept.sort()
        return "\n".join([header] + [line for _o, line in kept])
    except Exception:
        return ""


def decide_thread_context(text, chat_log_path=None,
                          max_chars=900):
    """Compact thread context for the decide brain: only on
    a referential follow-up or correction (the turns whose
    meaning lives in the thread — "do that again", "change
    that to blue", "the other one"), the last few exact
    turns plus the record's decisions/corrections/open
    loops, capped short for the small decide brain.
    Ordinary turns get "" — the decide prompt is unchanged
    for them. Never raises."""
    try:
        if not chat_log_path or not is_referential_followup(text):
            return ""
        turns = load_turns(chat_log_path)
        current = (text or "").strip()
        if turns and current and \
                turns[-1].get("speaker") != "helper" and \
                (turns[-1].get("text") or "").strip() == current:
            turns = turns[:-1]
        lines = ["Thread context (what this turn points back "
                 "to — decide from this, not from a guess):"]
        for turn in turns[-4:]:
            who = "owner" if turn.get("speaker") == "owner" \
                else turn.get("speaker") or "helper"
            lines.append("- %s: %s" % (
                who, " ".join(
                    (turn.get("text") or "").split())[:200]))
        record = update_thread_record(chat_log_path, turns=turns)
        block = thread_record_block(record, max_chars=500)
        if block:
            lines.append(block)
        out = "\n".join(lines)
        return out[:max_chars] if len(lines) > 1 else ""
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# Stale-reply bleed guard (V40.38)
# GPU V40.37: thread24.plant_choice repeated the previous
# turn's hinge answer verbatim, and plain8.learn_plant repeated
# the boathouse-door answer — the recent block carries the
# previous reply, and the brain sometimes parrots it instead of
# answering the new message. The door detects a near-identical
# repeat of the previous helper reply to a DIFFERENT new
# message; the brain then re-answers the new message in its own
# words. A legitimate repeat (same question asked again, or an
# explicit "say that again") is never touched, and if the
# re-answer fails or repeats again the original stands — no
# canned reply is ever substituted.
# ---------------------------------------------------------------------------

_REPEAT_ASK_RE = re.compile(
    r"\b(say (that|it) again|repeat (that|it)|again please|"
    r"one more time|what did you (just )?say)\b", re.I)


def _norm_reply(text):
    return " ".join(re.findall(r"[a-z0-9']+",
                                str(text or "").lower()))


def is_stale_reply(current_text, reply, chat_log_path):
    """True when reply near-verbatim repeats the previous
    helper turn while the new message differs from the one
    that reply answered. Never raises."""
    try:
        if not chat_log_path or _REPEAT_ASK_RE.search(
                current_text or ""):
            return False
        norm = _norm_reply(reply)
        if len(norm) < 40:
            return False
        turns = load_turns(chat_log_path)
        current = (current_text or "").strip()
        if turns and current and \
                turns[-1].get("speaker") != "helper" and \
                (turns[-1].get("text") or "").strip() == current:
            turns = turns[:-1]
        prev_helper = None
        prev_user = None
        for turn in reversed(turns):
            if prev_helper is None and \
                    turn.get("speaker") == "helper":
                prev_helper = turn.get("text") or ""
                continue
            if prev_helper is not None and \
                    turn.get("speaker") != "helper":
                prev_user = turn.get("text") or ""
                break
        if not prev_helper:
            return False
        if prev_user is not None and \
                _norm_reply(prev_user) == _norm_reply(current):
            return False
        prev_norm = _norm_reply(prev_helper)
        if not prev_norm:
            return False
        ratio = difflib.SequenceMatcher(
            None, norm, prev_norm).ratio()
        return ratio >= 0.92
    except Exception:
        return False


def stale_reply_regenerate(current_text, reply, chat_log_path,
                           generate_fn):
    """(text, fired): one brain re-answer of the NEW message
    when the reply is a stale repeat; original otherwise."""
    try:
        if not is_stale_reply(current_text, reply,
                              chat_log_path):
            return reply, False
        # V40.45: the re-answer carries the recent turns —
        # a follow-up ("what was the second one?") cannot
        # be answered from the new message alone.
        _recent = ""
        try:
            _turns = load_turns(chat_log_path)
            _cur = (current_text or "").strip()
            if _turns and _cur and \
                    (_turns[-1].get("text") or "").strip() == _cur:
                _turns = _turns[:-1]
            _lines = []
            for _t in _turns[-8:]:
                _who = ("owner" if _t.get("speaker") == "owner"
                        else _t.get("speaker") or "helper")
                _lines.append("- %s: %s" % (
                    _who, " ".join(
                        (_t.get("text") or "").split())[:300]))
            if _lines:
                _recent = ("Recent conversation:\n"
                           + "\n".join(_lines) + "\n\n")
        except Exception:
            _recent = ""
        prompt = (
            "You are Wren. %sYour person just said: %s\n\n"
            "Your draft reply repeated your previous answer "
            "word for word instead of answering this new "
            "message. Answer the new message itself, in your "
            "own words, from what you know of the "
            "conversation. Do not repeat your previous reply."
            % (_recent, (current_text or "").strip()))
        try:
            out = generate_fn(prompt)
        except Exception:
            return reply, False
        chunk = ""
        if isinstance(out, dict) and out.get("ok"):
            chunk = (out.get("text") or "").strip()
        elif isinstance(out, str):
            chunk = out.strip()
        if chunk and _norm_reply(chunk) != _norm_reply(reply):
            return chunk, True
        return reply, False
    except Exception:
        return reply, False


# ---------------------------------------------------------------------------
# Ordinal choice + corrected-value resolution (V40.44, GPU V40.42)
# thread24/14.second_one: "what about the second one?" after
# topic switches answered an OLDER pair (lanterns teal/amber)
# or derailed to a filler question. The door now resolves the
# ordinal against the MOST RECENT choice pair in the log and
# hands the brain that pair only. hard8.correction_supersedes:
# a corrected label (KESTREL-99, not KESTREL-41) was not
# answered with the new value; the door finds the correction
# turn matching the question topic and states new-over-old.
# Door finds it; brain explains in its own words.
# ---------------------------------------------------------------------------

_ORDINAL_RE = re.compile(
    r"\b(first|second|third|fourth) one\b", re.I)
_CHOICE_PAIR_RE = re.compile(
    r"([A-Za-z][A-Za-z'-]{1,30}) first\b[^.?!]*?"
    r"\b([A-Za-z][A-Za-z'-]{1,30}) second\b", re.I)
_CORRECTED_RE = re.compile(
    r"\b(?:is|it'?s|now is)\s+([A-Za-z0-9][A-Za-z0-9'-]{1,40})"
    r"\s+now\b[^.?!]*?\bnot\s+([A-Za-z0-9][A-Za-z0-9'-]{1,40})",
    re.I)
_CORRECTED_RE2 = re.compile(
    r"\b([A-Za-z][A-Za-z'-]{1,30}) is the one\b[^.?!]*?"
    r"\bnot\s+([A-Za-z][A-Za-z'-]{1,30})\b", re.I)


def resolve_ordinal_choice(text, turns):
    """(block, chosen_word) for 'what about the second one?'
    resolved to the most recent first/second choice pair in
    the log, or ("", None). Older pairs are excluded so they
    cannot win. Never raises."""
    try:
        m = _ORDINAL_RE.search(text or "")
        if not m or not turns:
            return "", None
        ordinal = m.group(1).lower()
        current = (text or "").strip()
        best = None
        for i, turn in enumerate(turns):
            t = turn.get("text") or ""
            if t.strip() == current:
                continue
            pm = _CHOICE_PAIR_RE.search(t)
            if pm:
                best = (i, turn, pm.group(1), pm.group(2))
        if best is None:
            return "", None
        _i, turn, first, second = best
        chosen = {"first": first, "second": second}.get(ordinal)
        if not chosen:
            return "", None
        # A later correction naming the pair is part of the
        # resolution (the pick may have flipped to second).
        corr = ""
        for turn2 in turns[_i + 1:]:
            t2 = turn2.get("text") or ""
            if first.lower() in t2.lower() and \
                    second.lower() in t2.lower() and \
                    _CORRECTION_RE.search(t2):
                corr = t2.strip()[:300]
        block = (
            "Resolved from our conversation (door-checked): "
            "the most recent choice pair mentioned was "
            "\"%s first, %s second\" — from this turn: \"%s\". "
            "The owner now asks about the %s one, which is "
            "%s. Answer about %s (and the thing that pair was "
            "for) in your own words. Do not answer about any "
            "older choice pair or any filler topic in between."
            % (first, second, (turn.get("text") or "").strip()[:300],
               ordinal, chosen, chosen))
        if corr:
            block += (" A later correction also stands: \"%s\" "
                      "— the corrected pick is what stands."
                      % corr)
        return block, chosen
    except Exception:
        return "", None


def find_correction(text, turns):
    """(new_value, old_value, correction_turn) for the latest
    correction in the log sharing topic words with the
    question, or (None, None, None). Never raises."""
    try:
        if not turns:
            return None, None, None
        qwords = content_words(text)
        current = (text or "").strip()
        best = None
        for turn in turns:
            t = turn.get("text") or ""
            if t.strip() == current:
                continue
            m = _CORRECTED_RE.search(t) or _CORRECTED_RE2.search(t)
            if not m:
                continue
            shared = qwords & content_words(t)
            # Topic words only: the values themselves and
            # correction scaffolding do not count. V40.45
            # (GPU V40.44): ONE generic shared word ("note"
            # in "note inside my sealed envelope") matched
            # the paint-tin correction, so its new value
            # leaked into unrelated answers as the sealed
            # note / a bare appendage. A correction only
            # stands for its own topic: two shared topic
            # words, or one long distinctive one that is
            # not generic scaffolding.
            shared -= {m.group(1).lower(), m.group(2).lower(),
                       "correction", "remember", "label",
                       "note", "thing", "things", "stuff",
                       "project", "current", "now", "new",
                       "old", "one", "way", "home"}
            distinctive = {w for w in shared if len(w) >= 7}
            if len(shared) >= 2 or distinctive or not qwords:
                best = (m.group(1), m.group(2), t.strip()[:300])
        return best if best else (None, None, None)
    except Exception:
        return None, None, None


def correction_block(text, chat_log_path):
    """Prompt block stating a corrected value stands, or ""."""
    try:
        if not chat_log_path:
            return ""
        turns = load_turns(chat_log_path)
        new, old, corr = find_correction(text, turns)
        if not new:
            return ""
        return ("Corrected fact (door-checked from our "
                "conversation): \"%s\" The value that stands "
                "now is %s — %s is superseded. Answer with %s "
                "only; do not repeat %s as current and do not "
                "invent a story about it changing."
                % (corr, new, old, new, old))
    except Exception:
        return ""


def reply_misses_correction(text, reply, chat_log_path):
    """True when a correction matching the question exists
    and the reply omits the new value or presents the old
    one. Never raises."""
    try:
        if not chat_log_path:
            return False
        turns = load_turns(chat_log_path)
        new, old, _c = find_correction(text, turns)
        if not new:
            return False
        low = (reply or "").lower()
        if new.lower() not in low:
            return True
        # Old value present without negation = presented as
        # current.
        if old and old.lower() in low and not re.search(
                r"\b(not|no longer|was|used to be|changed from)\b"
                r"[^.]{0,40}" + re.escape(old.lower()), low):
            return True
        return False
    except Exception:
        return False


def reply_misses_ordinal(text, reply, chat_log_path):
    """V40.51 (GPU V40.50 thread24): ordinal follow-up
    answered with an OLDER pair's value (amber for copper)
    despite the resolved block. True when the resolved
    chosen word is absent from the reply. Never raises."""
    try:
        if not chat_log_path:
            return False
        _block, chosen = resolve_ordinal_choice(
            text, load_turns(chat_log_path))
        if not chosen:
            return False
        return chosen.lower() not in (reply or "").lower()
    except Exception:
        return False


def ordinal_block(text, chat_log_path):
    """The resolved ordinal block alone, or "". Never raises."""
    try:
        if not chat_log_path:
            return ""
        block, _chosen = resolve_ordinal_choice(
            text, load_turns(chat_log_path))
        return block or ""
    except Exception:
        return ""


_BARE_APOLOGY_RE = re.compile(
    r"^\s*(i apologize|i'?m sorry|sorry)"
    r"(\s+for\s+[^.?!\u2014-]{0,40})?[.!]?\s*$",
    re.I)


def is_bare_apology(reply):
    """A reply that is only an apology, answering nothing
    (GPU V40.50 recall: 'I apologize for the oversight.').
    Never raises."""
    try:
        return bool(_BARE_APOLOGY_RE.match(reply or ""))
    except Exception:
        return False
