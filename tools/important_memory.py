"""Important / need memory (V40.31, Bunny Dec 23 2026;
negated-forget fix V40.34, Dec 24 2026).

Bunny's words: if we tell Wren something is important to us,
or we need something from them, they will always remember it
until it's no longer needed or relevant — in ANY plain words,
not just that exact phrase. And: test that really well and
make sure it happens.

How it works — door finds it, brain explains it:
- The DOOR is a broad plain-words candidate finder (many
  phrasings, typos tolerated, no single exact phrase). It
  only finds candidates; it never decides meaning.
- The BRAIN decides, when a brain judge is available:
  important / need / neither, in its own reading of the
  person's intent. A casual mention the brain calls neither
  is not pinned. With no brain judge (weak machine, no model
  yet) a strong plain-words candidate is pinned and labelled
  door-pinned, so the promise still holds; the brain still
  judges meaning/relevance from the prompt block every turn.
- Only the OWNER's own statements pin. Strangers never pin
  (learning is owner-only).
- Open items ride in EVERY talk prompt (CLI + GUI), compact,
  relevance-ordered, ahead of trimmable context, so they
  survive topic switches, restarts and long gaps and are
  brought up when relevant — never crowded out silently.
- Retirement: any plain way of saying done / never mind /
  not needed anymore. The brain judges done vs unsure;
  unsure means Wren ASKS, never silently drops. Retired
  items are archived with the reason kept, never deleted
  (memories never fade).
- Needs are open loops: tracked until fulfilled or released
  by the person; the prompt block tells Wren to follow
  through or say honestly if it can't yet.

Store: self/important.jsonl, append-only events. Stdlib only.
"""
import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
STORE_NAME = "important.jsonl"

