"""Exact-time reminder firing for Wren PC (V15, #28).

Filing + due/overdue lists already exist (tools/tracker.py),
but firing was only a quiet block checked after a reply — a
6pm reminder only surfaced on the next reply after 6pm, and
never if nobody talked to it. This module is the tick: given
the reminders list, it returns the ones due RIGHT NOW that
have not fired yet, and records that they fired, so a
reminder fires once, at its time, and never twice.

The GUI runs due_now() from its after() tick (the
avatar-sync-tick pattern); the CLI `reminders tick` command
does the same. Fired reminders land in chat, where she sees
them when she looks — there is no notification permission
question on PC. Fired state lives in self/reminders_fired.json,
so a restart never re-fires an old reminder.

Missed check-in (Nov 15, Bunny's fix for the next-day gap):
a reminder whose day passed while Wren was closed never
fired — due_now only fires same-day items. missed_now()
collects those (due before today, never fired, not yet
asked) and checkin_line() words the question: Wren was
closed when it came due, did she make it / do it? Asked
state lives in self/reminders_asked.json, one question at
a time, never twice. answer_checkin() handles her answer:
yes marks the reminder done, no offers help or a new
reminder, anything else lets the question lapse.

due_now() and missed_now() accept the reminders list or
the whole reminders() dict (they read the "items" list
out of a dict). That shape matters: the GUI used to pass
the dict and nothing ever fired — fixed Nov 15, with a
test. Never silently fire nothing again.

Stdlib only. Never raises.
"""

import json
import re
from datetime import date, datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
FIRED_FILE = BASE / "self" / "reminders_fired.json"


def _load_fired(path=None):
    path = Path(path) if path else FIRED_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_fired(data, path=None):
    path = Path(path) if path else FIRED_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(path)
        return True
    except OSError:
        return False


def _parse_time(text):
    """A reminder's due time as (date, time) — "2026-11-10 18:00",
    "18:00", "6pm" — or None when it has no usable time."""
    import re
    text = (text or "").strip()
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})[ T](\d{1,2}):(\d{2})", text)
    if m:
        try:
            return (date(int(m.group(1)), int(m.group(2)), int(m.group(3))),
                    (int(m.group(4)), int(m.group(5))))
        except ValueError:
            return None
    m = re.search(r"\b(\d{1,2}):(\d{2})\s*([ap]m)?\b", text, re.I)
    if m:
        hour, minute = int(m.group(1)), int(m.group(2))
        ampm = (m.group(3) or "").lower()
        if ampm == "pm" and hour < 12:
            hour += 12
        if ampm == "am" and hour == 12:
            hour = 0
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return (date.today(), (hour, minute))
    m = re.search(r"\b(\d{1,2})\s*([ap]m)\b", text, re.I)
    if m:
        hour = int(m.group(1))
        if m.group(2).lower() == "pm" and hour < 12:
            hour += 12
        if m.group(2).lower() == "am" and hour == 12:
            hour = 0
        if 0 <= hour <= 23:
            return (date.today(), (hour, 0))
    return None


def _key(item):
    """A stable key for a reminder, so it fires once."""
    if isinstance(item, dict):
        return "%s|%s" % (item.get("date") or "", item.get("text") or "")
    return str(item)


def due_now(reminders, now=None, fired_path=None):
    """The reminders due right now that have not fired yet.
    reminders is the tracker list (dicts with date/text, or
    plain strings) — or the whole reminders() dict, whose
    "items" list is read out. Returns the due ones, in order.
    Does not mark them fired — call mark_fired() after
    delivering, so a delivery failure can retry on the next
    tick."""
    now = now or datetime.now()
    if isinstance(reminders, dict):
        # The GUI used to pass the whole reminders() dict
        # here and nothing ever fired (iterating a dict
        # yields its keys, not the reminders) — unwrap it
        # rather than silently firing nothing.
        reminders = reminders.get("items") or []
    fired = _load_fired(fired_path)
    due = []
    for item in reminders or []:
        text = item.get("text") if isinstance(item, dict) else str(item)
        when = _parse_time(text)
        if when is None:
            # A date-only reminder fires on its day, once.
            d = item.get("date") if isinstance(item, dict) else None
            if d and str(d)[:10] == now.date().isoformat():
                key = _key(item)
                if key not in fired:
                    due.append(item)
            continue
        due_date, (hour, minute) = when
        # A full datetime comparison, not same-day plus
        # time-of-day: a reminder due at 23:59 must still
        # fire when the tick first runs at 00:00 the next
        # day. The old same-day check dropped it at midnight
        # (bug-hunt, Nov 16 — three short-reminder tests
        # failed only when the run crossed midnight).
        due_dt = datetime(due_date.year, due_date.month, due_date.day,
                          hour, minute)
        if due_dt <= now:
            key = _key(item)
            if key not in fired:
                due.append(item)
    return due


