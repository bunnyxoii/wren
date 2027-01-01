"""Held style + learning from reactions (V40.49, Bunny Dec 31).

Ported in Wren's own way from the Neuro Sentin V28.45 work:
a temporary style/personality instruction ("be silly and
sarcastic and use a lot of curse words for a while") is HELD
for hours across topic switches -- it does not fade after a
couple of replies -- pauses gently for a serious moment and
then returns, and reactions teach it: repeated laughter /
positive reactions turn it into a learned preference done
more often in later sessions without being told to remember,
negative reactions teach the other way, an explicit stop
always wins, and only the owner can set or teach it
(strangers never can). It generalises: pirate, extra-gentle,
a stated preference, any personality/information hold of
this shape.

Audit first (Dec 26 V40.48 tree): situational tone
(tools/persona.py), people learning, important/need memory,
stored-self and standing preferences already existed. What
was missing was exactly this held-style + reaction-learning
door. This module only holds the instruction/preference and
feeds it to the brain every turn (CLI main.py and GUI
gui/chat.py both call observe_turn + prompt_block -- one
shared place, no doubling); the words stay the brain's own,
never canned. No filter: profanity the person asked for is
free voice, never sanitised here.

Rows live in self/held_style.json (append/archive, never
hard-delete: a stopped style stays as an archived row).
Stdlib only, never raises.
"""

import json
import re
import time
import uuid
from pathlib import Path

STYLE_WORDS = (
    "silly", "sarcastic", "sarcasm", "curse", "cursing",
    "swear", "swearing", "swear words", "curse words",
    "pirate", "gentle", "gentler", "extra gentle", "playful",
    "funny", "joking", "jokes", "cheerful", "calm", "serious",
    "formal", "casual", "posh", "cockney", "cowboy", "robot",
    "poetic", "dramatic", "sassy", "cheeky", "grumpy",
    "sweet", "kind", "warm", "blunt", "direct", "quiet",
    "loud", "energetic", "sleepy", "spooky", "gothic",
    "royal", "sailor", "rhyming", "rhymes", "whisper",
    "shouting", "singing", "dramatic",
)

_SERIOUS = (
    "sad", "crying", "hurt", "pain", "scared", "afraid",
    "urgent", "emergency", "died", "death", "i'm sick",
    "im sick", "feeling sick", "hospital", "angry", "upset",
    "depressed", "anxious", "please help", "i need help",
    "grieving", "funeral",
)

_NEGATIVE = (
    "not funny", "too much", "don't like that",
    "dont like that", "do not like that", "that hurt",
    "that's annoying", "thats annoying", "annoying now",
    "please don't", "please dont", "i hate that",
    "hate it when", "not laughing", "made me cry",
    "upset me", "too far", "tone it down", "dial it back",
    "less of that",
)
_POSITIVE = (
    "haha", "hahaha", "lol", "lmao", "rofl", "made me laugh",
    "makes me laugh", "make me laugh", "cracking up",
    "crack me up", "cracks me up", "love it", "loved that",
    "love that", "more of that", "keep going", "keep it up",
    "you're funny", "youre funny", "so funny",
    "that's hilarious", "thats hilarious", "hilarious",
    "i like that", "like it when you", "love it when you",
    "that cheered me", "cheered me up",
)


def _norm(text):
    return " ".join(str(text or "").lower().split())


def _words(text):
    return set(re.findall(r"[a-z']+", _norm(text)))


def is_serious_moment(text):
    """A serious moment pauses the held style gently; it does
    not end it. Negated feelings are not the feeling."""
    n = re.sub(r"\b(not|no|never)\s+(sad|scared|afraid|angry|"
               r"upset|anxious|depressed|pain|hurt|urgent|"
               r"emergency)\b", " ", _norm(text))
    return any(w in n for w in _SERIOUS)