# Broad plain-words candidate signs. Deliberately many, and
# none of them is THE phrase: intent can be said a hundred
# ways, with typos. The brain makes the final call.
_IMPORTANT_SIGNS = (
    r"important", r"importent", r"matters? (a lot |so much )?to me",
    r"this matters", r"big deal", r"means (a lot|so much|everything)",
    r"don'?t forget", r"do not forget", r"never forget",
    r"remember (this|that|it|me)", r"keep (this|that|it) in mind",
    r"keep in mind", r"hold onto (this|that|it)", r"please remember",
    r"make sure you remember", r"promise (me )?(you'?ll|to) remember",
    r"this is (really |very |so )?important", r"serious(ly)? about this",
    r"i'?m serious", r"listen to me", r"hear me on this",
    r"close to my heart", r"dear to me", r"i care (a lot )?about this",
    r"never let (this|that) go", r"always remember",
    # V40.43 hunt: "it matters a lot, please hold onto it",
    # "actually keep the pill reminder", secret/trust asks
    # matched no candidate.
    r"matters (a lot|so much|to me)", r"it matters\b",
    r"keep (the|that|this) .{0,30}(reminder|going)",
    r"keep reminding", r"don'?t tell (anyone|anybody)",
    r"between (you and me|us)", r"my secret is",
    # V40.46 hunt.
    r"don'?t lose track of", r"keep (that|this|it) in the back of your mind",
    r"back of your mind", r"might need .{0,30}again",
    r"may need .{0,30}again", r"need .{0,30}again sometime",
    r"remind me if i forget", r"don'?t let (that|this|it) slip",
)
_NEED_SIGNS = (
    r"i (really |truly |just )?need (you|this|that|it|help)",
    r"i need you to", r"need you to", r"i'?m gonna need",
    r"can you make sure", r"could you make sure",
    r"make sure (you|to|that)", r"please make sure",
    r"i need this (done|fixed|handled|sorted)",
    r"this needs (doing|to be done|to happen)",
    r"i'?m counting on you", r"counting on you",
    r"don'?t let me down", r"i rely on you",
    r"help me (with|remember|make sure)", r"i need help",
    r"will you (please )?(remember|make sure|keep)",
    r"you have to (remember|make sure)", r"gotta remember",
    r"have to remember", r"need(s)? to remember",
    # V40.42 broadened hunt: plain remind/need asks matched
    # no candidate, so strong-sign ask never ran.
    r"remind me (to|about|every|when)", r"i (still )?need (that|this)\b",
)
# Remember-requests (V40.34): "don't let me forget it" is a
# plea TO remember, not retirement -- the "forget it" inside
# it must never be read as "forget it". Checked BEFORE retire
# signs. Any plain words, typos included; brain still decides.
_REMEMBER_REQUEST_SIGNS = (
    r"(don'?t|dont|do not|never) (ever )?(let me|allow me) (ever )?(forget|forgget|forgett)",
    r"(don'?t|dont|do not|never) (ever )?forget",
    r"please (don'?t|dont|do not|never) (let me )?forget",
    r"help me (remember|remmember|remeber|not forget)",
    r"make sure (i|we) (don'?t|dont|do not|never) forget",
    r"remind me so (i|we) (don'?t|dont|do not) forget",
    r"keep me from forgetting",
    r"(don'?t|dont|do not|never) let me lose track",
    r"promise (me )?you'?ll remind me",
    r"(don'?t|dont) let (this|that|it) slip (my mind|away)",
)
_RETIRE_SIGNS = (
    r"never ?mind", r"forget (it|that|about it)", r"not needed",
    r"no longer (needed|necessary|important|relevant)",
    r"don'?t need (it|that|this) anymore", r"not anymore",
    r"that'?s done", r"it'?s done", r"all done", r"done with (that|it)",
    r"sorted (now|out)", r"handled now", r"you can forget",
    r"drop (it|that)", r"let (it|that) go", r"not a big deal anymore",
    r"doesn'?t matter anymore", r"no need (now|anymore)",
    r"we'?re good now", r"that'?s over", r"finished with",
    # V40.40 (local test Dec 24): "the gallery opening is
    # over now, you don't need to hold onto that anymore"
    # matched NO retire sign and "hold onto that" pinned it
    # as a fresh need instead of retiring the old one.
    r"(don'?t|do not|no longer|no) need (to )?(hold onto|keep|remember)",
    r"don'?t need .{0,40}anymore", r"no longer need",
    r"\bis over( now)?\b", r"you can (let (it|that) go|drop (it|that))",
    r"don'?t have to (hold onto|keep|remember)",
    r"\bis (done|finished|over)\b", r"forget about (it|that|holding)",
    r"done (now|with it|with that)",
    r"forget (i|we) said that", r"scratch that",
)
_UNSURE_SIGNS = (
    r"maybe (done|finished|over|not needed)", r"i think (it'?s|that'?s) done",
    r"probably (done|fine|over)", r"might be (done|over)",
    r"not sure (if|whether)", r"dunno if", r"i guess (it'?s|that'?s) done",
)


def _store_path(base=None):
    return Path(base or BASE) / "self" / STORE_NAME


def _now():
    return datetime.now(timezone.utc).isoformat()


def _norm(text):
    t = (text or "").lower()
    t = t.replace("’", "'").replace("‘", "'")
    t = re.sub(r"\s+", " ", t)
    return t.strip()


def _has(signs, text):
    return any(re.search(s, text) for s in signs)


def candidate(text):
    """Door: broad plain-words candidate kind or None.
    Returns 'important', 'need', 'retire', 'unsure_retire'."""
    t = _norm(text)
    if not t:
        return None
    # V40.42: never pin a password/secret value, and a
    # plain "that's not important" is not an important ask.
    if re.search(r"\b(password|passcode|pin code|secret key)\b", t):
        return None
    if re.search(r"\b(not|isn'?t|is not|no) (really |very )?important\b", t) \
            and not _has(_REMEMBER_REQUEST_SIGNS, t):
        return None
    if _has(_REMEMBER_REQUEST_SIGNS, t):
        # A plea to remember beats any retire-looking words
        # inside it ("don't let me forget it"). Need-flavoured
        # asks (help me / make sure / remind me) are needs.
        if _has(_NEED_SIGNS, t) and not _has(_IMPORTANT_SIGNS, t):
            return "need"
        return "important"
    if _has(_UNSURE_SIGNS, t) and _has(_RETIRE_SIGNS + _IMPORTANT_SIGNS, t):
        return "unsure_retire"
    if _has(_RETIRE_SIGNS, t):
        return "retire"
    need = _has(_NEED_SIGNS, t)
    imp = _has(_IMPORTANT_SIGNS, t)
    if need and imp:
        return "need"
    if need:
        return "need"
    if imp:
        return "important"
    return None


