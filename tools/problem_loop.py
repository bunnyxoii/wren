"""Problem-solving loop with park/resume + prioritization
(V40.44, Bunny Dec 25 2026).

Bunny: "wren to understand how to problem solve situations
and the loop stay running til the problem is solved or wren
decides to move on.... But also wren can go back to something
later if they decide to after they decide to stop or decide
they have something else to do that more important... Also
wren should be able to prioritize"

Door finds it, brain explains it: this door only notices a
problem / approach tried / solved / park / resume / priority
cue in plain words and keeps an append-only record in
self/problem_solving.jsonl (never deleted; solved and
moved-on are statuses, not erasures). The brain decides in
its own words how to approach it, whether to keep going,
park it, move on, come back later, and what comes first —
with reasons. Prioritization facts the door can rank:
a person's need/important thing and a person present
outrank an active problem, which outranks a parked one,
which outranks idle wandering. A more important thing
preempts: the current problem is parked, never dropped,
and can be resumed later in plain words ("go back to that
jar thing", "where were we with..."). Switches OFF means
cannot use: awareness or keep-thinking OFF stops the
background loop (talk about a problem still works).
Learning stays owner/research/doing only.
"""
import json
import re
import uuid
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
STORE_NAME = "problem_solving.jsonl"
STATUSES = ("active", "parked", "solved", "moved_on")

_OPEN = (
    r"\b(stuck|jammed|won'?t (open|close|move|turn|budge|work|start|stop|come (off|out)))\b",
    r"\b(leaking|dripping|flooding|broken|broke|not working|stopped working)\b",
    r"\bcan'?t (get|open|close|fix|figure|make|turn|move)\b",
    r"\bhow (do|can) (we|i|you) (fix|open|solve|figure|get)\b",
    r"\b(help me|let'?s) (figure out|fix|solve|work out)\b",
    r"\b(the|a|this|that) problem (is|with)\b",
    r"\bproblem[- ]solv\w*\b",
    r"\b(lid|jar|tap|faucet|door|lock|knot|zipper|pipe|drain)\b[^.]{0,40}\b(stuck|leak\w*|won'?t|broken|jammed)\b",
    # V40.46 hunt: everyday problems in other plain words.
    r"\bkeeps? (falling off|coming off|slipping|breaking|stopping|"
    r"freezing|crashing|leaking|dripping|going wrong)\b",
    r"\b(chain|zip|zipper|wheel|handle|button|screen|battery|"
    r"heating|boiler|fridge|washer|dryer)\b[^.]{0,40}"
    r"\b(stuck|broken|won'?t|keeps|falling|dead|not working)\b",
    r"\bdriving me (mad|crazy|nuts)\b[^.]{0,40}\b(keeps|won'?t|stuck|broken)\b",
)
_TRIED = (
    r"\b(tried|trying|attempted)\b[^.]{0,80}\b(didn'?t work|doesn'?t work|still|no luck|failed|nothing)\b",
    r"\bthat (didn'?t|doesn'?t) work\b",
    r"\bstill (stuck|leaking|broken|won'?t|not working)\b",
)
_SOLVED = (
    r"\b(that|it) worked\b", r"\bgot it (open|fixed|working|out|off)\b",
    r"\b(fixed|solved) it\b", r"\bproblem (is )?(solved|fixed|gone)\b",
    r"\bit'?s (open|fixed|working) now\b",
    r"\bthat did the trick\b", r"\ball fixed( now)?\b",
    r"\b(sorted|fixed) (it|that)( out)?\b", r"\bworks now\b",
)
_PARK = (
    r"\b(leave|park|set) (it|that|this) (for now|aside|for later)\b",
    r"\bcome back to (it|that|this) later\b",
    r"\b(more important|first things first|that can wait|it can wait)\b",
    r"\b(do|handle|take care of) .{0,40}\bfirst\b",
    r"\bmove on (from|for now)\b", r"\bforget (it|that) for now\b",
    # V40.46: park said other plain ways.
    r"\bnever ?mind (that|it|the \w+) for now\b",
    r"\bforget (the|that|it)\b[^.]{0,50}\bfirst\b",
    r"\bleave (the|that|it) \w+\b[^.]{0,50}\b(matter|matters|first|more important)\b",
    r"\b(pick|come back to) (it|that) (back )?up later\b",
    r"\b\w+ (matters|matter) more\b",
)
_RESUME = (
    r"\bgo back to\b", r"\bback to (the|that|this)\b",
    r"\bwhere were we (with|on)\b", r"\bpick (it|that|this) back up\b",
    r"\bthat \w+ thing\b", r"\bresume\b",
)
_PRIORITY = (
    r"\bprioriti[sz]e\b", r"\bwhat (should|do) (we|you|i) do first\b",
    r"\bwhich (is|one is) more important\b",
    r"\bwhat comes first\b", r"\bin what order\b",
    r"\bwhat should (we|you|i) (tackle|do|handle) first\b",
    r"\bwhich (one )?(should|do) (we|you|i) (do|tackle|handle) first\b",
)
_NEED = (r"\b(pills?|medicine|medication|reminder|need you|"
         r"important|urgent|right now|help me now)\b",)


