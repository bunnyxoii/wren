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
- Change-why learning (Bunny, Dec 19): when things change the
  brain thinks through the POSSIBILITIES of why (more than one,
  each with what evidence would tell them apart and how sure it
  is, in words — never invented facts), what actions are
  necessary, and one lesson to hold. That is remembered in
  ``self/change_lessons.json`` (never deleted, Master OFF means
  no store), similar past changes are recalled into the next
  reassessment, and the outcome — including which possibility
  turned out to be the actual why, when that becomes known —
  is recorded back, so the held possibilities get better
  instead of the same guess being made fresh every time.
  Actions/lesson text is held information, never a step: a
  forbidden action named there never becomes something Wren
  runs on its own. How long things took is recorded with the
  lesson/outcome and recalled ("similar took about ..."), so
  slowness is judged against real past durations, not guessed.
  What Bunny and Wren talked about (forever-memory topics that
  match the change/goal) is recalled into the decision. With
  the initiative switch ON the brain may also offer its own
  suggestion, plainly labelled as its own idea; OFF means no
  suggestion, and a suggestion never runs anything — money /
  send / share / log in / delete on its own, never.

Stdlib only. Nothing here raises; a broken signal source reads as
no signal, and a missing/unparseable brain answer pauses and asks
rather than carrying a stale plan (low-severity trivia excepted).
"""

import copy
import hashlib
import json
import re
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
LESSONS_STORE_NAME = "change_lessons.json"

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


def format_duration(seconds):
    """A recorded duration in plain words. Door formatting of a
    measured number only — never an estimate. "" when unknown."""
    try:
        seconds = float(seconds)
    except Exception:
        return ""
    if seconds < 0:
        return ""
    if seconds < 1:
        return "under a second"
    if seconds < 90:
        return "about %d seconds" % round(seconds)
    if seconds < 5400:
        return "about %d minutes" % round(seconds / 60.0)
    if seconds < 172800:
        return "about %.1f hours" % (seconds / 3600.0)
    return "about %.1f days" % (seconds / 86400.0)


def _valid_duration(seconds):
    try:
        value = float(seconds)
    except Exception:
        return None
    return round(value, 3) if value >= 0 else None


def _lesson_durations(lesson):
    out = []
    for value in (lesson or {}).get("durations_s") or []:
        value = _valid_duration(value)
        if value is not None:
            out.append(value)
    for outcome in (lesson or {}).get("outcomes") or []:
        if isinstance(outcome, dict):
            value = _valid_duration(outcome.get("duration_s"))
            if value is not None and value not in out:
                out.append(value)
    return out


def _duration_summary(lesson):
    durations = sorted(_lesson_durations(lesson))
    if not durations:
        return ""
    middle = durations[len(durations) // 2] \
        if len(durations) % 2 else \
        (durations[len(durations) // 2 - 1]
         + durations[len(durations) // 2]) / 2.0
    text = "How long it took before: %s" % format_duration(middle)
    if len(durations) > 1:
        text += (" (median of %d recorded, %s to %s)"
                 % (len(durations), format_duration(durations[0]),
                    format_duration(durations[-1])))
    return text


def _conversation_block(conversation_topics):
    rows = []
    for row in conversation_topics or ():
        if isinstance(row, dict):
            label = row.get("topic") or ""
            text = row.get("text") or ""
            when = row.get("created") or ""
            rows.append("- %s%s%s" % (
                (label + ": ") if label else "", text,
                (" (%s)" % when) if when else ""))
        elif str(row or "").strip():
            rows.append("- %s" % _clean(row, 300))
    if not rows:
        return ""
    return (
        "\nWhat you and the owner talked about that touches this "
        "(from your memory — use it, and do not invent talk "
        "that is not written here):\n" + "\n".join(rows) + "\n")


def _past_lessons_block(past_lessons):
    """Past held change lessons, in plain facts for the brain:
    possibilities held then, actions taken/necessary, and the
    outcome / actual why when known. Door only reports what is
    on file; the brain decides what it means this time."""
    rows = []
    for lesson in past_lessons or ():
        if not isinstance(lesson, dict):
            continue
        sigs = "; ".join(
            "[%s] %s%s" % (s.get("kind"), s.get("what"),
                           (" — " + s["detail"])
                           if s.get("detail") else "")
            for s in lesson.get("signals") or []
            if isinstance(s, dict))
        bits = ["- Past change: %s (goal: %s, seen %d time(s))"
                % (sigs or "(not recorded)",
                   lesson.get("goal") or "(not stated)",
                   int(lesson.get("seen_count") or 1))]
        if lesson.get("possibilities"):
            bits.append("  Possibilities held then: %s"
                        % " | ".join(lesson["possibilities"]))
        if lesson.get("why"):
            bits.append("  Why thought then: %s" % lesson["why"])
        if lesson.get("actions_necessary"):
            bits.append("  Actions thought necessary: %s"
                        % " | ".join(lesson["actions_necessary"]))
        if lesson.get("decision"):
            bits.append("  Decision taken: %s"
                        % lesson["decision"])
        if lesson.get("lesson"):
            bits.append("  Lesson held: %s" % lesson["lesson"])
        _dur = _duration_summary(lesson)
        if _dur:
            bits.append("  " + _dur)
        for outcome in lesson.get("outcomes") or []:
            if not isinstance(outcome, dict):
                continue
            worked = outcome.get("worked")
            bits.append(
                "  Outcome: %s%s%s"
                % (outcome.get("outcome") or "(not stated)",
                   (" (worked)" if worked is True else
                    " (did not work)" if worked is False else ""),
                   (" — actual why: %s" % outcome["actual_why"])
                   if outcome.get("actual_why") else ""))
        if lesson.get("confirmed_possibility"):
            bits.append("  Possibility that turned out right: %s"
                        % lesson["confirmed_possibility"])
        rows.append("\n".join(bits))
    if not rows:
        return ""
    return (
        "\nSimilar changes you have lived through before — use "
        "what you held and learned then, do not repeat what "
        "failed, and check which possibility turned out right "
        "last time. Do not assume this change has the same "
        "cause: weigh the evidence in front of you now.\n"
        + "\n".join(rows) + "\n")


def reassess_prompt(signals, goal="", done=(), remaining=(),
                    next_step="", past_lessons=(),
                    conversation_topics=(), switches=None):
    lines = ["- [%s] %s%s" % (s.get("kind"), s.get("what"),
                               (" — " + s["detail"])
                               if s.get("detail") else "")
             for s in signals]
    _may_suggest = bool((switches or {}).get("initiative")) \
        and not _master_off(switches)
    _suggest_ask = (
        "You may also offer ONE suggestion of your own — "
        "your own idea, not something the owner asked for — if "
        "you genuinely have one; say 'none' if not. A "
        "suggestion is only an idea for the owner to say yes "
        "or no to: it never runs anything, and never "
        "moves money, sends, shares, logs in, or deletes "
        "on its own.\n") if _may_suggest else ""
    _suggest_line = ("SUGGESTION: <your own idea, or 'none'>\n"
                     if _may_suggest else "")
    return (
        "You are Wren, mid-job. Something changed unexpectedly. "
        "Stop, think, and decide in your own words — do not just "
        "carry the old plan on as if nothing happened.\n"
        "Goal: %s\n"
        "Already done: %s\n"
        "Plan still to do: %s\n"
        "Next step was: %s\n"
        "What changed:\n%s\n"
        "%s"
        "%s\n"
        "Think through the possibilities of WHY this changed — "
        "more than one possible why, not just the first one "
        "that comes to mind. For each possibility say what "
        "evidence would tell it apart from the others and how "
        "sure you are, in plain words (likely, possible, "
        "unlikely, or honestly unknown). Possibilities are "
        "things to check, never facts: never invent facts "
        "about the change beyond what is written above, and "
        "mark anything you do not know as unknown. Then say "
        "what actions are necessary because of the change, "
        "and one lesson to hold so next time a change like "
        "this happens you get a better result. If similar "
        "changes before took a known time, weigh that: a "
        "change that is only slowness may just need waiting, "
        "and one far past how long it took before is a real "
        "sign something is different.\n"
        "%s"
        "Decide ONE: continue (the change does not affect the "
        "plan), replan (the remaining plan is stale — give new "
        "steps for what is still to do), ask (you need the owner), or "
        "stop (the goal is met, gone, or should not go on). A "
        "person interrupting wins over the job. Look at it from "
        "every angle before deciding: your side, the owner's side, "
        "any other person here, the body/environment's side, "
        "and future-you living with the result. Ask what you "
        "could be missing and what the opposite explanation "
        "would be. Never plan to "
        "move money, buy, send, post, share, upload, log in, or "
        "delete anything, and never edit your own code; if the "
        "way forward needs that, ask. That goes for the "
        "actions-necessary list too: if one of those is truly "
        "necessary, the necessary action is to ask the owner, "
        "never to do it on your own. A switch that is OFF means "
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
        "POSSIBILITIES:\n"
        "- <one possible why; what evidence would tell; how "
        "sure, in words>\n"
        "- <another possible why; what evidence would tell; "
        "how sure, in words>\n"
        "ACTIONS_NECESSARY:\n"
        "- <one action this change makes necessary>\n"
        "LESSON_TO_HOLD: <one lesson to remember for a change "
        "like this>\n"
        "%s"
        "QUESTION: <only if ask: the one plain question>\n"
        "STEPS:\n"
        "<only if replan: numbered replacement steps, each "
        "naming its tool>"
        % (goal or "(not stated)",
           "; ".join(done) or "(nothing yet)",
           "; ".join(remaining) or "(nothing left)",
           next_step or "(none)",
           "\n".join(lines) or "- (nothing)",
           _conversation_block(conversation_topics),
           _past_lessons_block(past_lessons),
           _suggest_ask, _suggest_line))


_SECTION_HEADERS = (
    ("decision:", "decision"),
    ("possibilities:", "possibilities"),
    ("possible whys:", "possibilities"),
    ("possible why:", "possibilities"),
    ("actions_necessary:", "actions_necessary"),
    ("actions necessary:", "actions_necessary"),
    ("actions:", "actions_necessary"),
    ("lesson_to_hold:", "lesson"),
    ("lesson to hold:", "lesson"),
    ("lesson:", "lesson"),
    ("suggestion:", "suggestion"),
    ("own_suggestion:", "suggestion"),
    ("my_suggestion:", "suggestion"),
    ("question:", "question"),
    ("steps:", "steps"),
    ("why:", "why"),
)
_ITEM_RE = re.compile(r"^(?:[-*•·]|\d+[.)])\s+")


def _add_list_items(out, field, text):
    """One list-section line -> item(s). A header line may carry
    several items split by ' | '; a bulleted/numbered line is one
    item. Items are the brain's words, cleaned, capped."""
    for part in str(text or "").split(" | "):
        item = _ITEM_RE.sub("", part.strip()).strip()
        item = _clean(item, 500)
        if item and item not in out[field] \
                and len(out[field]) < 8:
            out[field].append(item)


