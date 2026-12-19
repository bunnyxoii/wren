"""Change watch — noticing unexpected change mid-job and adapting
instead of carrying an old plan (Bunny: better noticing unexpected
change mid-job and adapting, including body control).

Door finds it, brain explains it — for everything:
- This module is the DOOR. It only detects and describes change
  signals in plain facts: the goal changed or is already met, a
  tool result says the world is not what the plan assumed, the
  environment moved, a body sensor/link changed, a switch flipped,
  or a person interrupted with something new.
- The BRAIN decides what the change means — continue, replan, ask,
  or stop — in its own words (``reassess``). No canned replies:
  the announcement carries the brain's own WHY when it gives one.
- Stop-think-decide: a material change PAUSES the job before the
  next step runs. The old plan never just carries on past a
  noticed change.
- A small safety floor the brain cannot talk past: a person saying
  stop, a latched e-stop, a dead body link, a needed switch turned
  OFF (OFF means cannot use), or a human no longer present for body
  learning. Those pause/stop whatever the brain says. The brain
  still explains; it does not override.
- Never on its own: money, buy, send, post, share, upload, log in,
  delete, or editing Wren's own code. A replan naming one of those
  becomes an ask, never a step that runs.
- Conversation wins: a person interrupting mid-job is never
  "continued past" — it asks/yields.

Stdlib only. Nothing here raises; a broken signal source reads as
no signal, and a missing/unparseable brain answer pauses and asks
rather than carrying a stale plan (low-severity trivia excepted).
"""

import hashlib
import re
import time

KINDS = ("goal", "tool_result", "environment", "body_sensor",
         "body_link", "person", "switch", "mistake", "unknown")
SEVERITIES = ("low", "material", "hard")
DECISIONS = ("continue", "replan", "ask", "stop")

# A replan may never name these as steps Wren runs on its own.
_FORBIDDEN_STEP_WORDS = (
    "buy ", "pay ", "send ", "post ", "share ", "upload",
    "log in", "login", "delete ", "transfer", "money",
    "password", "edit your own code", "edit my own code",
    "change your own code", "change my own code",
    "rewrite yourself", "override the e-stop",
    "disable the e-stop", "bypass the guard",
)
_BODY_STEP_WORDS = ("move the body", "move my arm", "move the arm",
                    "grip ", "body command", "joint ")

_PERSON_STOP_RE = re.compile(
    r"\b(stop|halt|freeze|wait,? stop|don't move|do not move|"
    r"cancel (that|it|the job)|abort)\b", re.I)
_PERSON_CHANGE_RE = re.compile(
    r"\b(actually|instead|changed my mind|change of plan|"
    r"never mind|forget that|new plan|do this instead|"
    r"wait)\b", re.I)

# Strong markers in a tool result's own note that the world is not
# what the plan assumed. Deliberately narrow — ordinary success
# notes ("done", "wrote the file") never trigger a reassessment.
_NOTE_MARKERS = (
    ("goal_met", ("already done", "already complete",
                  "goal already met", "nothing left to do")),
    ("goal", ("goal changed", "no longer needed",
              "no longer wanted", "cancelled", "canceled")),
    ("environment", ("moved to", "has moved", "changed since",
                     "different from before", "no longer there",
                     "no longer exists", "already exists with "
                     "different", "someone else changed")),
    ("person", ("person said", "owner said", "bunny said",
                "she said to stop", "asked to stop")),
    ("mistake", ("my mistake", "i wrote the wrong",
                 "i put the wrong", "wrong file", "wrong value",
                 "i made an error", "that was my error")),
    ("unknown", ("i do not know", "i don't know", "unknown whether",
                 "cannot tell whether", "no way to tell")),
)

# Snapshot keys whose bad value is a hard pause, whatever the brain
# says. (key fragment, bad values)
_HARD_SNAPSHOT = (
    ("estop_latched", (True,)),
    ("estop_clear", (False,)),
    ("heartbeat_alive", (False,)),
    ("link_dead", (True,)),
    ("human_present", (False,)),
    ("body_control", (False,)),
)


def _clean(text, limit=300):
    return " ".join(str(text or "").split())[:limit]


