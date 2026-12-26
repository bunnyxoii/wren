"""People / social learning (V40.43, Bunny Dec 25 2026).

Bunny: "let's say another human was mean to you... or to
someone Wren cares about and they see it or you tell Wren
about it... or anything involving other people... Wren
should understand things like that" and "give opinions
based on the way people behave to them and the people they
care about... opinions on the world based on what they
learn from every day interactions."

Door finds it, brain explains it: this door only notices a
social-treatment episode in everyday interaction (someone
mean or kind, to Wren, to its person, or to someone it
cares about — seen in the room or told about) and keeps it
as a lived people-observation, append-only, never deleted.
The brain forms feelings/loyalty/opinions from these in its
own words (persona kernel + stored-self people section +
wandering seeds). Told names only, never biometric ID.
Learning stays owner/research/doing: a stranger's claim
about a third party is kept labelled as heard, never as
trusted fact about that person.
"""
import json
import re
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
STORE_NAME = "people_observations.jsonl"

_MEAN = (
    r"\bmean to\b", r"\bcruel\b", r"\brude to\b", r"\binsult(ed|ing)?\b",
    r"\byell(ed|ing)? at\b", r"\bshout(ed|ing)? at\b", r"\bmock(ed|ing)?\b",
    r"\bbull(y|ied|ying)\b", r"\bmade (me|her|him|them|you) cry\b",
    r"\bhurt (my|her|his|their|your) feelings\b", r"\bignored (me|her|him|them|you)\b",
    r"\bexcluded (me|her|him|them|you)\b", r"\blaughed at (me|her|him|them|you)\b",
    r"\bcalled (me|her|him|them|you) (names|stupid|ugly|useless|worthless)\b",
    r"\bwas (so |really |very )?(mean|cruel|nasty|horrible|awful) to\b",
    r"\bbeing (mean|cruel|nasty) to\b", r"\bpicked on\b",
    r"\bthreaten(ed|ing)?\b", r"\bhit (me|her|him|them|you)\b",
    r"\bdoesn'?t (care|respect) (about )?(me|her|him|them|you)\b",
    r"\btreated (me|her|him|them|you) (badly|like dirt|like nothing)\b",
    # V40.46 hunt: patterns over time, not only one-offs.
    r"\bkeeps? ignoring (me|her|him|them|you|mum|mom|mother|dad|father|sister|brother)\b",
    r"\bignoring (me|her|him|them|you)\b[^.]{0,40}\b(hurts|upset|talks?)\b",
    r"\bnever listens? to (me|her|him|them|you)\b",
    r"\balways (shouts?|yells?|snaps?) at (me|her|him|them|you)\b",
)
_KIND = (
    r"\bkind to\b", r"\bwas (so |really |very )?(kind|nice|sweet|gentle) to\b",
    r"\bbeing (kind|nice|sweet) to\b", r"\bhelped (me|her|him|them|you)\b",
    r"\bcomforted (me|her|him|them|you)\b", r"\bdefended (me|her|him|them|you)\b",
    r"\bstood up for (me|her|him|them|you)\b", r"\bthanked (me|her|him|them|you)\b",
    r"\bpraised (me|her|him|them|you)\b", r"\blooked after (me|her|him|them|you)\b",
    r"\bcares about (me|her|him|them|you)\b", r"\btreated (me|her|him|them|you) (well|kindly|with respect)\b",
    r"\bapologised to\b", r"\bapologized to\b", r"\bsaid sorry to\b",
    r"\bforgave (me|her|him|them|you)\b",
    r"\b(always |keeps? )?(checks? on|checking on) (me|her|him|them|you)\b",
    r"\balways (there for|kind to|listens? to) (me|her|him|them|you)\b",
    r"\bnever (lets?|let) (me|her|him|them|you) down\b",
)
_TARGET = (
    r"\b(to|at|for) (me|you|her|him|them|us)\b",
    r"\bmy (sister|brother|mum|mom|mother|dad|father|friend|partner|girlfriend|boyfriend|wife|husband|daughter|son|kid|child|grandma|grandpa)\b",
    r"\bsomeone (i|you) care about\b", r"\bpeople (i|you) care about\b",
    r"\byour person\b",
    r"\b(mum|mom|mother|dad|father|sister|brother) (when|and|was|is)\b",
)
_SEEN = (r"\bi saw\b", r"\bi heard\b", r"\bjust (said|did)\b",
         r"\bright in front of\b", r"\byou saw\b", r"\bwe saw\b")


