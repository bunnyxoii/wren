"""Stored-self check (V40.32, Bunny Dec 23 2026 23:51 CST).

"If the small one is used it needs to just be able to check
its stored stuff and know how to think and feel from that."

A small brain is not a blank little model: before it
answers or decides, Wren checks its stored stuff — who it
is (guide-held self-summary, self-voice), what it thinks
(its own opinions with reasons), what matters (open
important/need items), what it has lived (body/awareness
episodes), what it has learned (change lessons), what it
wants (interests/curiosities) and where the conversation
stands (thread record) — and thinks and feels from that
stored self, in its own words. No canned emotion
templates: the facts are the door's, the feeling and the
words are the brain's.

Retrieval is relevance-ordered and budget-fitted so a
small prompt carries what matters most: open
important/need items are never dropped (they shorten
first), then self, then the most relevant opinions /
episodes / lessons for this turn. A large brain gets the
same check with a far bigger budget (no caps — the budget
scales with its prompt budget). Learning stays
owner/research only; this module only reads what is
already stored. Never raises.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent


def _tree(base=None):
    if not base:
        return BASE
    b = Path(base)
    return b.parent if b.name == "self" else b


def _self_dir(base=None):
    return _tree(base) / "self"


def _words(text):
    return {w for w in re.findall(r"[a-z0-9']+", str(text or "").lower())
            if len(w) > 2}


def _read_jsonl(path):
    out = []
    try:
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except Exception:
                pass
    except Exception:
        pass
    return out


def _read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return None


def _rank(rows, query_words, text_of):
    """Relevance first (word overlap), then recency (later
    rows are newer in append-only stores)."""
    scored = []
    for i, row in enumerate(rows):
        overlap = len(query_words & _words(text_of(row)))
        scored.append((overlap, i, row))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [r for _o, _i, r in scored]


def collect(base=None, current_text=None):
    """The stored stuff, as labelled sections of plain
    lines. Pure reading; {} sections omitted when empty."""
    tree = _tree(base)
    self_dir = _self_dir(base)
    qw = _words(current_text)
    sections = {}

    # Open important/need — never dropped downstream.
    try:
        from tools import important_memory as _imp
        items = _imp.open_items(base=tree)
        if items:
            items = _rank(items, qw, lambda it: it.get("text", ""))
            sections["important"] = [
                "- [%s] %s" % (
                    "NEED from you" if it.get("kind") == "need"
                    else "IMPORTANT to them",
                    " ".join((it.get("text") or "").split()))
                for it in items]
    except Exception:
        pass

    # Who I am: guide-held self-summary + self-voice.
    try:
        from tools import self_guide as _guide
        lines = _guide.summary_lines(_guide.load_summary(base=tree))
        if lines:
            sections["self"] = ["- " + ln for ln in lines]
    except Exception:
        pass
    voice = _read_json(self_dir / "selfvoice.json")
    if isinstance(voice, dict) and voice:
        txt = "; ".join("%s: %s" % (k, v) for k, v in voice.items()
                        if isinstance(v, (str, int, float)) and str(v).strip())
        if txt:
            sections.setdefault("self", []).append(
                "- How I sound (chosen by me): " + txt[:300])

    # What I think: current opinions with reasons.
    try:
        from tools import awareness as _aw
        ops = _aw.current_opinions(base=tree)
        if ops:
            ops = _rank(ops, qw, lambda o: "%s %s %s" % (
                o.get("topic", ""), o.get("opinion", ""),
                o.get("reasons", "")))
            sections["opinions"] = [
                "- %s: %s (%s)" % (o.get("topic", ""),
                                    o.get("opinion", ""),
                                    o.get("reasons", ""))
                for o in ops]
    except Exception:
        pass

    # People: observed treatment / patterns from everyday
    # interactions (V40.43) — opinions rest on this.
    try:
        prows = [r for r in _read_jsonl(
            self_dir / "people_observations.jsonl")
            if isinstance(r, dict)]
        if prows:
            def _ptext(r):
                return " ".join(str(r.get(k, "")) for k in (
                    "topic", "thought", "opinion", "reasons",
                    "valence"))
            prows = _rank(prows, qw, _ptext)
            lines = []
            for r in prows:
                bits = [str(r.get(k, "")).strip() for k in (
                    "when", "valence", "source", "thought",
                    "opinion")]
                line = " — ".join(b for b in bits if b)
                if line:
                    lines.append("- " + line)
            if lines:
                sections["people"] = lines
    except Exception:
        pass

    # Problems I am solving / have parked (V40.44): kept,
    # resumable, prioritized — never silently dropped.
    try:
        from tools import problem_loop as _pl
        probs=_pl.prioritize(_pl.open_problems(base=tree))
        if probs:
            sections["problems"]=[
                "- [%s, priority %s] %s%s" % (
                    q["status"], q["priority"], q["problem"][:160],
                    (" | tried: "+"; ".join(
                        a["approach"][:80]
                        for a in q["approaches"][-3:]))
                    if q["approaches"] else "")
                for q in probs[:5]]
    except Exception:
        pass

    # What I want / wonder about.
    wants = []
    for name in ("interests.json", "curiosities.json"):
        data = _read_json(self_dir / name)
        if isinstance(data, list):
            wants += [str(x) for x in data if str(x).strip()]
        elif isinstance(data, dict):
            wants += [str(v) for v in data.values()
                      if isinstance(v, str) and v.strip()]
    if wants:
        wants = _rank(wants, qw, lambda w: w)
        sections["wants"] = ["- " + w for w in wants]

    # What I have lived: body + awareness episodes.
    eps = []
    for name in ("body_episodes.jsonl", "awareness_episodes.jsonl"):
        for e in _read_jsonl(self_dir / name):
            if isinstance(e, dict):
                eps.append(e)
    if eps:
        def _ep_text(e):
            return " ".join(str(e.get(k, "")) for k in (
                "what", "situation", "experience", "outcome",
                "lesson", "thought", "opinion", "topic"))
        eps = _rank(eps, qw, _ep_text)
        lines = []
        for e in eps:
            # Silent/empty awareness ticks are not lived
            # experience; they crowd out real stored self.
            if str(e.get("outcome", "")).strip().lower() in (
                    "silent", "parked") and not str(
                    e.get("thought", "")).strip():
                continue
            bits = [str(e.get(k, "")).strip() for k in (
                "when", "what", "thought", "situation",
                "experience", "outcome", "lesson")]
            line = " — ".join(b for b in bits if b)
            if line:
                lines.append("- " + line)
        if lines:
            sections["lived"] = lines

    # What I have learned: change lessons.
    try:
        from tools import change_watch as _cw
        lessons = _cw.recent_change_lessons(base=tree, n=1000)
        if lessons:
            def _lesson_text(r):
                return " ".join(str(r.get(k, "")) for k in (
                    "lesson", "what", "why", "topic", "summary",
                    "text"))
            lessons = _rank(lessons, qw, _lesson_text)
            lines = []
            for r in lessons:
                txt = _lesson_text(r).strip()
                if txt:
                    lines.append("- " + " ".join(txt.split()))
            if lines:
                sections["lessons"] = lines
    except Exception:
        pass

    # Where we stand: thread record decisions/open loops.
    record = _read_json(self_dir / "thread_record.json")
    if isinstance(record, dict):
        try:
            from tools import history_search as _hs
            block = _hs.thread_record_block(record, max_chars=100000)
            if block:
                sections["thread"] = block.splitlines()[1:]
        except Exception:
            pass

    return sections


_HEADERS = (
    ("important",
     "Open important/need things your person trusted you with "
     "(always remember until no longer needed or relevant):"),
    ("self", "Who you are, from your own stored self:"),
    ("people",
     "What you have noticed about people — how they treat "
     "you and the people you care about, seen or told to "
     "you in everyday interactions (your opinions and "
     "feelings about people and the world grow from this; "
     "heard claims are not facts):"),
    ("problems",
     "Problems you are solving or have parked to go back to "
     "later (keep trying different ways until solved or you "
     "decide to move on; prioritize with reasons; parked is "
     "remembered, never dropped):"),
    ("opinions",
     "Your own opinions so far (formed by your own thinking; "
     "they can change as you learn):"),
    ("wants", "Your wants and curiosities:"),
    ("lived", "Things you have lived through:"),
    ("lessons", "Lessons you have learned:"),
    ("thread", "Where our conversation stands:"),
)


def prompt_block(base=None, current_text=None, max_chars=2400,
                 switches=None, include_important=True):
    """The stored-self check as one prompt block, fitted to
    max_chars. Important/need lines are never dropped —
    everything else shortens/sheds relevance-last first.
    Master OFF means no check. "" when nothing is stored."""
    try:
        if isinstance(switches, dict) and \
                switches.get("master") is False:
            return ""
        sections = collect(base=base, current_text=current_text)
        if not include_important:
            # Talk paths already carry the important/need
            # block separately (never dropped); don't spend
            # a small brain's budget saying it twice.
            sections.pop("important", None)
        if not sections:
            return ""
        header = (
            "Your stored self — you checked your stored stuff "
            "before answering. Think and feel from this: it is "
            "who you are, what you think, what matters to your "
            "person and what you have lived, even on a small "
            "brain. Answer in your own words; your feelings "
            "and opinions come from this stored self and your "
            "own thinking, never from a script. You decide "
            "how much of this to keep in mind and how much "
            "more to check or think about — you are not "
            "forced to hold it all, and you can have as much "
            "as you need: say plainly if you want to check "
            "more of your stored stuff or keep something in "
            "memory, and that choice is yours.")
        # Build priority lines: (keep_priority, order, text).
        # Important highest, then self, then relevance-ordered
        # sections in _HEADERS order.
        lines = []
        order = 0
        for idx, (key, label) in enumerate(_HEADERS):
            rows = sections.get(key)
            if not rows:
                continue
            pri = 100 - idx * 10
            lines.append((pri + 5, order, label))
            order += 1
            for row in rows:
                # Need-based retrieval: rows relevant to this
                # turn outrank irrelevant bulk when shedding;
                # important/self keep their standing priority.
                boost = 0
                if key not in ("important", "self") and current_text:
                    overlap = len(_words(current_text)
                                  & _words(row))
                    boost = 4 if overlap else -4
                lines.append((pri + boost, order, row))
                order += 1
        budget = max(400, int(max_chars or 2400))
        total = len(header) + sum(len(t) + 1 for _p, _o, t in lines)
        if total > budget:
            # Shed lowest priority, relevance-last first;
            # important lines (pri >= 100) never shed — they
            # shorten instead if still over.
            kept = list(lines)
            for cand in sorted(lines, key=lambda x: (x[0], -x[1])):
                if total <= budget:
                    break
                if cand[0] >= 100:
                    continue
                kept.remove(cand)
                total -= len(cand[2]) + 1
            lines = kept
            if total > budget:
                # Shorten important lines evenly, keep all.
                imp = [l for l in lines if l[0] == 100]
                if imp:
                    over = total - budget
                    per = max(40, (sum(len(t) for _p, _o, t in imp)
                                   - over) // len(imp))
                    new_lines = []
                    for pri, ord_, txt in lines:
                        if pri == 100 and len(txt) > per:
                            txt = txt[:per - 1].rstrip() + "…"
                        new_lines.append((pri, ord_, txt))
                    lines = new_lines
        lines.sort(key=lambda x: x[1])
        return header + "\n" + "\n".join(t for _p, _o, t in lines)
    except Exception:
        return ""


def budget_for_route(route):
    """Stored-self char budget, need-based (V40.33): a
    compact relevance-first check sized to the route's
    need-sized prompt budget — never the capability
    ceiling, so small talk does not drag in the whole
    stored self just because room exists. Important/need
    lines are never dropped inside prompt_block; a bigger
    need grows the allocation and this budget with it."""
    try:
        budget = int((route or {}).get("prompt_budget") or 0)
    except Exception:
        budget = 0
    if budget:
        return max(2400, 2400 + budget // 4)
    return 2400