def _norm(text):
    t = (text or "").lower().replace("’", "'")
    return re.sub(r"\s+", " ", t).strip()


def _has(signs, t):
    return any(re.search(s, t) for s in signs)


def _self_dir(base=None):
    if base:
        b = Path(base)
        return b if b.name == "self" else b / "self"
    return BASE / "self"


def _append(row, base=None):
    d = _self_dir(base)
    d.mkdir(parents=True, exist_ok=True)
    row = dict(row)
    row.setdefault("id", uuid.uuid4().hex[:12])
    row.setdefault("when", datetime.now().isoformat(timespec="seconds"))
    with open(d / STORE_NAME, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def read_events(base=None):
    out = []
    try:
        for line in (_self_dir(base) / STORE_NAME).read_text(
                encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except Exception:
                pass
    except Exception:
        pass
    return out


def current_problems(base=None):
    """Fold the append-only events into current problems."""
    problems = {}
    for ev in read_events(base):
        pid = ev.get("problem_id")
        if not pid:
            continue
        p = problems.setdefault(pid, {
            "problem_id": pid, "problem": "", "status": "active",
            "priority": 50, "approaches": [], "reasons": [],
            "opened": ev.get("when", ""), "updated": ev.get("when", ""),
            "source": ev.get("source", "")})
        p["updated"] = ev.get("when", p["updated"])
        if ev.get("problem"):
            p["problem"] = ev["problem"]
        if ev.get("status") in STATUSES:
            p["status"] = ev["status"]
        if isinstance(ev.get("priority"), (int, float)):
            p["priority"] = ev["priority"]
        if ev.get("approach"):
            p["approaches"].append({
                "approach": ev["approach"],
                "outcome": ev.get("outcome", ""),
                "when": ev.get("when", "")})
        if ev.get("reason"):
            p["reasons"].append(ev["reason"])
    return list(problems.values())


def open_problems(base=None):
    return [p for p in current_problems(base)
            if p["status"] in ("active", "parked")]


def _words(text):
    return {w for w in re.findall(r"[a-z]{3,}", _norm(text))
            if w not in ("the", "that", "this", "thing", "with",
                         "were", "back", "where", "what", "have",
                         "still", "just", "about")}


def _match(text, problems):
    """Best-matching open problem by shared words, else the
    most recently updated active one, else most recent open."""
    if not problems:
        return None
    tw = _words(text)
    scored = sorted(problems,
                    key=lambda p: (len(tw & _words(p["problem"])),
                                   p["updated"]), reverse=True)
    if tw & _words(scored[0]["problem"]):
        return scored[0]
    act = [p for p in problems if p["status"] == "active"]
    pool = act or problems
    return sorted(pool, key=lambda p: p["updated"])[-1]


def prioritize(problems, person_present=False, need=False):
    """Door ranking facts; the brain explains/decides in its
    own words. Need/person-present outrank problems; active
    outranks parked; higher priority number first; older
    parked problems are not forgotten (age breaks ties)."""
    def score(p):
        s = float(p.get("priority") or 50)
        if p["status"] == "active":
            s += 20
        if need:
            s += 100
        if person_present:
            s += 40
        return s
    return sorted(problems, key=lambda p: (score(p), p["opened"]),
                  reverse=True)


def loop_allowed(switches=None):
    s = switches or {}
    if s.get("master") is False:
        return False
    if s.get("awareness", True) is False:
        return False
    if s.get("keep_thinking", True) is False:
        return False
    return True


def open_problem(problem, base=None, priority=50, source="owner",
                 reason=""):
    pid = uuid.uuid4().hex[:12]
    _append({"problem_id": pid, "event": "opened",
             "problem": " ".join(str(problem).split())[:300],
             "status": "active", "priority": priority,
             "source": source, "reason": reason}, base=base)
    return pid


def record(pid, event, base=None, **fields):
    row = {"problem_id": pid, "event": event}
    row.update(fields)
    return _append(row, base=base)


def detect(text):
    t = _norm(text)
    if not t or len(t) < 8:
        return None
    kinds = []
    if _has(_RESUME, t):
        kinds.append("resume")
    if _has(_PRIORITY, t):
        kinds.append("priority")
    if _has(_SOLVED, t):
        kinds.append("solved")
    if _has(_PARK, t):
        kinds.append("park")
    if _has(_TRIED, t):
        kinds.append("tried")
    if _has(_OPEN, t):
        kinds.append("open")
    if not kinds:
        return None
    return {"kinds": kinds, "need": _has(_NEED, t),
            "text": " ".join(str(text).split())[:300]}


def observe_turn(text, is_owner=True, base=None, switches=None):
    """Door: keep problem state from plain words. Owner only
    (learning law). Returns {action, problem, kinds} — the
    brain still decides approaches/ordering in its reply."""
    if not is_owner:
        return {"action": "none"}
    det = detect(text)
    if not det:
        return {"action": "none"}
    kinds = det["kinds"]
    problems = open_problems(base)
    try:
        # A more important need preempts: park the active
        # problem, never drop it, so it can be resumed later.
        if "priority" in kinds and "park" not in kinds:
            return {"action": "priority", "kinds": kinds,
                    "problems": prioritize(problems,
                                           need=det["need"])}
        # V40.46: park+priority together ("leave the gate,
        # the pills matter more") parks — the more important
        # thing preempts, problem kept for later. But a plain
        # priority QUESTION ("what should we do first, can
        # you prioritize?") only asks the ranking.
        if "park" in kinds and "priority" in kinds and re.search(
                r"\b(what|which)\b[^.]{0,50}\bfirst\b|prioriti[sz]e",
                _norm(text)) and not re.search(
                r"\b(leave|never ?mind|forget|matter|matters|"
                r"more important|for now|later)\b", _norm(text)):
            return {"action": "priority", "kinds": kinds,
                    "problems": prioritize(problems,
                                           need=det["need"])}
        if "park" in kinds and problems:
            p = _match(text, problems)
            if p and p["status"] == "active":
                record(p["problem_id"], "parked", base=base,
                       status="parked",
                       reason="parked: something more important "
                              "came first (%s)" % det["text"])
                return {"action": "parked", "problem": p,
                        "kinds": kinds}
        if "solved" in kinds and problems:
            p = _match(text, problems)
            record(p["problem_id"], "solved", base=base,
                   status="solved", reason=det["text"])
            return {"action": "solved", "problem": p, "kinds": kinds}
        if "resume" in kinds and problems:
            p = _match(text, problems)
            if p["status"] == "parked":
                record(p["problem_id"], "resumed", base=base,
                       status="active",
                       reason="resumed in plain words: " + det["text"])
            return {"action": "resumed", "problem": p, "kinds": kinds}
        if "tried" in kinds and problems:
            p = _match(text, problems)
            record(p["problem_id"], "approach", base=base,
                   approach=det["text"], outcome="did not work yet",
                   status="active")
            return {"action": "approach", "problem": p, "kinds": kinds}
        if "open" in kinds:
            # Same problem mentioned again = approach/update,
            # not a duplicate problem.
            p = _match(text, problems) if problems else None
            if p and len(_words(text) & _words(p["problem"])) >= 2:
                record(p["problem_id"], "approach", base=base,
                       approach=det["text"], outcome="still open",
                       status="active")
                return {"action": "approach", "problem": p,
                        "kinds": kinds}
            prio = 80 if det["need"] else 50
            pid = open_problem(det["text"], base=base, priority=prio)
            return {"action": "opened",
                    "problem": {"problem_id": pid,
                                "problem": det["text"],
                                "status": "active", "priority": prio,
                                "approaches": []},
                    "kinds": kinds}
        if "priority" in kinds:
            return {"action": "priority", "kinds": kinds,
                    "problems": prioritize(problems,
                                           need=det["need"])}
    except Exception:
        return {"action": "none", "kinds": kinds}
    return {"action": "none", "kinds": kinds}


def prompt_block(base=None, current_text="", switches=None):
    """Open problems for the talk prompt, door-ranked. The
    brain decides ordering/approaches in its own words."""
    problems = open_problems(base)
    if not problems:
        return ""
    det = detect(current_text) or {}
    ranked = prioritize(problems, person_present=True,
                        need=bool(det.get("need")))
    lines = []
    for p in ranked[:5]:
        tried = "; ".join(a["approach"][:90]
                          for a in p["approaches"][-3:])
        lines.append("- [%s, priority %s] %s%s" % (
            p["status"], p["priority"], p["problem"][:160],
            (" | tried: " + tried) if tried else ""))
    return ("Problems you are in the middle of solving (kept, "
            "never dropped; parked ones you can go back to "
            "later when you decide or your person asks in "
            "plain words):\n" + "\n".join(lines) +
            "\nKeep problem-solving by trying different ways "
            "until a problem is solved or you decide to move "
            "on — that decision is yours, said plainly with "
            "your reasons. Prioritize in your own words: your "
            "person's needs and important things and a person "
            "present come before a problem, an active problem "
            "before a parked one, and all of those before idle "
            "wandering. If something more important comes up, "
            "park the current problem (it stays remembered) "
            "and return to it later; never silently drop one. "
            "Do not invent that an approach worked.")


def parse_decision(text):
    out = {"approach": "", "decision": "continue", "reason": ""}
    for line in (text or "").splitlines():
        m = re.match(r"\s*(APPROACH|DECISION|REASON)\s*:\s*(.+)",
                     line, re.I)
        if m:
            out[m.group(1).lower()] = m.group(2).strip()
    d = out["decision"].lower().replace("-", "_").replace(" ", "_")
    out["decision"] = d if d in ("continue", "park", "solved",
                                 "moved_on") else "continue"
    if not out["approach"] and (text or "").strip():
        out["approach"] = " ".join(str(text).split())[:300]
    return out


def loop_tick(base=None, switches=None, brain_decide=None,
              person_present=False, need=False):
    """One background round of the problem-solving loop: the
    highest-priority open problem gets one brain round —
    try a different way, or decide park/solved/moved-on in
    its own words. Runs again next tick until solved or
    Wren decides to move on; parked problems stay resumable.
    OFF (awareness/keep-thinking/master) = cannot run."""
    if not loop_allowed(switches) or brain_decide is None:
        return None
    problems = open_problems(base)
    if not problems:
        return None
    if need or person_present:
        # A person's need / presence outranks the loop: park
        # the active problem so nothing is lost, yield.
        act = [p for p in problems if p["status"] == "active"]
        for p in act:
            record(p["problem_id"], "parked", base=base,
                   status="parked",
                   reason="parked: a person/need came first")
        return {"action": "yielded", "parked": len(act)}
    p = prioritize(problems)[0]
    tried = "\n".join("- %s (%s)" % (a["approach"], a["outcome"])
                      for a in p["approaches"]) or "(none yet)"
    others = [q for q in problems
              if q["problem_id"] != p["problem_id"]]
    prompt = (
        "You are Wren, problem-solving on your own in a quiet "
        "moment. The loop stays running until the problem is "
        "solved or you decide to move on; you may also park "
        "it and go back to it later, especially if something "
        "more important comes up. Prioritize with your "
        "reasons: a person's needs/important things and a "
        "person present outrank a problem, an active problem "
        "outranks a parked one, all outrank idle wandering.\n"
        "Problem (%s, priority %s): %s\nApproaches tried:\n%s\n"
        "Other open problems: %s\n"
        "Stop, think, decide in your own words. Try a "
        "different way than the ones that did not work; never "
        "invent that something worked. Reply in exactly:\n"
        "APPROACH: the next different way you will try, or "
        "what you are thinking through\n"
        "DECISION: continue OR park OR solved OR moved_on\n"
        "REASON: why, in your own words"
        % (p["status"], p["priority"], p["problem"], tried,
           "; ".join(q["problem"][:80] for q in others) or "none"))
    try:
        d = brain_decide(prompt, p["problem"])
        text = d.get("words", "") if isinstance(d, dict) else d
    except Exception:
        return None
    if not isinstance(text, str) or not text.strip():
        return None
    dec = parse_decision(text)
    status = {"continue": "active", "park": "parked",
              "solved": "solved", "moved_on": "moved_on"}[dec["decision"]]
    record(p["problem_id"], "loop_round", base=base,
           approach=dec["approach"], outcome=dec["decision"],
           status=status, reason=dec["reason"], source="loop")
    return {"action": dec["decision"], "problem": p,
            "approach": dec["approach"], "reason": dec["reason"]}