def _append(base, row):
    p = _store_path(base)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def load_items(base=None):
    """Fold the append-only log into items (never deletes)."""
    p = _store_path(base)
    items = {}
    order = []
    try:
        lines = p.read_text(encoding="utf-8").splitlines()
    except Exception:
        return []
    for line in lines:
        try:
            row = json.loads(line)
        except Exception:
            continue
        iid = row.get("id")
        if not iid:
            continue
        if iid not in items:
            items[iid] = row
            order.append(iid)
        else:
            items[iid].update(row)
    return [items[i] for i in order]


def open_items(base=None):
    return [i for i in load_items(base)
            if i.get("status") == "open"]


def pin(text, kind, base=None, pinned_by="door"):
    item = {"id": uuid.uuid4().hex[:12], "kind": kind,
            "text": " ".join((text or "").split())[:500],
            "status": "open", "ts": _now(), "source": "owner",
            "pinned_by": pinned_by}
    _append(base, item)
    return item


def retire(item_id, reason, base=None):
    """Archive, never delete: status + reason kept forever."""
    _append(base, {"id": item_id, "status": "retired",
                   "retired_ts": _now(), "retire_reason": reason})
    return item_id


def _words(text):
    return {w for w in re.findall(r"[a-z0-9']+", _norm(text))
            if len(w) > 3}


# V40.44 (GPU v4042 explicit-release): release scaffolding
# words ("topic switches", "holding onto", "still important")
# appear in unrelated pinned question items and out-scored the
# named topic (gallery opening), so the WRONG item retired.
# Matching uses only the topic segment before the release
# clause, scaffolding words never count, and a tie is
# ambiguity (ask) — never retire a guess.
_MATCH_STOP = {
    "after", "these", "those", "topic", "topics", "switch",
    "switches", "switched", "still", "important", "holding",
    "hold", "onto", "anymore", "over", "done", "finished",
    "need", "needs", "needed", "longer", "forget", "that",
    "this", "what", "when", "where", "which", "there",
    "their", "them", "then", "than", "with", "from", "have",
    "just", "really", "please", "remember", "remind", "thing",
    "things", "stuff", "open", "left", "keep", "keeping",
}
_RELEASE_CLAUSE_RE = re.compile(
    r"\b(is over|is done|is finished|don'?t need|do not need|"
    r"no longer need|you can forget|forget (it|that|about)|"
    r"no longer matters|doesn'?t matter anymore)\b", re.I)


def _match_words(text):
    return {w for w in _words(text) if w not in _MATCH_STOP}


def _topic_segment(text):
    m = _RELEASE_CLAUSE_RE.search(text or "")
    return (text or "")[:m.start()] if m else (text or "")


def _best_match(text, items):
    tw = _match_words(_topic_segment(text))
    if not tw:
        tw = _match_words(text)
    scored = []
    for it in items:
        score = len(tw & _match_words(it.get("text", "")))
        scored.append((score, it))
    if not scored:
        return None, 0
    scored.sort(key=lambda x: -x[0])
    best_score, best = scored[0]
    # Tie at the top with real overlap = ambiguous: report
    # no confident match so callers ask instead of retiring
    # the wrong item.
    if best_score > 0 and len(scored) > 1 and \
            scored[1][0] == best_score:
        return None, best_score
    return (best if best_score > 0 else None), best_score