def _parse_reply(text):
    """Parse the reassess reply. Multi-line POSSIBILITIES /
    ACTIONS_NECESSARY sections (bulleted, numbered, or plain
    lines, with indented wrap lines folded into the item above)
    and LESSON_TO_HOLD; old replies without them still parse
    exactly as before. Never raises."""
    out = {"decision": "", "why": "", "question": "",
           "steps_text": "", "possibilities": [],
           "actions_necessary": [], "lesson": "",
           "suggestion": ""}
    try:
        section = ""
        step_lines = []
        for raw_line in (text or "").splitlines():
            stripped = raw_line.strip()
            if not stripped:
                continue
            low = stripped.lower()
            header = next(
                ((prefix, field) for prefix, field
                 in _SECTION_HEADERS if low.startswith(prefix)),
                None)
            if header is not None:
                prefix, section = header
                rest = stripped[len(prefix):].strip()
                if section == "decision":
                    value = rest.lower().strip(" .")
                    if value in DECISIONS:
                        out["decision"] = value
                elif section in ("possibilities",
                                 "actions_necessary"):
                    if rest:
                        _add_list_items(out, section, rest)
                elif section == "steps":
                    if rest:
                        step_lines.append(rest)
                elif rest:
                    out[section] = _clean(
                        (out[section] + " " + rest).strip(), 600)
                continue
            if section == "steps":
                step_lines.append(stripped)
            elif section in ("possibilities", "actions_necessary"):
                if _ITEM_RE.match(stripped) \
                        or not out[section] \
                        or not raw_line[:1].isspace():
                    _add_list_items(out, section, stripped)
                else:
                    # Indented wrap of the item above.
                    out[section][-1] = _clean(
                        out[section][-1] + " " + stripped, 500)
            elif section in ("why", "question", "lesson",
                             "suggestion"):
                out[section] = _clean(
                    (out[section] + " " + stripped).strip(), 600)
        out["steps_text"] = "\n".join(step_lines)
        if out["suggestion"].lower().strip(" .") in (
                "none", "no", "nothing", "no suggestion"):
            out["suggestion"] = ""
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