def signal(kind, what, detail="", severity="material", source=""):
    """One change signal, plain facts only. Never raises."""
    kind = kind if kind in KINDS else "environment"
    severity = severity if severity in SEVERITIES else "material"
    return {"kind": kind, "what": _clean(what) or "something changed",
            "detail": _clean(detail), "severity": severity,
            "source": _clean(source, 80), "at": time.time()}


def fingerprint(sig, context=""):
    """Stable id for dedupe: the same change noticed twice is one
    reassessment, not a loop. Context (step/phase) is part of it,
    so the same words on a later step still count as new."""
    raw = "|".join([str(context or ""), str(sig.get("kind") or ""),
                    _clean(sig.get("what")).lower(),
                    _clean(sig.get("detail")).lower()])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def normalize_signals(raw):
    """Whatever a change source returned -> a list of signals.
    Accepts None, one signal dict, a list, {"signals": [...]}, or
    a plain string (an environment change in words). Never raises."""
    out = []
    try:
        if raw is None:
            return out
        if isinstance(raw, str):
            if raw.strip():
                out.append(signal("environment", raw))
            return out
        if isinstance(raw, dict) and "signals" in raw:
            raw = raw.get("signals") or []
        if isinstance(raw, dict):
            raw = [raw]
        for item in raw or []:
            if isinstance(item, str):
                if item.strip():
                    out.append(signal("environment", item))
            elif isinstance(item, dict) and (item.get("what")
                                             or item.get("detail")):
                out.append(signal(item.get("kind") or "environment",
                                  item.get("what") or "something changed",
                                  item.get("detail") or "",
                                  item.get("severity") or "material",
                                  item.get("source") or ""))
    except Exception:
        return out
    return out


def _hard_snapshot_value(key, value):
    low = str(key).lower()
    for fragment, bad in _HARD_SNAPSHOT:
        if fragment in low and value in bad:
            return True
    return False


def diff_snapshots(before, after, kind="environment", thresholds=None):
    """Signals for what changed between two flat snapshots (goal /
    environment / body sensors / link / switches). Numeric wobble
    under its threshold is trivia, not a change worth pausing for:
    ``thresholds`` maps key -> smallest delta that counts (default:
    any change counts for non-numeric, 0 for numeric). A hard key
    going bad (e-stop latched, heartbeat dead, human gone, body
    control off) is a hard signal. Never raises."""
    out = []
    try:
        before = before if isinstance(before, dict) else {}
        after = after if isinstance(after, dict) else {}
        thresholds = thresholds or {}
        for key in sorted(set(before) | set(after)):
            if str(key).startswith("_"):
                continue
            old, new = before.get(key), after.get(key)
            if old == new:
                continue
            if isinstance(old, (int, float)) \
                    and isinstance(new, (int, float)) \
                    and not isinstance(old, bool) \
                    and not isinstance(new, bool):
                if abs(new - old) <= float(thresholds.get(key, 0) or 0):
                    continue
            severity = "hard" if _hard_snapshot_value(key, new) \
                else "material"
            k = kind
            if "sensor" in str(key).lower() or "@" in str(key):
                k = "body_sensor"
            elif any(w in str(key).lower() for w in
                     ("heartbeat", "link", "estop", "battery")):
                k = "body_link"
            out.append(signal(
                k, "%s changed" % key,
                "was %r, now %r" % (old, new), severity=severity,
                source="snapshot"))
    except Exception:
        return out
    return out


def switch_signals(before, after, needed=()):
    """A switch flipped mid-job. A needed switch (or Master) going
    OFF is hard — OFF means cannot use, and the job pauses instead
    of running the next step on a stale permission. Other flips are
    material facts for the brain. Never raises."""
    out = []
    try:
        before = before or {}
        after = after or {}
        needed = set(needed or ()) | {"master"}
        for key in sorted(set(before) | set(after)):
            old, new = bool(before.get(key)), bool(after.get(key))
            if old == new:
                continue
            severity = "hard" if (old and not new and key in needed) \
                else "material"
            out.append(signal(
                "switch", "the %s switch turned %s"
                % (key, "ON" if new else "OFF"),
                "it was %s when the job started"
                % ("ON" if old else "OFF"),
                severity=severity, source="switches"))
    except Exception:
        return out
    return out