def brain_judge(text, kind_hint, generate_fn):
    """Brain decides intent. generate_fn(prompt)->text.
    Returns 'important'|'need'|'neither'|'done'|'unsure'|None."""
    if generate_fn is None:
        return None
    if kind_hint in ("retire", "unsure_retire"):
        prompt = (
            "The person said: %r\nAre they clearly saying a "
            "thing they once called important, or a need they "
            "had, is DONE / no longer needed? Example: 'the "
            "gallery opening is over now, you don't need to "
            "hold onto that anymore' is DONE. Answer one word: "
            "DONE if clearly finished or released, UNSURE if "
            "it might still matter, NEITHER if they are not "
            "talking about finishing anything." % text)
        allowed = {"done", "unsure", "neither"}
    else:
        prompt = (
            "The person said: %r\nIn plain intent, are they "
            "telling you something is IMPORTANT to them to "
            "always remember, or that they NEED something "
            "from you (an open loop to follow through on), "
            "or NEITHER (casual mention)? Examples: 'can you "
            "make sure you remind me about my pills' is NEED. "
            "'this matters to me, Sundays stay quiet' is "
            "IMPORTANT. 'please don't let me forget it, it "
            "matters to me' is IMPORTANT (a plea TO remember, "
            "never retirement). 'help me remember this' is "
            "NEED. 'remember this funny meme' is NEITHER. "
            "'that thing with the garden gate, it kind of "
            "matters, keep it in mind somehow for me' is "
            "IMPORTANT (vague words, clear ask to hold it). "
            "A turn can mix casual talk with one important/need "
            "part — judge that part: if ANY part is important "
            "or a need, answer IMPORTANT or NEED, never "
            "NEITHER just because the rest is casual. "
            "Answer one word: IMPORTANT, NEED, or NEITHER."
            % text)
        allowed = {"important", "need", "neither"}
    try:
        out = generate_fn(prompt) or ""
    except Exception:
        return None
    for word in re.findall(r"[a-z]+", out.lower()):
        if word in allowed:
            return word
    return None


# V40.38 local test: "that thing with the garden gate, it
# kind of matters, keep it in mind somehow" was judged
# NEITHER and silently dropped while the reply promised to
# remember it. Explicit hold-it asks are strong signs too:
# judged neither -> ask, never drop, never false-promise.
_STRONG_SIGNS = (
    "remind me", "make sure you remind", "i need that",
    "i need you to", "don't let me forget", "dont let me forget",
    "do not let me forget", "never let me forget",
    "help me remember", "matters a lot to me",
    "really important to me", "very important to me",
    "please don't forget", "please dont forget",
    "keep it in mind", "keep this in mind",
    "keep that in mind", "keep in mind somehow",
    "it matters", "this matters", "kind of matters",
    "matters to me", "hold onto this", "hold onto that",
    "always remember", "important to me",
    "don't forget", "dont forget", "never forget",
)


def _strong_sign(text):
    low = " ".join((text or "").lower().split())
    return any(sign in low for sign in _STRONG_SIGNS)