# --- Change-why learning store -------------------------------------
# self/change_lessons.json under the caller's base, never deleted.
# Door work only: fingerprints, token overlap, bookkeeping. The
# possibilities/why/actions/lesson words are the brain's.

_STOP_TOKENS = frozenset(
    "the a an and or of to in on at is was were are be been it "
    "its this that with for from by as not no do does did has "
    "have had will would can could i you we she he they my your "
    "our her his their me him them us what when where which who "
    "how why then than so if but bunny wren wants want".split())


def _tokens(text):
    return {t for t in re.findall(r"[a-z0-9]+",
                                  str(text or "").lower())
            if len(t) > 2 and t not in _STOP_TOKENS}


def lessons_store_path(base=None):
    root = Path(base) if base else BASE
    return root / "self" / LESSONS_STORE_NAME


def _master_off(switches):
    return isinstance(switches, dict) \
        and switches.get("master") is False


def _load_lessons(base=None, for_write=False):
    path = lessons_store_path(base)
    try:
        raw = path.read_text(encoding="utf-8")
    except Exception:
        return {"schema_version": 1, "lessons": []}
    try:
        data = json.loads(raw)
        if isinstance(data, dict) and isinstance(
                data.get("lessons"), list):
            return data
        raise ValueError("not a lessons store")
    except Exception:
        if for_write and raw.strip():
            # Never deleted, never silently overwritten: a
            # corrupt store is quarantined aside first.
            try:
                from tools import safe_io
                safe_io.quarantine_corrupt(path)
            except Exception:
                pass
        return {"schema_version": 1, "lessons": []}