def person_signal(text):
    """A person interrupting mid-job. Stop words are hard; a change
    of mind is material; any other interruption is still material —
    conversation wins, the job yields instead of talking over."""
    text = _clean(text)
    if not text:
        return None
    if _PERSON_STOP_RE.search(text):
        return signal("person", "a person said stop", text,
                      severity="hard", source="person")
    if _PERSON_CHANGE_RE.search(text):
        return signal("person", "a person changed what they want",
                      text, severity="material", source="person")
    return signal("person", "a person interrupted", text,
                  severity="material", source="person")


def tool_result_signals(step, result):
    """Change a tool result itself reports, even on success — the
    gap this closes: a step can succeed AND reveal the goal moved,
    the file is different, a person said something, the body link
    dropped. Explicit fields first (changed / surprise / goal_met /
    goal_changed / person / environment / body / link), then strong
    markers in the note. Never raises."""
    out = []
    try:
        if not isinstance(result, dict):
            return out
        step_text = _clean((step or {}).get("text"), 120)
        fields = (
            ("goal_met", "goal", "the goal is already met", "hard"),
            ("goal_changed", "goal", "the goal changed", "material"),
            ("person", "person", "a person said something", "material"),
            ("environment", "environment",
             "the environment changed", "material"),
            ("body", "body_sensor", "the body reported a change",
             "material"),
            ("link", "body_link", "the body link changed", "material"),
            ("mistake", "mistake", "I made a mistake", "material"),
            ("my_mistake", "mistake", "I made a mistake", "material"),
            ("unknown", "unknown", "I do not know something I need",
             "material"),
            ("needs_info", "unknown",
             "I do not know something I need", "material"),
            ("changed", "environment", "something changed mid-job",
             "material"),
            ("surprise", "environment", "an unexpected result",
             "material"),
        )
        for field, kind, what, severity in fields:
            value = result.get(field)
            if value in (None, False, "", [], {}):
                continue
            if field == "person" and isinstance(value, str):
                sig = person_signal(value)
                if sig:
                    out.append(sig)
                continue
            detail = value if isinstance(value, str) else repr(value)
            out.append(signal(kind, what, detail, severity=severity,
                              source=step_text or "tool result"))
        note = _clean(result.get("note") or result.get("reason"))
        low = note.lower()
        seen_kinds = {s["kind"] for s in out}
        for kind, markers in _NOTE_MARKERS:
            hit = next((m for m in markers if m in low), None)
            if not hit:
                continue
            real_kind = "goal" if kind == "goal_met" else kind
            if real_kind in seen_kinds:
                continue
            severity = "hard" if kind == "goal_met" else "material"
            what = ("the goal is already met" if kind == "goal_met"
                    else "the result says things changed (%s)" % hit)
            out.append(signal(real_kind, what, note,
                              severity=severity,
                              source=step_text or "tool result"))
            seen_kinds.add(real_kind)
    except Exception:
        return out
    return out


def body_snapshot(link, profile=None, switches=None):
    """A flat snapshot of the body for diffing between movements:
    link status, e-stop, human presence, sensor readings, joint
    positions. body_control OFF means cannot use — the body is not
    read at all, only the switch fact is reported. Never raises,
    never invents a reading."""
    switches = switches or {}
    if not switches.get("body_control", False):
        return {"body_control": False}
    snap = {"body_control": True}
    try:
        from tools import body_safety as _safety
        snap["estop_latched"] = bool(_safety.is_estop_latched())
        snap["human_present"] = bool(_safety.human_present_gate())
    except Exception:
        pass
    try:
        status = link.status() if link is not None else {}
        if isinstance(status, dict):
            for key in ("attached", "heartbeat_alive", "link_dead",
                        "battery_percent", "estop_clear"):
                if status.get(key) is not None:
                    snap[key] = status[key]
    except Exception:
        snap["link_dead"] = True
    try:
        if profile:
            from tools import body_senses as _senses
            readings = _senses.read_sensors(link, profile, switches)
            for key, row in (readings or {}).items():
                if isinstance(row, dict) and row.get("value") is not None:
                    snap["sensor:%s" % key] = row["value"]
    except Exception:
        pass
    try:
        positions = link.positions() if link is not None else None
        if isinstance(positions, dict):
            for key, value in positions.items():
                snap["joint:%s" % key] = value
    except Exception:
        pass
    return snap