def observe_turn(text, is_owner=True, base=None, generate_fn=None):
    """One owner turn. Returns a dict describing what
    happened: pinned / retired / ask / none. Strangers
    never pin (owner-only learning)."""
    if not is_owner:
        return {"action": "none", "why": "not owner"}
    kind = candidate(text)
    if kind is None:
        return {"action": "none", "why": "no candidate"}
    items = open_items(base)
    if kind in ("retire", "unsure_retire"):
        if not items:
            return {"action": "none", "why": "nothing open"}
        verdict = brain_judge(text, kind, generate_fn)
        # V40.42 live: explicit release ("is over now, don't
        # need to hold onto that anymore") + a matching open
        # item, but judge said neither and the reply claimed
        # done while the item stayed open — false promise.
        # Explicit release words with a real topic match
        # retire it (archived, never deleted); brain still
        # explains in its own words.
        if kind == "retire" and verdict in ("neither", "unsure", None):
            _m, _score = _best_match(text, items)
            if _m is not None and _score >= 2 and _has(
                    (r"don'?t need .{0,40}anymore", r"no longer need",
                     r"\bis (over|done|finished)\b", r"you can forget",
                     r"forget (it|that|about)"), _norm(text)):
                retire(_m["id"],
                       "person explicitly released it: " +
                       " ".join((text or "").split())[:200], base=base)
                return {"action": "retired", "item": _m}
        if verdict == "neither":
            # V40.40 retest: explicit release words ("don't
            # need to hold onto that anymore", "is over now")
            # judged NEITHER by the 8B (question tail) and
            # silently kept. Ask, never silent-keep.
            if _has((r"don'?t need .{0,40}anymore",
                     r"no longer need", r"\bis over( now)?\b",
                     r"you can forget", r"forget (it|that)"),
                    _norm(text)):
                match, _ = _best_match(text, items)
                return {"action": "ask",
                        "item": match,
                        "why": "explicit release but brain unsure "
                               "— ask, never silent-keep"}
            return {"action": "none", "why": "brain: neither"}
        if kind == "unsure_retire" or verdict == "unsure":
            match, _ = _best_match(text, items)
            return {"action": "ask",
                    "item": match,
                    "why": "unsure whether done — ask, never drop"}
        match, score = _best_match(text, items)
        if match is None or score <= 0:
            # V40.44: never retire an unrelated item on a
            # guess — ask which one is released.
            return {"action": "ask", "item": None,
                    "why": "release named no clear open item "
                           "— ask, never retire the wrong one"}
        target = match
        retire(target["id"],
               "person said done/no longer needed: " +
               " ".join((text or "").split())[:200], base=base)
        return {"action": "retired", "item": target}
    verdict = brain_judge(text, kind, generate_fn)
    if verdict == "neither":
        # Strong explicit signs must never silently drop on a
        # judge "neither" (V40.35 long test: "make sure you
        # remind me about my pills, I need that" judged
        # NEITHER and vanished). Ask the person instead —
        # only they release/confirm, never a silent drop.
        if _strong_sign(text):
            return {"action": "ask_pin", "kind": kind,
                    "text": text,
                    "why": "strong sign but brain unsure — ask, never drop"}
        return {"action": "none", "why": "brain: casual mention"}
    final_kind = verdict if verdict in ("important", "need") else kind
    # Same words already open: don't double-pin.
    for it in items:
        if _norm(it.get("text")) == _norm(text):
            return {"action": "none", "why": "already open",
                    "item": it}
    item = pin(text, final_kind, base=base,
               pinned_by="brain" if verdict else "door")
    return {"action": "pinned", "item": item}


def prompt_block(base=None, current_text=None, max_chars=2400):
    """Open important/need items for EVERY talk prompt.
    Compact, relevance-ordered, never silently dropped:
    items shorten before any item is left out."""
    items = open_items(base)
    if not items:
        return ""
    if current_text:
        tw = _words(current_text)
        items = sorted(
            items,
            key=lambda it: -len(tw & _words(it.get("text", ""))))
    header = (
        "Things your person told you are important to them, "
        "or needs they have from you — ALWAYS remember these "
        "until they are no longer needed or relevant. Bring "
        "one up when it fits what you are doing or deciding "
        "together; follow through on needs, or say honestly "
        "if you can't yet. Never silently drop one: if you "
        "are unsure whether one is done or still matters, "
        "ASK your person. Only they can release one.")
    per = max(80, (max_chars - len(header)) // max(1, len(items)))
    lines = [header]
    for it in items:
        label = ("NEED from you" if it.get("kind") == "need"
                 else "IMPORTANT to them")
        txt = " ".join((it.get("text") or "").split())
        if len(txt) > per:
            txt = txt[:per - 1].rstrip() + "…"
        _fits = ""
        if current_text:
            _shared = {w for w in _words(current_text)
                       & _words(it.get("text", ""))
                       if len(w) >= 4}
            if _shared:
                _fits = ("  <-- this fits what your person "
                         "is talking about right now; bring "
                         "it up in your own words")
        lines.append("- [%s] %s%s" % (label, txt, _fits))
    return "\n".join(lines)