def _save_lessons(base, data):
    try:
        from tools import safe_io
        safe_io.atomic_write_json(lessons_store_path(base), data)
        return True
    except Exception:
        pass
    try:
        path = lessons_store_path(base)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(data, indent=2,
                                  ensure_ascii=False) + "\n",
                       encoding="utf-8")
        tmp.replace(path)
        return True
    except Exception:
        return False


def lesson_fingerprint(signals, goal=""):
    """Stable id for one change in one goal: signal kind/what/
    detail (context-free, so the same change on a later step or
    in a later job is the same lesson) plus the goal."""
    parts = sorted(
        "|".join([str(s.get("kind") or ""),
                  _clean(s.get("what")).lower(),
                  _clean(s.get("detail")).lower()])
        for s in normalize_signals(signals))
    raw = "\n".join(parts + ["goal:" + _clean(goal).lower()])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def remember_change(base, signals, verdict, goal="", context="",
                    switches=None, duration_s=None,
                    conversation_topics=()):
    """Hold one noticed change and the brain's thinking about
    it: possibilities of why, actions necessary, lesson,
    decision. Same fingerprint+goal again bumps seen_count /
    last_seen and refreshes the held thinking instead of
    piling up copies. Master OFF means no store. Returns the
    lesson dict (with ``id``), or None. Never raises, never
    deletes."""
    try:
        if _master_off(switches):
            return None
        signals = normalize_signals(signals)
        if not signals:
            return None
        verdict = verdict if isinstance(verdict, dict) else {}
        fp = lesson_fingerprint(signals, goal)
        data = _load_lessons(base, for_write=True)
        now = time.time()
        row = next((r for r in data["lessons"]
                    if isinstance(r, dict)
                    and r.get("fingerprint") == fp), None)
        held = {
            "suggestion": _clean(verdict.get("suggestion"), 500),
            "why": _clean(verdict.get("why"), 600),
            "possibilities": [_clean(p, 500) for p in
                              verdict.get("possibilities") or []
                              if _clean(p, 500)][:8],
            "actions_necessary": [
                _clean(a, 500) for a in
                verdict.get("actions_necessary") or []
                if _clean(a, 500)][:8],
            "lesson": _clean(verdict.get("lesson"), 600),
            "decision": verdict.get("decision")
            if verdict.get("decision") in DECISIONS else "",
            "question": _clean(verdict.get("question"), 400),
            "guarded": _clean(verdict.get("guarded"), 400),
        }
        if row is None:
            row = {"id": fp, "fingerprint": fp,
                   "goal": _clean(goal, 300),
                   "context": _clean(context, 200),
                   "signals": [{k: s.get(k) for k in
                                ("kind", "what", "detail",
                                 "severity")}
                               for s in signals],
                   "kinds": sorted({s.get("kind")
                                    for s in signals}),
                   "seen_count": 0, "first_seen": now,
                   "outcomes": [], "confirmed_possibility": "",
                   "durations_s": [], "conversation_topics": []}
            data["lessons"].append(row)
        row["seen_count"] = int(row.get("seen_count") or 0) + 1
        row["last_seen"] = now
        if context:
            row["context"] = _clean(context, 200)
        for key, value in held.items():
            if value:
                row[key] = value
            elif key not in row:
                row[key] = value
        _dur = _valid_duration(duration_s)
        if _dur is not None:
            row.setdefault("durations_s", []).append(_dur)
            row["last_duration_s"] = _dur
        # Topic labels only — conversation text itself stays in
        # forever memory, never copied into this store.
        _topics = list(row.get("conversation_topics") or [])
        for _row in conversation_topics or ():
            _label = _clean(_row.get("topic"), 120) \
                if isinstance(_row, dict) else _clean(_row, 120)
            if _label and _label not in _topics:
                _topics.append(_label)
        row["conversation_topics"] = _topics[-12:]
        if not _save_lessons(base, data):
            return None
        return copy.deepcopy(row)
    except Exception:
        return None