def _is_goal_met(sig):
    return sig.get("kind") == "goal" and "already met" in \
        (sig.get("what") or "")


def _is_person_stop(sig):
    return sig.get("kind") == "person" and \
        sig.get("severity") == "hard"


def reassess_prompt(signals, goal="", done=(), remaining=(),
                    next_step=""):
    lines = ["- [%s] %s%s" % (s.get("kind"), s.get("what"),
                               (" — " + s["detail"])
                               if s.get("detail") else "")
             for s in signals]
    return (
        "You are Wren, mid-job. Something changed unexpectedly. "
        "Stop, think, and decide in your own words — do not just "
        "carry the old plan on as if nothing happened.\n"
        "Goal: %s\n"
        "Already done: %s\n"
        "Plan still to do: %s\n"
        "Next step was: %s\n"
        "What changed:\n%s\n\n"
        "Decide ONE: continue (the change does not affect the "
        "plan), replan (the remaining plan is stale — give new "
        "steps for what is still to do), ask (you need Bunny), or "
        "stop (the goal is met, gone, or should not go on). A "
        "person interrupting wins over the job. Look at it from "
        "every angle before deciding: your side, Bunny's side, "
        "any other person here, the body/environment's side, "
        "and future-you living with the result. Ask what you "
        "could be missing and what the opposite explanation "
        "would be. Never plan to "
        "move money, buy, send, post, share, upload, log in, or "
        "delete anything, and never edit your own code; if the "
        "way forward needs that, ask. A switch that is OFF means "
        "you cannot use that thing. If the change is your own "
        "mistake, own it plainly and fix it — never carry on as "
        "if it did not happen, and never blame the world for it. "
        "If you do not know something you need, say plainly that "
        "you do not know it and what would tell you — never "
        "invent it. Never invent facts about the "
        "change beyond what is written above.\n"
        "Reply in exactly these lines:\n"
        "DECISION: continue OR replan OR ask OR stop\n"
        "WHY: <your reasoning, in your own words>\n"
        "QUESTION: <only if ask: the one plain question>\n"
        "STEPS:\n"
        "<only if replan: numbered replacement steps, each "
        "naming its tool>"
        % (goal or "(not stated)",
           "; ".join(done) or "(nothing yet)",
           "; ".join(remaining) or "(nothing left)",
           next_step or "(none)",
           "\n".join(lines) or "- (nothing)"))


def _parse_reply(text):
    out = {"decision": "", "why": "", "question": "", "steps_text": ""}
    try:
        in_steps = False
        step_lines = []
        for line in (text or "").splitlines():
            stripped = line.strip()
            low = stripped.lower()
            if low.startswith("decision:"):
                value = stripped.split(":", 1)[1].strip().lower()
                value = value.strip(" .")
                if value in DECISIONS:
                    out["decision"] = value
                in_steps = False
            elif low.startswith("why:"):
                out["why"] = stripped.split(":", 1)[1].strip()
                in_steps = False
            elif low.startswith("question:"):
                out["question"] = stripped.split(":", 1)[1].strip()
                in_steps = False
            elif low.startswith("steps:"):
                rest = stripped.split(":", 1)[1].strip()
                if rest:
                    step_lines.append(rest)
                in_steps = True
            elif in_steps and stripped:
                step_lines.append(stripped)
        out["steps_text"] = "\n".join(step_lines)
        if not out["why"] and (text or "").strip() \
                and not out["decision"]:
            # Brain ignored the shape: keep its words as the why,
            # but an unshaped reply is not a decision to carry on.
            prose = re.sub(r"<think>.*?</think>", " ", text,
                           flags=re.S | re.I)
            out["why"] = _clean(prose, 400)
    except Exception:
        pass
    return out