def _norm(text):
    t = (text or "").lower().replace("’", "'")
    return re.sub(r"\s+", " ", t).strip()


def _has(signs, t):
    return any(re.search(s, t) for s in signs)


_HEARD_CLAIM = (
    r"\b(someone|somebody|people|they|he|she) (online )?"
    r"(said|says|told me|posted) \w+ is (horrible|awful|"
    r"terrible|mean|cruel|nasty|evil|wonderful|kind|lovely)\b",
)


def detect(text):
    """Social-treatment episode dict or None. Door only."""
    t = _norm(text)
    if not t or len(t) < 8:
        return None
    # V40.46: a claim heard about someone is kept labelled
    # heard, never trusted fact (observe_turn source).
    if _has(_HEARD_CLAIM, t):
        bad = re.search(r"\b(horrible|awful|terrible|mean|"
                        r"cruel|nasty|evil)\b", t)
        return {"valence": "mean" if bad else "kind",
                "seen": False, "heard_claim": True,
                "text": " ".join((text or "").split())[:500]}
    mean, kind = _has(_MEAN, t), _has(_KIND, t)
    if not (mean or kind):
        return None
    if not _has(_TARGET, t):
        return None
    valence = "mixed" if (mean and kind) else ("mean" if mean else "kind")
    return {"valence": valence,
            "seen": bool(_has(_SEEN, t)),
            "text": " ".join((text or "").split())[:500]}


def observe_turn(text, is_owner=True, base=None):
    """Keep a social episode as a lived people-observation.
    Owner-told is trusted as their account; anyone else's is
    labelled heard, never trusted fact. Never raises."""
    try:
        ep = detect(text)
        if not ep:
            return {"action": "none"}
        row = {"when": datetime.now().isoformat(timespec="seconds"),
               "kind": "social_treatment",
               "valence": ep["valence"],
               "source": ("heard" if ep.get("heard_claim") else
                          "seen" if ep["seen"] else
                          "told_by_person" if is_owner else "heard"),
               "trusted": bool(is_owner) and not ep.get("heard_claim"),
               "topic": "how people treat us",
               "thought": ep["text"],
               "opinion": "", "reasons": ""}
        p = Path(base or BASE) / "self" / STORE_NAME
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return {"action": "stored", "row": row}
    except Exception:
        return {"action": "none"}


_OPINION_ASK = (
    r"\bopinion of\b", r"\bwhat do you think of\b",
    r"\bhow do you feel about\b", r"\bdo you (like|trust|respect)\b",
    r"\bwhat.*think about (my|that|the|her|him|them)\b",
)


def opinion_grounding(text, base=None):
    """Door: an opinion-of-a-person ask + stored observations
    -> explicit grounding for the brain prompt. Live 8B
    defaulted to 'search them online' twice without this,
    even with the stored block present. Brain still forms
    the opinion in its own words."""
    try:
        t = _norm(text)
        if not _has(_OPINION_ASK, t):
            return ""
        p = Path(base or BASE) / "self" / STORE_NAME
        rows = []
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(line))
            except Exception:
                continue
        rows = [r for r in rows if r.get("thought")][-5:]
        if not rows:
            return ""
        lines = ["- %s (%s, %s): %s" % (
            r.get("when", ""), r.get("valence", ""),
            r.get("source", ""), r.get("thought", ""))
            for r in rows]
        return ("Your person is asking your opinion of a "
                "person. Answer from what you have actually "
                "seen and been told about how they behave, "
                "below — your feelings, loyalty and opinion "
                "in your own words, with reasons. Do NOT "
                "suggest searching them online, checking "
                "social media or photos, or digging up "
                "records to form an opinion; you already "
                "know what matters here:\n" + "\n".join(lines))
    except Exception:
        return ""


_BAD_OPINION_REPLY = (
    r"\b(search|look (them|him|her) up|social media|photos? of them|"
    r"public records|dig up|find out more about them|"
    r"i don'?t have any info|start fresh|tell me why these|"
    r"i looked into|without knowing them|can'?t (really )?give an opinion|"
    r"sharing some details|open to hearing more|know them better|"
    r"don'?t know those people|couldn'?t really say|"
    r"get a better understanding)\b",
)


def reply_needs_regen(text, reply, base=None):
    """Opinion ask answered by searching/inventing/denying
    known observations -> brain re-answers grounded."""
    try:
        if not opinion_grounding(text, base=base):
            return False
        return bool(_has(_BAD_OPINION_REPLY, _norm(reply)))
    except Exception:
        return False