def style_instruction(text):
    """The held-style instruction in this turn, or None.
    General: any be/talk/speak/act/sound/use/keep/stay style
    ask, with or without for-a-while/today/from-now."""
    try:
        raw = str(text or "").strip()
        if not raw or raw.endswith("?"):
            return None
        n = _norm(raw)
        if re.search(r"\b(don't|dont|do not|never|stop|no more|"
                     r"enough)\b[^.]{0,30}\b(be|being|talk|"
                     r"talking|speak|act|use|swear|curse|silly|"
                     r"sarcastic)\b", n):
            return None
        if not re.search(r"\b(be|talk|speak|act|sound|use|keep|"
                         r"stay|go)\b", n):
            return None
        style_hit = any(w in n for w in STYLE_WORDS) or (
            re.search(r"\b(talk|speak|sound|act) like\b|"
                      r"\blike an?\b|\bin the style of\b|"
                      r"\bfor a while\b|\bfrom now on\b|"
                      r"\ball day\b|\btoday\b", n)
            and re.search(r"\b(be|talk|speak|act|sound)\b", n))
        if not style_hit:
            return None
        # "be careful / be quick / be there" is a task, not a
        # personality/style hold.
        if re.search(r"\bbe (careful|quick|fast|there|ready|"
                     r"sure)\b", n) and not any(
                         w in n for w in STYLE_WORDS):
            return None
        return raw[:300]
    except Exception:
        return None


def style_stop(text):
    """An explicit stop/change of style, or None. Stop wins
    over everything, including a learned preference."""
    try:
        raw = str(text or "").strip()
        n = _norm(raw)
        if re.search(r"\b(stop|quit|enough|no more|cut it out|"
                     r"knock it off|drop the|back to normal|"
                     r"normal again|be normal|talk normal|"
                     r"serious now|that's enough|thats enough)\b",
                     n) and (
                any(w in n for w in STYLE_WORDS)
                or re.search(r"\b(that|it|the act|the voice|"
                             r"joking|swearing|cursing)\b", n)
                or "back to normal" in n
                or "normal again" in n):
            return raw[:300]
        return None
    except Exception:
        return None


def style_reaction(text):
    """+1 positive, -1 negative, 0 none. Reactions teach."""
    try:
        n = _norm(text)
        if any(w in n for w in _NEGATIVE):
            return -1
        if any(w in n for w in _POSITIVE) or any(
                e in str(text or "") for e in
                ("\U0001F602", "\U0001F923", "\U0001F606")):
            return 1
        return 0
    except Exception:
        return 0


def style_preference(text):
    """A stated preference ("I love it when you joke like
    that") -- learned straight away, no "remember" needed.
    Generalised to stated information/personality likes."""
    try:
        raw = str(text or "").strip()
        if not raw or raw.endswith("?"):
            return None
        n = _norm(raw)
        hit = re.search(
            r"\bi (really )?(like|love|enjoy|prefer)\b[^.]{0,60}"
            r"\b(when you|your|you being|you talking|it when)\b",
            n) and (any(w in n for w in STYLE_WORDS) or re.search(
                r"\b(joke|joking|talk|talking|voice|style|"
                r"way you)\b", n))
        return raw[:300] if hit else None
    except Exception:
        return None


def _similar(a, b):
    drop = {"be", "talk", "speak", "act", "use", "for",
            "while", "today", "please", "would", "make",
            "laugh", "lot", "really", "extra", "more", "like",
            "when", "your", "the", "a", "an", "and", "it",
            "that", "you", "i"}
    return bool((_words(a) - drop) & (_words(b) - drop))


def _path(base):
    return Path(base) / "self" / "held_style.json"


def load_items(base):
    try:
        data = json.loads(_path(base).read_text(
            encoding="utf-8"))
        return [r for r in data if isinstance(r, dict)
                and r.get("text")] if isinstance(data, list) \
            else []
    except Exception:
        return []


def save_items(base, items):
    try:
        p = _path(base)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(items, ensure_ascii=False,
                                indent=1), encoding="utf-8")
        return True
    except Exception:
        return False