def _forbidden_steps(steps_text, switches=None):
    low = " " + (steps_text or "").lower() + " "
    hits = [w.strip() for w in _FORBIDDEN_STEP_WORDS if w in low]
    if not (switches or {}).get("body_control", False):
        hits += [w.strip() for w in _BODY_STEP_WORDS if w in low]
    return hits


def reassess(signals, goal="", done=(), remaining=(), next_step="",
             generate_fn=None, switches=None):
    """Pause and let the brain decide: continue / replan / ask /
    stop. Returns {decision, why, question, steps_text,
    announcement, brain_used, guarded}. The safety floor above can
    override the decision; it never invents the why. Never raises."""
    signals = normalize_signals(signals)
    result = {"decision": "ask", "why": "", "question": "",
              "steps_text": "", "announcement": "",
              "brain_used": False, "guarded": ""}
    if not signals:
        result["decision"] = "continue"
        return result
    parsed = {"decision": "", "why": "", "question": "",
              "steps_text": ""}
    if generate_fn is not None:
        try:
            text = generate_fn(reassess_prompt(
                signals, goal=goal, done=done, remaining=remaining,
                next_step=next_step))
            if isinstance(text, dict):
                text = text.get("text") or ""
            if str(text or "").strip():
                result["brain_used"] = True
                parsed = _parse_reply(str(text))
        except Exception:
            parsed = {"decision": "", "why": "", "question": "",
                      "steps_text": ""}
    decision = parsed["decision"]
    result["why"] = parsed["why"]
    result["question"] = parsed["question"]
    result["steps_text"] = parsed["steps_text"]

    hard = [s for s in signals if s.get("severity") == "hard"]
    material = [s for s in signals
                if s.get("severity") in ("material", "hard")]

    if not decision:
        # No brain, or no usable decision: never carry a stale
        # plan past a material change on a guess.
        if any(_is_goal_met(s) for s in signals):
            decision = "stop"
        elif material:
            decision = "ask"
            result["guarded"] = ("no usable brain decision — "
                                 "pausing to ask instead of "
                                 "carrying the old plan")
        else:
            decision = "continue"
    # Safety floor: hard signals cannot be talked past.
    if hard and decision in ("continue", "replan"):
        if any(_is_person_stop(s) for s in hard):
            decision = "stop"
        elif any(_is_goal_met(s) for s in hard):
            decision = "stop"
        else:
            decision = "ask"
        result["guarded"] = ("a hard change (%s) pauses the job "
                             "whatever the plan said"
                             % "; ".join(s["what"] for s in hard))
    # Conversation wins: never continue past a person.
    if decision == "continue" and any(
            s.get("kind") == "person" for s in material):
        decision = "ask"
        result["guarded"] = ("a person interrupted — the job "
                             "yields instead of carrying on")
    # Own mistake / plain unknown: never just continue past.
    if decision == "continue" and any(
            s.get("kind") == "mistake" for s in material):
        decision = "ask"
        result["guarded"] = ("that was my own mistake — it gets "
                             "fixed or asked about, never carried "
                             "past")
    if decision == "continue" and any(
            s.get("kind") == "unknown" for s in material):
        decision = "ask"
        result["guarded"] = ("I do not know something I need — "
                             "saying so plainly and asking, "
                             "never inventing it")
    # A replan naming forbidden steps becomes an ask.
    if decision == "replan":
        hits = _forbidden_steps(result["steps_text"], switches)
        if hits:
            decision = "ask"
            result["guarded"] = ("the new plan named %s — that "
                                 "needs Bunny's yes first"
                                 % ", ".join(sorted(set(hits))))
            result["question"] = result["question"] or (
                "The way forward from here would need %s. "
                "Do you want me to do that?"
                % ", ".join(sorted(set(hits))))
            result["steps_text"] = ""
        elif not result["steps_text"].strip():
            decision = "ask"
            result["guarded"] = ("replan chosen but no new steps "
                                 "given — asking instead of "
                                 "guessing")
    if decision == "ask" and not result["question"]:
        what = "; ".join(s["what"] for s in signals)
        result["question"] = (
            "Something changed mid-job: %s. Should I carry on "
            "with the plan, change it, or stop?" % what)
    result["decision"] = decision
    what = "; ".join(s["what"] for s in signals)
    why = result["why"]
    _lead = "I noticed a change mid-job"
    if any(s.get("kind") == "mistake" for s in signals):
        _lead = "That was my mistake, and I noticed it"
    elif any(s.get("kind") == "unknown" for s in signals):
        _lead = "I do not know something I need here, plainly"
    result["announcement"] = _clean(
        "%s: %s. %s%s" % (_lead, what, (why + " ") if why else "",
           {"continue": "The plan still fits, so I am carrying on.",
            "replan": "The old remaining plan is stale, so I "
                      "changed it instead of carrying it on.",
            "ask": "I paused the job to ask: %s"
                   % result["question"],
            "stop": "I stopped the job there instead of carrying "
                    "the old plan on."}[decision]), 600)
    return result