def mark_fired(items, now=None, fired_path=None):
    """Record reminders as fired, so they never fire twice."""
    now = now or datetime.now()
    fired = _load_fired(fired_path)
    for item in items or []:
        fired[_key(item)] = now.isoformat()
    _save_fired(fired, fired_path)
    return True


# --- Missed check-in (Nov 15) ------------------------------------
# A reminder whose day passed while Wren was closed never
# fired — due_now only fires same-day items. The check-in
# asks about it once, in plain words, and never twice.

ASKED_FILE = BASE / "self" / "reminders_asked.json"


def _load_asked(path=None):
    path = Path(path) if path else ASKED_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_asked(data, path=None):
    path = Path(path) if path else ASKED_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2),
                       encoding="utf-8")
        tmp.replace(path)
        return True
    except OSError:
        return False


def _due_date(item, now=None):
    """The day an item came due, or None when it has no
    usable date. The item's own "date" (the deadline day)
    is authoritative; the clock time in its text is only
    the time of day. A bare time like "6pm" reads as today,
    so it can never be missed — only a dated item can be.
    Never raises."""
    try:
        d = item.get("date") if isinstance(item, dict) else None
        if d:
            return datetime.strptime(str(d)[:10],
                                     "%Y-%m-%d").date()
        text = item.get("text") if isinstance(item, dict) \
            else str(item)
        when = _parse_time(text)
        return when[0] if when else None
    except Exception:
        return None


def missed_now(reminders, now=None, fired_path=None,
               asked_path=None):
    """Reminders whose day passed while Wren was closed:
    due before today, never fired, not yet asked about.
    Earliest first. A due-today item is never missed (it
    still fires on time through due_now); a fired item
    never becomes a missed question. Accepts the reminders
    list or the reminders() dict, like due_now. Never
    raises."""
    try:
        now = now or datetime.now()
        if isinstance(reminders, dict):
            reminders = reminders.get("items") or []
        fired = _load_fired(fired_path)
        asked = _load_asked(asked_path)
        out = []
        for item in reminders or []:
            due_date = _due_date(item, now)
            if due_date is None or due_date >= now.date():
                continue
            key = _key(item)
            if key in fired or key in asked:
                continue
            out.append(item)
        out.sort(key=lambda i: (_due_date(i, now) or date.max,
                                str(i.get("text")
                                    if isinstance(i, dict)
                                    else i)))
        return out
    except Exception:
        return []


def _clean_name(text):
    """The reminder's name without its stored stamp —
    "call mum (2026-11-14 14:20)" is just "call mum".
    Never raises."""
    import re
    try:
        name = re.sub(
            r"\s*\(\d{4}-\d{2}-\d{2} \d{2}:\d{2}\)\s*$", "",
            (text or "").strip()).strip()
        return name or (text or "").strip()
    except Exception:
        return (text or "").strip()


# Event-vs-task wording for the check-in question — a
# labelled guess (Nov 15): these words mean going
# somewhere or meeting someone ("did you make it?"),
# everything else is a job to do ("did you do it?").
# The default is the task wording; getting it wrong
# costs nothing, she just answers yes or no.
_EVENT_WORDS = (
    "call", "meet", "meeting", "appointment", "visit",
    "dinner", "lunch", "breakfast", "brunch", "party",
    "class", "lesson", "show", "concert", "flight",
    "train", "bus", "pickup", "interview", "date",
    "wedding", "doctor", "dentist", "church", "game",
    "match", "practice", "rehearsal", "audition",
    "funeral", "graduation", "conference",
)
_EVENT_PHRASES = ("pick up", "drop off", "go to", "go see")