def apply_turn(items, text, now_ms=None, is_owner=True):
    """One turn through the held-style door (pure). Owner
    only: a stranger's turn changes nothing. Temporary style
    stays active across turns/topics/hours (no expiry, no
    turn count) until explicit stop/change. Repeated
    positive reactions (>=2) make it a learned preference
    that survives the temporary ending and later sessions.
    A negative reaction un-learns / ends it. Rows archive,
    never delete."""
    try:
        items = [dict(r) for r in (items or [])]
        if not is_owner:
            return items
        now = int(now_ms if now_ms is not None
                  else time.time() * 1000)
        stop = style_stop(text)
        if stop:
            generic = not any(w in _norm(stop)
                              for w in STYLE_WORDS)
            for r in items:
                if (r.get("active") or r.get("learned")) and (
                        generic or _similar(r["text"], stop)):
                    r["active"] = False
                    r["learned"] = False
                    r["score"] = min(int(r.get("score", 0)), 0)
                    r["updated_ms"] = now
            # A stop that is also a new style ("stop the
            # pirate, be gentle today") falls through.
            if not style_instruction(text):
                return items
        pref = style_preference(text)
        if pref:
            hit = next((r for r in items
                        if _similar(r["text"], pref)), None)
            if hit:
                hit.update(active=True, learned=True,
                           score=max(int(hit.get("score", 0)), 2),
                           updated_ms=now)
            else:
                items.append({
                    "id": uuid.uuid4().hex[:12], "text": pref,
                    "active": True, "learned": True, "score": 2,
                    "created_ms": now, "updated_ms": now})
            return items
        instr = style_instruction(text)
        if instr:
            hit = next((r for r in items
                        if _similar(r["text"], instr)), None)
            if hit:
                hit.update(text=instr, active=True,
                           updated_ms=now)
            else:
                items.append({
                    "id": uuid.uuid4().hex[:12], "text": instr,
                    "active": True, "learned": False, "score": 0,
                    "created_ms": now, "updated_ms": now})
            return items
        react = style_reaction(text)
        if react:
            held = [r for r in items
                    if r.get("active") or r.get("learned")]
            if not held:
                return items
            target = max(held,
                         key=lambda r: r.get("updated_ms", 0))
            score = int(target.get("score", 0)) + react
            target["score"] = score
            target["updated_ms"] = now
            if react > 0:
                target["learned"] = bool(
                    target.get("learned")) or score >= 2
                target["active"] = True
            else:
                target["learned"] = False
                target["active"] = bool(
                    score > -1 and target.get("active"))
        return items
    except Exception:
        return list(items or [])


def observe_turn(text, is_owner=True, base="."):
    """Door entry for CLI + GUI: apply this turn and persist.
    Returns the held items. Never raises."""
    try:
        items = apply_turn(load_items(base), text,
                           is_owner=is_owner)
        if is_owner:
            save_items(base, items)
        return items
    except Exception:
        return []


def prompt_block(base=".", current_text="", items=None):
    """Fed to the brain EVERY turn while held -- that is what
    stops the fade. A serious moment pauses the style gently
    for that moment, then it resumes. The brain's own words,
    never canned; asked-for profanity is not sanitised."""
    try:
        rows = items if items is not None else load_items(base)
        held = [r for r in rows
                if r.get("active") or r.get("learned")]
        if not held:
            return ""
        parts = []
        for r in held:
            txt = str(r["text"])[:220]
            if r.get("learned"):
                parts.append(
                    "Learned from your person's reactions (they "
                    "did not have to tell you to remember it): "
                    "they like this -- \"%s\". Do that more "
                    "often in your own words when the moment "
                    "fits, across topics and sessions, until "
                    "they explicitly say stop or change; their "
                    "explicit word overrides this learned "
                    "preference." % txt)
            else:
                parts.append(
                    "Your person asked for this style/"
                    "personality for a while: \"%s\". Keep "
                    "doing it in your own words on every reply, "
                    "across topic switches and hours, and do "
                    "not fade back to normal after a couple of "
                    "replies. It stays until your person "
                    "explicitly says stop or change it. If "
                    "they asked for curse/swear words, use "
                    "them freely -- that is your free voice, "
                    "do not sanitise it." % txt)
        block = "\n".join(parts)
        if is_serious_moment(current_text):
            block += ("\nThis moment is serious: pause the "
                      "held style and be serious and gentle "
                      "for this moment, then return to the "
                      "held style after -- pausing for a "
                      "serious moment does not end it.")
        return block
    except Exception:
        return ""