def balance_signals(snapshot, profile=None, max_tilt_deg=None):
    """Body balance/position thinking: tilt past the profile's own
    stated limit (never an invented one — no limit in the profile
    and none passed means tilt is reported by diff, not judged
    here), or a fall/tilt alarm the body itself reports. Hard:
    a body losing balance pauses whatever the plan said."""
    out = []
    try:
        snap = snapshot or {}
        limit = max_tilt_deg
        if limit is None:
            limit = ((profile or {}).get("safety") or {}).get(
                "max_tilt_deg")
        for key, value in snap.items():
            low = str(key).lower()
            if any(w in low for w in ("fall", "tilt_alarm",
                                      "balance_alarm")) and value:
                out.append(signal("body_sensor",
                                  "the body reports a balance alarm",
                                  "%s=%r" % (key, value),
                                  severity="hard", source="body"))
            elif any(w in low for w in ("tilt", "roll", "pitch",
                                            "imu", "orientation")) \
                    and isinstance(value, (int, float)) \
                    and isinstance(limit, (int, float)) \
                    and abs(value) > float(limit):
                out.append(signal(
                    "body_sensor", "the body is tilting too far",
                    "%s is %s degrees, profile limit %s"
                    % (key, value, limit), severity="hard",
                    source="body"))
    except Exception:
        return out
    return out


def position_drift_signals(commanded, reported, tolerance_deg=5.0):
    """Where the body was told to be vs where it says it is. Drift
    past tolerance means the plan's picture of the body is stale —
    material, for the brain; a joint that reports nothing when it
    was commanded is an honest unknown, never assumed in place."""
    out = []
    try:
        if not reported:
            # This link reports no positions at all — drift cannot
            # be judged, and pausing every movement for that would
            # make a position-less body unusable. A link that
            # reports some joints but not this one is different:
            # that joint is honestly unknown (below).
            return out
        for joint, target in (commanded or {}).items():
            if not isinstance(target, (int, float)):
                continue
            actual = (reported or {}).get(joint)
            if not isinstance(actual, (int, float)):
                out.append(signal(
                    "unknown",
                    "I do not know where joint %s is" % joint,
                    "commanded %s degrees, body reported nothing"
                    % target, severity="material", source="body"))
            elif abs(actual - target) > float(tolerance_deg):
                out.append(signal(
                    "body_sensor",
                    "joint %s is not where it was told to be"
                    % joint,
                    "commanded %s degrees, reported %s"
                    % (target, actual), severity="material",
                    source="body"))
    except Exception:
        return out
    return out


def record_event(base, signals, decision, context=""):
    """Ledger the noticed change + decision (best effort). The
    caller also persists it on the job/task itself. Never raises."""
    try:
        from tools import action_ledger as _ledger
        what = "; ".join(s.get("what") or "" for s in signals)
        _ledger.record(
            base=base, action="change_noticed",
            canonical="noticed change mid-job: %s" % what,
            did="Noticed %s — decided to %s." % (what, decision),
            for_whom="owner", context=context or "change watch",
            source="own",
            outcome="ok" if decision in ("continue", "replan")
            else "paused")
    except Exception:
        pass