def checkin_line(item):
    """The missed check-in question, in plain words: Wren
    was closed when the reminder came due, did she make
    it (an event) or do it (a task)? Never raises."""
    try:
        text = item.get("text") if isinstance(item, dict) \
            else str(item)
        what = _clean_name(text)
        low = " " + what.lower() + " "
        words = set(re.findall(r"[a-z]+", what.lower()))
        event = bool(words & set(_EVENT_WORDS)) or \
            any(p in low for p in _EVENT_PHRASES)
        if event:
            return ("I was closed when your reminder to %s "
                    "came due — did you make it?" % what)
        return ("I was closed when your reminder to %s came "
                "due — did you do it?" % what)
    except Exception:
        return ("I was closed when a reminder came due — "
                "did you get to it?")


def mark_asked(items, now=None, asked_path=None):
    """Record reminders as asked about, so each missed
    check-in is asked once and never twice. Stores the
    item's project/date/text too, so the answer handler
    can find the deadline to mark done. Returns True.
    Never raises."""
    try:
        now = now or datetime.now()
        asked = _load_asked(asked_path)
        for item in items or []:
            key = _key(item)
            asked[key] = {
                "asked_at": now.isoformat(),
                "project": item.get("project")
                if isinstance(item, dict) else None,
                "date": item.get("date")
                if isinstance(item, dict) else None,
                "text": item.get("text")
                if isinstance(item, dict) else str(item),
            }
        return _save_asked(asked, asked_path)
    except Exception:
        return False


def checkin_canonical(item):
    """The pending-question marker for a missed check-in:
    the project/date/text as JSON, so the answer handler
    can find the exact deadline to mark done. Never
    raises."""
    try:
        return json.dumps({
            "project": item.get("project")
            if isinstance(item, dict) else None,
            "date": item.get("date")
            if isinstance(item, dict) else None,
            "text": item.get("text")
            if isinstance(item, dict) else str(item),
        })
    except Exception:
        return ""


def answer_checkin(pending, stripped, base=None):
    """Answer a pending missed check-in. Returns the reply,
    or None when the turn is not an answer (the question
    lapses and the turn carries on as a new turn). Yes
    marks the reminder done; no offers help or a new
    reminder. Never raises."""
    try:
        from pathlib import Path as _Path
        from tools import phrase_match as _pm
        from tools import talk_fallback as _tf
        from tools import tracker as _trk
        canon = (pending or {}).get("canonical") or ""
        try:
            info = json.loads(canon)
        except Exception:
            return None
        if not isinstance(info, dict):
            return None
        if _pm.match_exact(stripped or "", _tf.YES_PHRASES):
            projects_dir = (_Path(base) / "projects"
                            if base else None)
            ok, _msg = _trk.mark_done_by_key(
                info.get("project"), info.get("date"),
                info.get("text"),
                note="made it — asked after it was missed",
                projects_dir=projects_dir)
            if ok:
                return ("Glad you made it — I've marked it "
                        "done.")
            return ("Glad you made it — that one isn't on "
                    "the list any more, so there's nothing "
                    "to mark off.")
        if _pm.match_exact(stripped or "", _tf.NO_PHRASES):
            return ("No worries — want me to help with it "
                    "now, or remind you again later?")
        return None
    except Exception:
        return None


def fire_line(item):
    """A due reminder as a chat line."""
    if isinstance(item, dict) and item.get("line"):
        # A dated-memory reminder already carries its exact
        # firing line (what, when, where it came from).
        return item["line"]
    text = item.get("text") if isinstance(item, dict) else str(item)
    return "Reminder: %s" % text


def _memory_key(item):
    """A stable key for a dated-memory reminder, distinct from
    tracker reminders so the two can never mark each other fired."""
    if isinstance(item, dict):
        return "memory|%s|%s" % (item.get("row_id", "?"),
                                 item.get("date") or "")
    return "memory|%s" % str(item)


def memory_due_now(store, now=None, fired_path=None):
    """The dated memories due right now that have not fired yet.
    A dated memory becomes a reminder on its date, through the
    existing reminder firing shape: due once, never twice. Does
    not mark them fired — call mark_memory_fired() after
    delivering, so a delivery failure can retry on the next tick."""
    from tools import forever_memory as fm

    now = now or datetime.now()
    fired = _load_fired(fired_path)
    due = []
    for item in fm.memory_reminders(store, now.date().isoformat()):
        if _memory_key(item) not in fired:
            due.append(item)
    return due


def mark_memory_fired(items, now=None, fired_path=None):
    """Record dated-memory reminders as fired, so they never
    fire twice."""
    now = now or datetime.now()
    fired = _load_fired(fired_path)
    for item in items or []:
        fired[_memory_key(item)] = now.isoformat()
    _save_fired(fired, fired_path)
    return True