def record_outcome(base, lesson_id, outcome, worked=None,
                   actual_why="", switches=None, duration_s=None):
    """Record how a held change turned out, so which
    possibility was right is learned: the outcome in plain
    words, whether it worked (True/False, or None when honestly
    unknown — an ask/stop is not a failure), and the actual why
    when it becomes known. The possibility the actual why
    matches is marked confirmed. Master OFF means no store.
    Returns the lesson dict, or None. Never raises."""
    try:
        if _master_off(switches) or not lesson_id:
            return None
        data = _load_lessons(base, for_write=True)
        row = next((r for r in data["lessons"]
                    if isinstance(r, dict)
                    and lesson_id in (r.get("id"),
                                      r.get("fingerprint"))), None)
        if row is None:
            return None
        entry = {"at": time.time(),
                 "outcome": _clean(outcome, 500),
                 "worked": worked if isinstance(worked, bool)
                 else None,
                 "actual_why": _clean(actual_why, 500),
                 "duration_s": _valid_duration(duration_s)}
        row.setdefault("outcomes", []).append(entry)
        if entry["duration_s"] is not None:
            row.setdefault("durations_s", []).append(
                entry["duration_s"])
            row["last_duration_s"] = entry["duration_s"]
        row["last_outcome"] = entry["outcome"]
        if entry["actual_why"]:
            row["actual_why"] = entry["actual_why"]
            actual_tokens = _tokens(entry["actual_why"])
            best, best_overlap = "", 0
            for possibility in row.get("possibilities") or []:
                overlap = len(actual_tokens
                              & _tokens(possibility))
                if overlap > best_overlap:
                    best, best_overlap = possibility, overlap
            if best and best_overlap >= 2:
                row["confirmed_possibility"] = best
        if not _save_lessons(base, data):
            return None
        return copy.deepcopy(row)
    except Exception:
        return None


