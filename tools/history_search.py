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

import json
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
SCAFFOLD = {"did", "does", "talk", "talked", "talking", "about"}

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


def search_turns(turns, query, limit=MAX_TURNS, min_shared=1):
    """The turns sharing the most content words with the query.

    Ranked by shared-word count, then newest first (a newer turn
    about the same thing is usually the one the owner means — and
    a correction is newer than what it corrects). The question
    itself is excluded — its own words are not evidence about
    the past. A turn sharing fewer than `min_shared` content
    words never matches, however many pronouns or scaffolding
    words it shares; one long distinctive word (7+ letters,
    e.g. a code word or an unusual name) counts as strong on
    its own when min_shared is 2. Returns at most `limit`
    turns, each capped at MAX_TURN_CHARS.
    """
    query_words = content_words(query)
    if not query_words:
        return []
    query_text = (query or "").strip()
    scored = []
    for i, turn in enumerate(turns or []):
        text = turn.get("text") or ""
        if text.strip() == query_text:
            continue
        shared = query_words & content_words(text)
        strong = len(shared) >= min_shared or (
            min_shared > 1
            and any(len(w) >= 7 for w in shared))
        if not strong:
            continue
        scored.append((len(shared), i, turn))
    scored.sort(key=lambda s: (s[0], s[1]), reverse=True)
    out = []
    for _shared, _i, turn in scored[:limit]:
        text = (turn.get("text") or "").strip()
        if len(text) > MAX_TURN_CHARS:
            text = text[:MAX_TURN_CHARS].rstrip() + "…"
        out.append({"date": turn.get("date") or "",
                    "time": turn.get("time") or "",
                    "speaker": turn.get("speaker") or "",
                    "text": text})
    return out


def format_history_block(turns):
    """The found turns as a labelled prompt block, or "" when none.

    Labelled as conversation — exact words from the chat log,
    never as memory rows — so the brain (and the owner, if the
    words are ever quoted back) can tell the two sources apart.
    """
    if not turns:
        return ""
    lines = ["From our earlier conversation (exact words, not memories):"]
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
                 "stands.")
    lines.append("If the answer to the owner's message is not in "
                 "these turns, say so plainly instead of guessing.")
    lines.append("These are exact words from earlier — what was said "
                 "then, not a rule you must keep. You may change your "
                 "mind when you have a better reason.")
    return "\n".join(lines)


def history_block_for_turn(text, people_names=None, project_names=None,
                           chat_log_path=None, limit=MAX_TURNS):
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


RECENT_MAX_TURNS = 6
RECENT_MAX_CHARS = 1800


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
        turns = turns[-max_turns:]
        if not turns:
            return ""
        header = ("Recent conversation, oldest first — this "
                  "is the thread you are in the middle of, "
                  "whenever it started. Answer the new message "
                  "in it naturally, from what was actually said "
                  "here; do not repeat these turns back and do "
                  "not fall back to a default answer:")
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
            text = " ".join(
                (turn.get("text") or "").split())
            if len(text) > MAX_TURN_CHARS:
                text = text[:MAX_TURN_CHARS].rstrip() + "…"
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
        return "\n".join([header] + list(reversed(picked)))
    except Exception:
        return ""