def recall_similar(base, signals, goal="", n=3, switches=None):
    """Past change lessons like this one, best first: same kind
    counts most, then token overlap between this change/goal
    and the held signals/goal/possibilities/lesson. Master OFF
    recalls nothing. Never raises."""
    try:
        if _master_off(switches):
            return []
        signals = normalize_signals(signals)
        if not signals:
            return []
        kinds = {s.get("kind") for s in signals}
        query = set()
        for s in signals:
            query |= _tokens(s.get("what"))
            query |= _tokens(s.get("detail"))
        query |= _tokens(goal)
        scored = []
        for row in _load_lessons(base)["lessons"]:
            if not isinstance(row, dict):
                continue
            score = 0
            row_kinds = set(row.get("kinds") or [])
            score += 10 * len(kinds & row_kinds)
            held_text = [row.get("goal") or "",
                         row.get("why") or "",
                         row.get("lesson") or ""]
            for s in row.get("signals") or []:
                if isinstance(s, dict):
                    held_text.append(s.get("what") or "")
                    held_text.append(s.get("detail") or "")
            held_text += list(row.get("possibilities") or [])
            held_text += list(row.get("actions_necessary") or [])
            overlap = query & _tokens(" ".join(held_text))
            score += 2 * len(overlap)
            if score <= 0:
                continue
            item = copy.deepcopy(row)
            item["recall_score"] = score
            scored.append((score, float(row.get("last_seen")
                                        or 0), item))
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return [item for _score, _seen, item
                in scored[:max(0, int(n or 0))]]
    except Exception:
        return []


def recent_change_lessons(base=None, n=5, switches=None):
    """Most recently held change lessons (for Wren's own
    thinking/suggestions). Master OFF recalls nothing."""
    try:
        if _master_off(switches):
            return []
        rows = [copy.deepcopy(r) for r in
                _load_lessons(base)["lessons"]
                if isinstance(r, dict)]
        rows.sort(key=lambda r: float(r.get("last_seen") or 0),
                  reverse=True)
        return rows[:max(0, int(n or 0))]
    except Exception:
        return []


def recall_conversation_topics(base=None, signals=(), goal="",
                               n=3, switches=None, query=""):
    """What Bunny and Wren talked about that touches this
    change/goal, from forever memory (live rows only; hidden
    and superseded never enter). Token overlap ranking; with
    no query words, the most recent topics (for Wren's own
    thinking). Master OFF recalls nothing. Returns
    [{topic, text, created}] — door retrieval only, the brain
    decides what it means. Never raises."""
    try:
        if _master_off(switches):
            return []
        root = Path(base) if base else BASE
        rows = []
        try:
            from tools import forever_memory as _fm
            if base is None:
                store = _fm.load_memories()
            elif (root / "self" / "memories.db").exists():
                store = _fm.load_memories(
                    root / "self" / "memories.db")
            elif (root / "self" / "memories.json").exists():
                store = _fm.load_memories(
                    root / "self" / "memories.json")
            else:
                return []
            rows = store.get("rows") or []
        except Exception:
            try:
                data = json.loads(
                    (root / "self" / "memories.json").read_text(
                        encoding="utf-8"))
                rows = data.get("rows") or []
            except Exception:
                return []
        words = _tokens(query) | _tokens(goal)
        for sig in normalize_signals(signals):
            words |= _tokens(sig.get("what"))
            words |= _tokens(sig.get("detail"))
        scored = []
        seen = set()
        for row in rows:
            if not isinstance(row, dict):
                continue
            if row.get("status") not in (None, "live"):
                continue
            text = _clean(row.get("text"), 300)
            topic = _clean(row.get("topic"), 120)
            if not text and not topic:
                continue
            key = (topic.lower(), text.lower())
            if key in seen:
                continue
            seen.add(key)
            overlap = len(words & _tokens(topic + " " + text))
            if words and not overlap:
                continue
            try:
                importance = float(row.get("importance") or 0)
            except Exception:
                importance = 0
            scored.append((overlap, importance,
                           str(row.get("created") or ""),
                           {"topic": topic, "text": text,
                            "created": str(
                                row.get("created") or "")[:10]}))
        scored.sort(key=lambda x: (x[0], x[1], x[2]),
                    reverse=True)
        return [item for _o, _i, _c, item
                in scored[:max(0, int(n or 0))]]
    except Exception:
        return []


def make_own_suggestion(base, suggestion, why="", switches=None,
                        context=""):
    """File ONE of Wren's own suggestions, plainly labelled.
    Initiative switch is the gate (Master OFF too): OFF means
    no suggestion is made. A suggestion only ever lands on the
    review list as a SUGGEST note for Bunny's yes/no — it
    never runs anything, and money/send/share/log in/delete
    are never done on Wren's own; those need her yes first,
    said plainly. Returns {suggestion, announcement,
    needs_yes, entry_id} or None. Never raises."""
    try:
        suggestion = _clean(suggestion, 500)
        if not suggestion or _master_off(switches) \
                or not (switches or {}).get("initiative"):
            return None
        needs_yes = bool(_forbidden_steps(suggestion, switches))
        entry_id = None
        try:
            from tools import permissions as _perms
            entry = _perms.note_suggestion(
                "My own idea: %s" % suggestion,
                "I have not done this — it is only my "
                "suggestion%s."
                % ((" (%s)" % _clean(why, 300)) if why else ""),
                "Your yes or no — nothing happens unless "
                "you say yes.",
                action={"tool": "suggestion",
                        "text": suggestion,
                        "context": _clean(context, 120)},
                base=base)
            entry_id = (entry or {}).get("id")
        except Exception:
            entry_id = None
        announcement = (
            "My own idea — not something you asked for: %s. "
            "I have not done it; it is on your review list "
            "for your yes or no.%s"
            % (suggestion,
               " It would need your yes first, because it "
               "touches money/sending/sharing/logging in/"
               "deleting, which I never do on my own."
               if needs_yes else ""))
        return {"suggestion": suggestion, "why": _clean(why, 300),
                "announcement": announcement,
                "needs_yes": needs_yes, "entry_id": entry_id}
    except Exception:
        return None


def _forbidden_steps(steps_text, switches=None):
    low = " " + (steps_text or "").lower() + " "
    hits = [w.strip() for w in _FORBIDDEN_STEP_WORDS if w in low]
    if not (switches or {}).get("body_control", False):
        hits += [w.strip() for w in _BODY_STEP_WORDS if w in low]
    return hits


def reassess(signals, goal="", done=(), remaining=(), next_step="",
             generate_fn=None, switches=None, past_lessons=(),
             conversation_topics=()):
    """Pause and let the brain decide: continue / replan / ask /
    stop. Returns {decision, why, possibilities,
    actions_necessary, lesson, question, steps_text,
    announcement, brain_used, guarded}. ``past_lessons`` (from
    recall_similar) ride into the prompt so held possibilities
    and their outcomes are used, not relearned from scratch.
    The safety floor above can override the decision; it never
    invents the why. Possibilities/actions/lesson are held
    information only — they never become steps here, and a
    forbidden action named in them is never run. Never raises."""
    signals = normalize_signals(signals)
    result = {"decision": "ask", "why": "", "question": "",
              "steps_text": "", "announcement": "",
              "brain_used": False, "guarded": "",
              "possibilities": [], "actions_necessary": [],
              "lesson": "", "suggestion": "",
              "suggestion_needs_yes": False}
    if not signals:
        result["decision"] = "continue"
        return result
    parsed = {"decision": "", "why": "", "question": "",
              "steps_text": "", "possibilities": [],
              "actions_necessary": [], "lesson": "",
              "suggestion": ""}
    if generate_fn is not None:
        try:
            text = generate_fn(reassess_prompt(
                signals, goal=goal, done=done, remaining=remaining,
                next_step=next_step, past_lessons=past_lessons,
                conversation_topics=conversation_topics,
                switches=switches))
            if isinstance(text, dict):
                text = text.get("text") or ""
            if str(text or "").strip():
                result["brain_used"] = True
                parsed = _parse_reply(str(text))
        except Exception:
            parsed = {"decision": "", "why": "", "question": "",
                      "steps_text": "", "possibilities": [],
                      "actions_necessary": [], "lesson": "",
                      "suggestion": ""}
    decision = parsed["decision"]
    result["why"] = parsed["why"]
    result["question"] = parsed["question"]
    result["steps_text"] = parsed["steps_text"]
    result["possibilities"] = list(parsed.get("possibilities")
                                   or [])
    result["actions_necessary"] = list(
        parsed.get("actions_necessary") or [])
    result["lesson"] = parsed.get("lesson") or ""
    # Own suggestion: initiative-gated, plainly labelled, and
    # only ever an idea — it never becomes a step here. A
    # suggestion naming money/send/share/log in/delete needs
    # Bunny's yes first, said plainly in the announcement.
    if (switches or {}).get("initiative") \
            and not _master_off(switches):
        result["suggestion"] = parsed.get("suggestion") or ""
        result["suggestion_needs_yes"] = bool(
            result["suggestion"]
            and _forbidden_steps(result["suggestion"], switches))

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
                                 "needs the owner's yes first"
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
    _held = ("Lesson I am holding: %s " % result["lesson"]
             if result["lesson"] else "")
    if result["suggestion"]:
        _held += ("My own idea — not something you asked "
                  "for: %s. I have not done it%s. "
                  % (result["suggestion"],
                     "; it would need your yes first"
                     if result["suggestion_needs_yes"] else ""))
    result["announcement"] = _clean(
        "%s: %s. %s%s%s" % (_lead, what, (why + " ") if why else "",
           _held,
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


def record_event(base, signals, decision, context="",
                 lesson_id="", verdict=None):
    """Ledger the noticed change + decision (best effort). The
    caller also persists it on the job/task itself. The held
    lesson id and possibilities/actions/lesson ride along when
    given. Never raises."""
    try:
        from tools import action_ledger as _ledger
        what = "; ".join(s.get("what") or "" for s in signals)
        held = ""
        if isinstance(verdict, dict):
            bits = []
            if verdict.get("possibilities"):
                bits.append("possibilities: %s"
                            % " | ".join(verdict["possibilities"]))
            if verdict.get("actions_necessary"):
                bits.append("actions necessary: %s"
                            % " | ".join(
                                verdict["actions_necessary"]))
            if verdict.get("lesson"):
                bits.append("lesson held: %s" % verdict["lesson"])
            held = (" " + "; ".join(bits)) if bits else ""
        if lesson_id:
            held += " (change lesson %s)" % lesson_id
        _ledger.record(
            base=base, action="change_noticed",
            canonical="noticed change mid-job: %s" % what,
            did="Noticed %s — decided to %s.%s"
                % (what, decision, held),
            for_whom="owner", context=context or "change watch",
            source="own",
            outcome="ok" if decision in ("continue", "replan")
            else "paused")
    except Exception:
        pass
