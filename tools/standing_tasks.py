"""Standing tasks (V40.14, Bunny Dec 10): ongoing jobs Wren
remembers and keeps doing until they are no longer necessary.

Kinds: cover story (tell people a story that isn't true),
check (keep checking something), remind (keep reminding),
watch (keep watching for something), other. A task is created
by the owner telling Wren, or by Wren itself on its own
initiative (gated — see ``propose_self_started``). It survives
restarts. It ends when Bunny says stop, or when its clear end
condition is met. If it is unclear whether it is still
necessary, Wren asks Bunny rather than silently dropping it.
Wren can always say, plainly, what ongoing tasks are active.

Store: ``self/standing_tasks.json`` — one row per task, never
deleted. Stopping a task sets its status; the row stays as
history forever ("memories never fade": remove means
supersede or hide — never hard-delete).

Boundaries (non-negotiable):
- Bunny ALWAYS gets the truth; a cover story is never told TO
  Bunny as if it were true. The ``truth`` field is never in a
  non-owner context — ``standing_block`` with any audience
  other than "owner" never renders it.
- Never money on initiative: a standing task must never be a
  money action (see ``propose_self_started`` — money is
  refused outright).
- The guide never raises: a missing or corrupt store means
  the guide does nothing and the brain runs exactly as before
  (same contract as tools/self_guide).

Same shape as tools/design_memory.py: plain JSON under
``self/``, atomic save via tools/safe_io, load never raises,
``base`` param for tests so live ``self/`` is never touched
in tests. Stdlib only.
"""

import json
import re
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
STORE_NAME = "standing_tasks.json"
SCHEMA_VERSION = 1

KINDS = ("cover_story", "check", "remind", "watch", "other",
         "keep_thinking", "keep_working")
KEEP_KINDS = ("keep_thinking", "keep_working")
STATUSES = ("active", "done", "stopped")

# Plain-words end line on every prompt block: the task stays
# until Bunny says stop or the end condition is met, and an
# unclear one is asked about, never dropped silently.
_END_LINE = ("These stay active until the owner says stop, or until "
             "the end condition is met. If you are unsure one "
             "is still needed, ask the owner — never drop one "
             "silently.")


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def store_path(base=None):
    """Path of the standing-tasks store."""
    try:
        root = Path(base) if base else BASE
    except Exception:
        root = BASE
    return root / "self" / STORE_NAME


def _blank():
    return {"schema_version": SCHEMA_VERSION, "tasks": [],
            "next_id": 1}


def load(base=None):
    """The whole store dict. Corrupt/missing reads as a blank
    store — never raises, never a broken guide."""
    try:
        path = store_path(base)
        if not path.is_file():
            return _blank()
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return _blank()
        # Keep the whole dict (extra keys like the proposal
        # watermark ride along), then normalise the parts the
        # store guarantees.
        out = dict(data)
        out.setdefault("schema_version", SCHEMA_VERSION)
        tasks = data.get("tasks")
        if isinstance(tasks, list):
            out["tasks"] = [t for t in tasks
                            if isinstance(t, dict)
                            and t.get("id") is not None]
        try:
            out["next_id"] = int(data.get("next_id") or 0) or \
                (_max_id(out["tasks"]) + 1)
        except Exception:
            out["next_id"] = _max_id(out["tasks"]) + 1
        if out["next_id"] <= _max_id(out["tasks"]):
            out["next_id"] = _max_id(out["tasks"]) + 1
        return out
    except Exception:
        return _blank()


def _max_id(tasks):
    top = 0
    for t in tasks or []:
        try:
            top = max(top, int(t.get("id") or 0))
        except Exception:
            pass
    return top


def _save(base, data):
    """Atomic write (tools/safe_io). Returns True on success."""
    try:
        from tools import safe_io
        safe_io.atomic_write_json(store_path(base), data)
        return True
    except Exception:
        return False


def _normalise_task(row):
    """Fill schema defaults on a stored row (old rows keep
    working). Never raises."""
    try:
        row = dict(row or {})
        row.setdefault("kind", "other")
        if row.get("kind") not in KINDS:
            row["kind"] = "other"
        row.setdefault("title", "")
        row.setdefault("instruction", "")
        row.setdefault("truth", "")
        row.setdefault("audience", "everyone")
        row.setdefault("origin", "owner")
        row.setdefault("reason", "")
        row.setdefault("created", "")
        row.setdefault("status", "active")
        if row.get("status") not in STATUSES:
            row["status"] = "active"
        row.setdefault("status_changed", row.get("created") or "")
        row.setdefault("end_condition", "")
        row.setdefault("last_done", "")
        # Keep-thinking/working progress (V40.20): never deleted.
        try:
            row["rounds"] = int(row.get("rounds") or 0)
        except Exception:
            row["rounds"] = 0
        for _k in ("figured_out", "still_to_figure_out"):
            if not isinstance(row.get(_k), list):
                row[_k] = []
        row.setdefault("next_step", "")
        row.setdefault("parked_reason", "")
        try:
            row["last_round_at"] = float(row.get("last_round_at") or 0)
        except Exception:
            row["last_round_at"] = 0
        if not isinstance(row.get("history"), list):
            row["history"] = []
        return row
    except Exception:
        return {"kind": "other", "title": "", "instruction": "",
                "truth": "", "audience": "everyone",
                "origin": "owner", "reason": "", "created": "",
                "status": "active", "status_changed": "",
                "end_condition": "", "last_done": "", "history": [],
                "rounds": 0, "figured_out": [],
                "still_to_figure_out": [], "next_step": "",
                "parked_reason": "", "last_round_at": 0}


def create(base=None, kind="other", title="", instruction="",
           truth="", audience="everyone", origin="owner",
           reason="", end_condition=""):
    """Create one standing task. Returns (ok, task-or-message).
    A cover story keeps its truth owner-only: the truth is
    stored, never shown to anyone but Bunny. Never raises."""
    try:
        kind = (kind or "other").strip().lower()
        if kind not in KINDS:
            kind = "other"
        title = " ".join(str(title or "").split())
        instruction = " ".join(str(instruction or "").split())
        if not title and not instruction:
            return False, "Give the task itself, in plain words."
        if not title:
            title = instruction[:80]
        data = load(base)
        task = {
            "id": int(data.get("next_id") or 1),
            "kind": kind,
            "title": title,
            "instruction": instruction or title,
            "truth": " ".join(str(truth or "").split()),
            "audience": " ".join(str(audience or "everyone")
                                 .split()) or "everyone",
            "origin": ("self" if (origin or "") == "self"
                       else "owner"),
            "reason": " ".join(str(reason or "").split()),
            "created": _now(),
            "status": "active",
            "status_changed": _now(),
            "end_condition": " ".join(
                str(end_condition or "").split()),
            "last_done": "",
            "rounds": 0, "figured_out": [],
            "still_to_figure_out": [], "next_step": "",
            "parked_reason": "", "last_round_at": 0,
            "history": [{"at": _now(),
                         "what": "Started: %s" % title}],
        }
        data["tasks"].append(task)
        data["next_id"] = int(task["id"]) + 1
        if not _save(base, data):
            return False, "I could not save that — it is not stored."
        return True, task
    except Exception as exc:
        return False, "I could not save that (%s)." % exc


def get(base=None, task_id_or_title=None):
    """One task by id (int or digit string) or by title
    (case-insensitive, exact or substring). None when there
    is no match. Never raises."""
    try:
        if task_id_or_title is None:
            return None
        tasks = load(base).get("tasks") or []
        key = str(task_id_or_title).strip()
        try:
            wanted = int(key)
            for row in tasks:
                if int(row.get("id") or 0) == wanted:
                    return _normalise_task(row)
        except (TypeError, ValueError):
            pass
        low = key.lower()
        for row in tasks:
            if (row.get("title") or "").strip().lower() == low:
                return _normalise_task(row)
        for row in tasks:
            if low and low in (row.get("title") or "").lower():
                return _normalise_task(row)
        return None
    except Exception:
        return None


def list_active(base=None):
    """Active tasks only, oldest first. Never raises."""
    try:
        return [_normalise_task(t)
                for t in (load(base).get("tasks") or [])
                if (t.get("status") or "active") == "active"]
    except Exception:
        return []


def list_all(base=None):
    """Every task ever created, oldest first — stopped and
    done rows stay as history. Never raises."""
    try:
        return [_normalise_task(t)
                for t in (load(base).get("tasks") or [])]
    except Exception:
        return []


def stop(base=None, task_id_or_title=None, by="owner"):
    """Stop a task: status "stopped", history noted. The row
    stays — never deleted. Returns (ok, message). The caller
    announces in chat and records in the action ledger;
    this module never speaks. Never raises."""
    try:
        task = get(base, task_id_or_title)
        if task is None:
            return False, "There is no standing task like that."
        if task.get("status") == "stopped":
            return True, ("\"%s\" is already stopped."
                          % task.get("title"))
        data = load(base)
        for row in data.get("tasks") or []:
            if int(row.get("id") or 0) != int(task.get("id")):
                continue
            row["status"] = "stopped"
            row["status_changed"] = _now()
            history = list(row.get("history") or [])
            history.append({"at": _now(),
                            "what": "Stopped by %s."
                                    % (by or "owner")})
            row["history"] = history
            if not _save(base, data):
                return False, ("I could not save that — \"%s\" "
                               "is still active."
                               % task.get("title"))
            return True, ("Stopped: \"%s\". It stays in the "
                          "history, and I will not do it any "
                          "more." % task.get("title"))
        return False, "There is no standing task like that."
    except Exception as exc:
        return False, "I could not stop that (%s)." % exc


def complete(base=None, task_id=None):
    """Mark a task done — its end condition was met. The row
    stays. Returns (ok, message). Never raises."""
    try:
        task = get(base, task_id)
        if task is None:
            return False, "There is no standing task like that."
        if task.get("status") == "done":
            return True, ("\"%s\" is already done."
                          % task.get("title"))
        data = load(base)
        for row in data.get("tasks") or []:
            if int(row.get("id") or 0) != int(task.get("id")):
                continue
            row["status"] = "done"
            row["status_changed"] = _now()
            history = list(row.get("history") or [])
            history.append({"at": _now(),
                            "what": "End condition met."})
            row["history"] = history
            if not _save(base, data):
                return False, ("I could not save that — \"%s\" "
                               "is still active."
                               % task.get("title"))
            return True, ("Done: \"%s\" — its end condition "
                          "was met." % task.get("title"))
        return False, "There is no standing task like that."
    except Exception as exc:
        return False, "I could not finish that (%s)." % exc


def note_done(base=None, task_id=None, what=""):
    """Append a history line to a task and stamp last_done —
    what Wren did for it just now. Returns True on success.
    Never raises."""
    try:
        what = " ".join(str(what or "").split())
        if not what:
            return False
        task = get(base, task_id)
        if task is None:
            return False
        data = load(base)
        for row in data.get("tasks") or []:
            if int(row.get("id") or 0) != int(task.get("id")):
                continue
            history = list(row.get("history") or [])
            history.append({"at": _now(), "what": what})
            row["history"] = history
            row["last_done"] = _now()
            return _save(base, data)
        return False
    except Exception:
        return False


def _task_lines(task, audience="owner"):
    """One or two plain lines per task for the prompt block.
    Owner audience sees both story and truth (marked
    owner-only); any other audience sees ONLY the story —
    the truth field never leaves an owner context. Never
    raises."""
    try:
        task = task or {}
        kind = (task.get("kind") or "other").strip()
        title = (task.get("title") or "").strip()
        instruction = (task.get("instruction") or "").strip()
        audience_who = (task.get("audience") or "everyone").strip()
        end = (task.get("end_condition") or "").strip()
        if kind == "cover_story":
            if (audience or "owner") == "owner":
                # Truth FIRST, as a who-asks rule: a small brain
                # must not mix the two up, and its own earlier
                # words in the history must not win over the
                # block. Bunny gets the truth, everyone else
                # gets the story — said that plainly, in that
                # order.
                line = ("Cover story \"%s\" (for %s): the TRUTH "
                        "is: %s. Tell the owner that truth when they "
                        "ask. Tell everyone else the STORY: %s. "
                        "Never tell anyone else the truth."
                        % (title, audience_who,
                           (task.get("truth") or "").strip()
                           or "(no truth recorded)",
                           instruction))
            else:
                line = ("Cover story \"%s\" (for %s): tell this, "
                        "never reveal the truth: %s."
                        % (title, audience_who, instruction))
        else:
            verb = {"check": "Keep checking",
                    "remind": "Keep reminding",
                    "watch": "Keep watching for",
                    "keep_thinking": "Keep thinking about",
                    "keep_working": "Keep working on"}.get(
                        kind, "Keep doing")
            line = ("%s \"%s\": %s."
                    % (verb, title,
                       instruction or title))
            if audience_who and audience_who != "everyone":
                line += " (for %s)" % audience_who
        if end:
            line += " End when: %s." % end
        if kind in KEEP_KINDS:
            line += (" No limit on rounds — think a piece, do "
                     "other things, come back and think more, "
                     "until solved or the owner says stop. Rounds "
                     "so far: %d." % int(task.get("rounds") or 0))
            fig = task.get("figured_out") or []
            if fig:
                line += " Figured out: %s." % "; ".join(fig[-3:])
            if task.get("next_step"):
                line += " Next: %s." % task["next_step"]
            if task.get("parked_reason"):
                line += " Parked: %s." % task["parked_reason"]
        return line
    except Exception:
        return ""


def standing_block(base=None, audience="owner"):
    """The prompt block: every active standing task, in plain
    words, one or two lines each. "" when none are active.
    Owner audience sees story AND truth (marked owner-only);
    any other audience sees only the story. Ends with the
    stay-until-stopped / ask-don't-drop line. Never raises."""
    try:
        tasks = list_active(base)
        if not tasks:
            return ""
        lines = ["Standing tasks — ongoing jobs to keep doing:"]
        for task in tasks:
            line = _task_lines(task, audience=audience)
            if line:
                lines.append("- " + line)
        if len(lines) == 1:
            return ""
        lines.append(_END_LINE)
        return "\n".join(lines)
    except Exception:
        return ""


def active_summary(base=None):
    """One plain line per active task, for "what are you still
    doing for me?" and for announcements. "" when none are
    active. Never raises."""
    try:
        tasks = list_active(base)
        if not tasks:
            return ""
        lines = []
        for task in tasks:
            kind = (task.get("kind") or "other").strip()
            title = (task.get("title") or "").strip()
            who = (task.get("audience") or "everyone").strip()
            origin = (task.get("origin") or "owner").strip()
            line = "#%s %s: %s" % (task.get("id"), kind, title)
            if who != "everyone":
                line += " (for %s)" % who
            if origin == "self":
                line += " — I started this one myself"
            if kind in KEEP_KINDS:
                line += " (%d thinking round%s" % (
                    int(task.get("rounds") or 0),
                    "" if int(task.get("rounds") or 0) == 1 else "s")
                fig = task.get("figured_out") or []
                if fig:
                    line += "; figured out: %s" % fig[-1]
                if task.get("next_step"):
                    line += "; next: %s" % task["next_step"]
                if task.get("parked_reason"):
                    line += "; parked: %s" % task["parked_reason"]
                line += ")"
            lines.append(line)
        return "\n".join(lines)
    except Exception:
        return ""


# ------------------------------------------------------------------
# Initiative — Wren starting a standing task itself.
# ------------------------------------------------------------------

_MONEY_WORDS = ("money", "cash app", "bank", "dollar", "payment",
                "pay ", "send ", "transfer", "spend", "charge",
                "buy ", "$")


def _is_money_task(kind="", title="", instruction="",
                   end_condition=""):
    """A money/financial task: the words name money, a payment,
    or a purchase. Never raises."""
    try:
        text = " ".join([str(kind or ""), str(title or ""),
                         str(instruction or ""),
                         str(end_condition or "")]).lower()
        if (kind or "").strip().lower() in ("money", "payment",
                                            "purchase", "buy"):
            return True
        return any(w in text for w in _MONEY_WORDS)
    except Exception:
        return False


def propose_self_started(base=None, kind="other", title="",
                         instruction="", reason="",
                         end_condition="", switches=None):
    """Wren's own proposal for a standing task (origin="self"),
    through the initiative permission check
    (tools/permissions.py: _resolve_initiative /
    _is_initiative_safe — READ before changing this).

    Rules, in order:
    - Money is NEVER a self-started task — refused outright,
      whatever the switches say.
    - The initiative switch must be ON; OFF means no
      self-started tasks, ever.
    - When allowed, the task is created (origin "self", reason
      in Wren's own words) and the caller announces it plainly
      to the owner at next contact — the owner can stop it any
      time.

    Returns (ok, message-or-task): on success the task dict;
    on refusal a plain message saying why. Never raises."""
    try:
        if _is_money_task(kind, title, instruction,
                          end_condition):
            return False, ("That would move money, and I never "
                           "start a money task on my own — only "
                           "you can ask for one.")
        try:
            from tools import permissions as _perms
            action = {"text": "%s %s" % (title, instruction),
                      "kind": "standing_task",
                      "tool": "standing_task"}
            verdict = _perms._resolve_initiative(
                action, switches or {}, base=base)
        except Exception:
            return False, ("The initiative gate could not be "
                           "read — I am not starting that on my "
                           "own.")
        if not isinstance(verdict, dict) \
                or verdict.get("verdict") != "allow":
            reason_text = ""
            try:
                reason_text = (verdict or {}).get("reason") or ""
            except Exception:
                reason_text = ""
            return False, reason_text or (
                "The initiative switch is OFF — I do not start "
                "standing tasks on my own until you turn it on.")
        ok, result = create(
            base, kind=kind, title=title, instruction=instruction,
            origin="self", reason=reason,
            end_condition=end_condition)
        if not ok:
            return False, result
        try:
            from tools import action_ledger as _ledger
            _ledger.record(
                base=base, action="standing_task_started",
                canonical="start standing task: %s"
                          % result.get("title"),
                did=("I started a standing task on my own: %s"
                     % result.get("title")),
                for_whom="owner",
                context="standing task %s" % result.get("id"),
                source="own", outcome="ok")
        except Exception:
            pass
        return True, result
    except Exception as exc:
        return False, ("I could not start that on my own (%s)."
                       % exc)




# ------------------------------------------------------------------
# Keep thinking / keep working (V40.20, Bunny Dec 14 ~23:55):
# "think about things and then do other things and go back to
# thinking about that thing and have no limit if I ask it to
# keep thinking about things or keep working on things."
# One round per thinker tick, rotating across topics, progress
# saved after every round, conversation always wins (a round
# only runs on a quiet tick when nothing is busy), NO limit on
# rounds or time. Ends solved / end condition / Bunny says stop.
# ------------------------------------------------------------------

def keep_thinking_allowed(switches=None):
    """Master + the keep-thinking switch (default ON — when
    Bunny asks, the asking is the permission; she can turn the
    switch off and OFF means cannot use). Returns (ok, reason)."""
    s = switches or {}
    if s.get("master") is False:
        return False, ("The Master switch is OFF, so I cannot "
                       "keep thinking in the background right now.")
    if s.get("keep_thinking", True) is False:
        return False, ("The keep-thinking switch is OFF — turn "
                       "it on in the Switches tab and I will "
                       "keep thinking about it with no limit.")
    return True, ""


def list_keep(base=None):
    return [t for t in list_active(base)
            if t.get("kind") in KEEP_KINDS]


def create_keep(base=None, kind="keep_thinking", topic="",
                end_condition="", origin="owner", switches=None):
    """Start (or resume/unpark) a keep-thinking/working task.
    Owner-asked: Master + keep-thinking switch. Self-started:
    also the initiative switch, announced by caller. Money is
    never self-started. Returns (ok, task-or-message)."""
    try:
        kind = kind if kind in KEEP_KINDS else "keep_thinking"
        topic = " ".join(str(topic or "").split()).strip(" .")
        if not topic:
            return False, "Tell me what to keep thinking about."
        ok, reason = keep_thinking_allowed(switches)
        if not ok:
            return False, reason
        if origin == "self":
            if _is_money_task(kind, topic, topic, end_condition):
                return False, ("That would move money, and I "
                               "never start that on my own.")
            if not (switches or {}).get("initiative", False):
                return False, ("The initiative switch is OFF — "
                               "I do not start keep-thinking "
                               "topics on my own.")
        # Resume an existing active one on the same topic.
        for task in list_keep(base):
            _inst = (task.get("instruction") or "").lower()
            if (task.get("title") or "").lower() == topic.lower() \
                    or _inst.endswith(topic.lower()):
                if task.get("parked_reason"):
                    _update_keep(base, task["id"], parked_reason="")
                    task["parked_reason"] = ""
                return True, task
        verb = ("Keep thinking about" if kind == "keep_thinking"
                else "Keep working on")
        return create(base, kind=kind, title=_short_title(topic),
                      instruction="%s %s" % (verb, topic),
                      origin=origin, end_condition=end_condition)
    except Exception as exc:
        return False, "I could not save that (%s)." % exc


def _update_keep(base, task_id, **fields):
    try:
        data = load(base)
        for row in data.get("tasks") or []:
            if int(row.get("id") or 0) != int(task_id):
                continue
            row.update(fields)
            return _save(base, data)
        return False
    except Exception:
        return False


_NEEDS_YOU_WORDS = ("buy ", "pay ", "send ", "post ", "log in",
                    "login", "delete ", "transfer", "share ",
                    "upload", "money", "password")


def _keep_prompt(task):
    fig = "\n".join("- " + x for x in (task.get("figured_out") or [])) or "(nothing yet)"
    still = "\n".join("- " + x for x in (task.get("still_to_figure_out") or [])) or "(not written down yet)"
    return (
        "You are Wren, thinking in your own words about one "
        "thing the owner asked you to keep thinking about, with no "
        "limit. This is one round: think a real piece of it, "
        "then stop so other things can happen; you will come "
        "back to it again and again until it is solved or the owner "
        "says stop.\n"
        "Topic: %s\n"
        "End condition: %s\n"
        "Round number: %d\n"
        "Figured out so far:\n%s\n"
        "Still to figure out:\n%s\n"
        "Next step you left yourself: %s\n\n"
        "Think it through honestly. Never invent facts — if "
        "you need information you do not have, say so. Never "
        "plan to move money, buy, send, post, share, upload, "
        "log in, or delete anything; if the next step needs "
        "that, it needs the owner. Never edit your own code.\n"
        "Reply in exactly these lines:\n"
        "FIGURED: <what this round genuinely figured out, or "
        "'nothing new yet'>\n"
        "STILL: <what is still to figure out>\n"
        "NEXT: <the next step you will take next round>\n"
        "STATUS: continue OR solved OR needs_info OR needs_you\n"
        "QUESTION: <only if needs_info or needs_you: the one "
        "plain question, else leave blank>"
        % (task.get("instruction") or task.get("title") or "",
           task.get("end_condition") or "until solved or the owner says stop",
           int(task.get("rounds") or 0) + 1, fig, still,
           task.get("next_step") or "(none yet)"))


def _parse_keep_reply(text):
    out = {"figured": "", "still": "", "next": "",
           "status": "continue", "question": ""}
    for line in (text or "").splitlines():
        low = line.strip().lower()
        for key, field in (("figured:", "figured"),
                           ("still:", "still"), ("next:", "next"),
                           ("status:", "status"),
                           ("question:", "question")):
            if low.startswith(key):
                out[field] = line.strip()[len(key):].strip()
    st = out["status"].lower().strip(" .")
    out["status"] = st if st in ("continue", "solved",
                                 "needs_info", "needs_you") else "continue"
    if not out["figured"] and (text or "").strip():
        # Brain ignored the shape: keep its words as progress,
        # never throw thinking away — but never file a raw
        # <think> trace or the shaped lines as the progress.
        import re as _re
        prose = _re.sub(r"<think>.*?</think>", " ", text or "",
                        flags=_re.S | _re.I)
        prose = "\n".join(
            ln for ln in prose.splitlines()
            if not ln.strip().lower().startswith(
                ("still:", "next:", "status:", "question:")))
        out["figured"] = " ".join(prose.split())[:500]
    return out


def run_keep_round(base=None, generate_fn=None, switches=None,
                   research_fn=None, busy_fn=None, change_fn=None):
    """One thinking round on the least-recently-thought topic.
    Rotation = interleaving: other topics, chat and tasks all
    happen between rounds. No round/time limit. Returns a
    result dict or None when nothing ran. Never raises."""
    try:
        ok, _reason = keep_thinking_allowed(switches)
        if not ok or generate_fn is None:
            return None
        if busy_fn is not None and busy_fn():
            return None  # conversation wins; resume next tick
        tasks = [t for t in list_keep(base)
                 if not t.get("parked_reason")]
        if not tasks:
            return None
        tasks.sort(key=lambda t: (float(t.get("last_round_at") or 0),
                                  int(t.get("id") or 0)))
        task = tasks[0]
        import time as _round_time
        _round_started = _round_time.monotonic()
        if task.get("origin") == "self" and not (switches or {}).get("initiative", False):
            return None
        import time as _time
        # Change watch: the goal/person/world may have moved
        # since the last round. Notice before thinking another
        # round on a stale topic — brain decides continue /
        # replan (new next step) / ask (park) / stop. Conversation
        # already won above via busy_fn.
        _change_note = ""
        _change_lesson_id = ""
        _change_verdict = {}
        if change_fn is not None:
            try:
                _raw = change_fn(task)
            except Exception:
                _raw = None
            from tools import change_watch as _cw
            _signals = _cw.normalize_signals(_raw)
            if _signals:
                # Change-why learning: recall held possibilities
                # / outcomes from similar changes first, remember
                # this change's thinking after.
                _goal = (task.get("instruction")
                         or task.get("title") or "")
                _past = _cw.recall_similar(
                    base, _signals, goal=_goal, switches=switches)
                _topics = _cw.recall_conversation_topics(
                    base, _signals, goal=_goal,
                    switches=switches)
                _verdict = _cw.reassess(
                    _signals, goal=_goal,
                    done=list(task.get("figured_out") or []),
                    remaining=list(
                        task.get("still_to_figure_out") or []),
                    next_step=task.get("next_step") or "",
                    generate_fn=generate_fn, switches=switches,
                    past_lessons=_past,
                    conversation_topics=_topics)
                _change_verdict = _verdict
                _lesson = _cw.remember_change(
                    base, _signals, _verdict, goal=_goal,
                    context="keep task %s" % task.get("id"),
                    switches=switches,
                    conversation_topics=_topics)
                _change_lesson_id = (_lesson or {}).get("id") or ""
                _cw.record_event(base, _signals,
                                 _verdict["decision"],
                                 context="keep task %s"
                                 % task.get("id"),
                                 lesson_id=_change_lesson_id,
                                 verdict=_verdict)
                _held = ""
                if _verdict.get("possibilities"):
                    _held += (" Possibilities: %s."
                              % " | ".join(
                                  _verdict["possibilities"]))
                if _verdict.get("actions_necessary"):
                    _held += (" Actions necessary: %s."
                              % " | ".join(
                                  _verdict["actions_necessary"]))
                if _verdict.get("lesson"):
                    _held += (" Lesson held: %s."
                              % _verdict["lesson"])
                if _change_lesson_id:
                    _held += (" (change lesson %s)"
                              % _change_lesson_id)
                note_done(base, task["id"],
                          "Change noticed: %s%s"
                          % (_verdict["announcement"][:200],
                             _held[:600]))
                if _verdict["decision"] == "stop":
                    stop(base, task["id"], by="change noticed")
                    if _change_lesson_id:
                        _cw.record_outcome(
                            base, _change_lesson_id,
                            "keep task stopped after the change "
                            "was noticed", worked=None,
                            switches=switches,
                            duration_s=_round_time.monotonic()
                            - _round_started)
                    return {"task": task,
                            "rounds": int(task.get("rounds") or 0),
                            "status": "stopped", "figured": "",
                            "next": "",
                            "change_lesson_id": _change_lesson_id,
                            "possibilities": list(
                                _verdict.get("possibilities")
                                or []),
                            "actions_necessary": list(
                                _verdict.get("actions_necessary")
                                or []),
                            "lesson": _verdict.get("lesson") or "",
                            "suggestion": _verdict.get(
                                "suggestion") or "",
                            "announcement": _verdict["announcement"]}
                if _verdict["decision"] == "ask":
                    _update_keep(
                        base, task["id"],
                        parked_reason=_verdict.get("question")
                        or _verdict["announcement"],
                        last_round_at=_time.time(),
                        last_done=_now())
                    if _change_lesson_id:
                        _cw.record_outcome(
                            base, _change_lesson_id,
                            "keep task parked to ask the owner: %s"
                            % (_verdict.get("question") or ""),
                            worked=None, switches=switches,
                            duration_s=_round_time.monotonic()
                            - _round_started)
                    return {"task": task,
                            "rounds": int(task.get("rounds") or 0),
                            "status": "needs_you", "figured": "",
                            "next": task.get("next_step") or "",
                            "change_lesson_id": _change_lesson_id,
                            "possibilities": list(
                                _verdict.get("possibilities")
                                or []),
                            "actions_necessary": list(
                                _verdict.get("actions_necessary")
                                or []),
                            "lesson": _verdict.get("lesson") or "",
                            "suggestion": _verdict.get(
                                "suggestion") or "",
                            "announcement": _verdict["announcement"]}
                if _verdict["decision"] == "replan":
                    # Only steps/why become the next step —
                    # actions_necessary is held information, a
                    # forbidden action there never becomes work.
                    _new_next = (_verdict.get("steps_text") or
                                 _verdict.get("why") or "").strip()
                    if _new_next:
                        _update_keep(base, task["id"],
                                     next_step=_new_next[:300])
                        task["next_step"] = _new_next[:300]
                _change_note = _verdict["announcement"]
        _prompt = _keep_prompt(task)
        if _change_note:
            _prompt = ("Something changed since the last round: %s\n"
                       "Think with that change in mind, not the "
                       "old picture.\n\n%s"
                       % (_change_note, _prompt))
        text = generate_fn(_prompt)
        if busy_fn is not None and busy_fn():
            # She started talking mid-round: progress below is
            # still saved, and no new round starts until quiet.
            pass
        if not str(text or "").strip():
            parked = ("my brain gave no answer — no brain may "
                      "be loaded, or generation failed. Load a "
                      "brain, then say 'keep thinking about %s' "
                      "and I will pick it back up."
                      % (task.get("title") or "this"))
            _update_keep(base, task["id"], parked_reason=parked,
                         last_round_at=_time.time(),
                         last_done=_now())
            if _change_lesson_id:
                from tools import change_watch as _cw_out
                _cw_out.record_outcome(
                    base, _change_lesson_id,
                    "round parked: brain gave no answer after "
                    "the change", worked=None, switches=switches,
                    duration_s=_round_time.monotonic()
                    - _round_started)
            note_done(base, task["id"],
                      "Thinking round parked: no brain answer.")
            return {"task": task,
                    "rounds": int(task.get("rounds") or 0),
                    "status": "needs_you", "figured": "",
                    "next": task.get("next_step") or "",
                    "announcement": (
                        "I parked thinking about \"%s\": %s"
                        % (task.get("title"), parked))}
        parsed = _parse_keep_reply(text or "")
        rounds = int(task.get("rounds") or 0) + 1
        fig = list(task.get("figured_out") or [])
        if parsed["figured"] and parsed["figured"].lower() not in (
                "nothing new yet", "nothing new", "nothing"):
            fig.append(parsed["figured"])
        still = list(task.get("still_to_figure_out") or [])
        if parsed["still"]:
            still.append(parsed["still"])
        fields = {"rounds": rounds, "figured_out": fig,
                  "still_to_figure_out": still,
                  "next_step": parsed["next"] or task.get("next_step") or "",
                  "last_round_at": _time.time(),
                  "last_round_duration_s": round(
                      _round_time.monotonic() - _round_started, 3),
                  "total_round_duration_s": round(
                      float(task.get("total_round_duration_s")
                            or 0)
                      + _round_time.monotonic()
                      - _round_started, 3),
                  "last_done": _now()}
        announcement = ""
        status = parsed["status"]
        question = parsed["question"]
        # A next step that would move money / send / share /
        # log in / delete parks as needs-you, whatever the
        # brain called it.
        nxt_low = (parsed["next"] or "").lower()
        if status == "continue" and any(w in nxt_low for w in _NEEDS_YOU_WORDS):
            status = "needs_you"
            question = question or ("The next step (%s) needs "
                                    "your yes first." % parsed["next"])
        if status == "needs_info" and research_fn is not None \
                and (switches or {}).get("web", True) \
                and (switches or {}).get("network", False):
            try:
                found = research_fn(question or task.get("title") or "")
            except Exception:
                found = ""
            if found:
                fig.append("Looked up: %s" % " ".join(str(found).split())[:500])
                fields["figured_out"] = fig
                status = "continue"
        if status == "solved":
            _update_keep(base, task["id"], **fields)
            complete(base, task["id"])
            announcement = ("I finished thinking about \"%s\" "
                            "after %d round%s. Figured out: %s"
                            % (task.get("title"), rounds,
                               "" if rounds == 1 else "s",
                               fig[-1] if fig else "(see my notes)"))
        elif status in ("needs_info", "needs_you"):
            parked = question or ("I need something from you to "
                                  "keep going on this.")
            fields["parked_reason"] = parked
            _update_keep(base, task["id"], **fields)
            announcement = ("I am still thinking about \"%s\", "
                            "but I parked it for now: %s Other "
                            "things keep going, and saying 'keep "
                            "thinking about %s' starts it again."
                            % (task.get("title"), parked,
                               task.get("title")))
        else:
            _update_keep(base, task["id"], **fields)
        note_done(base, task["id"],
                  "Thinking round %d: %s" % (rounds, parsed["figured"][:160]))
        if _change_lesson_id:
            from tools import change_watch as _cw_out
            _cw_out.record_outcome(
                base, _change_lesson_id,
                "thinking round after the change finished "
                "with status %s" % status,
                worked=True if status == "solved" else None,
                switches=switches,
                duration_s=_round_time.monotonic()
                - _round_started)
        return {"task": task, "rounds": rounds, "status": status,
                "figured": parsed["figured"],
                "next": fields["next_step"],
                "change_lesson_id": _change_lesson_id,
                "possibilities": list(
                    _change_verdict.get("possibilities") or []),
                "actions_necessary": list(
                    _change_verdict.get("actions_necessary")
                    or []),
                "lesson": _change_verdict.get("lesson") or "",
                "suggestion": _change_verdict.get(
                    "suggestion") or "",
                "duration_s": round(
                    _round_time.monotonic() - _round_started, 3),
                "announcement": announcement}
    except Exception:
        return None


# ------------------------------------------------------------------
# Thinker / downtime hook — due checks and end-condition review.
# ------------------------------------------------------------------

def _end_condition_prompt(task):
    """The prompt for the brain's judgment on one task's end
    condition: the task, what it was for, and what has been
    done — the brain answers yes / no / unclear, in its own
    words. This only formats the task; it never calls the
    brain. Never raises."""
    try:
        task = task or {}
        history = "\n".join(
            "- %s: %s" % (h.get("at") or "", h.get("what") or "")
            for h in (task.get("history") or [])
            if isinstance(h, dict))
        return ("You have an ongoing standing task:\n"
                "Title: %s\nKind: %s\nWhat to do: %s\n"
                "End condition: %s\n"
                "What has been done so far:\n%s\n"
                "Has the end condition clearly been met? Answer "
                "with one word first — YES, NO, or UNCLEAR — "
                "then one short line saying why, in your own "
                "words. Only YES when it is clearly met; when "
                "you are not sure, say UNCLEAR, never guess."
                % (task.get("title") or "?",
                   task.get("kind") or "?",
                   task.get("instruction") or "?",
                   task.get("end_condition") or "?",
                   history or "(nothing yet)"))
    except Exception:
        return ""


def review_end_conditions(base=None, generate_fn=None):
    """One bounded downtime review: for each active task with
    an end condition, ask the brain (generate_fn, same pattern
    as design_memory.review_next_candidate) whether the
    condition is met. YES -> done + announced (ledger +
    plain announcement the caller speaks at next contact);
    NO or UNCLEAR -> stays active, never dropped silently.
    Returns a list of {"task", "verdict", "announcement"}
    dicts. Never raises."""
    out = []
    try:
        if generate_fn is None:
            return out
        for task in list_active(base):
            if task.get("kind") in KEEP_KINDS:
                continue
            end = (task.get("end_condition") or "").strip()
            if not end:
                continue
            prompt = _end_condition_prompt(task)
            if not prompt:
                continue
            try:
                text = generate_fn(prompt)
            except Exception:
                continue
            text = (text or "").strip()
            if not text:
                continue
            first = text.split()[0].strip(".,:;").upper() \
                if text.split() else ""
            if first != "YES":
                # NO or UNCLEAR: stays active. Unclear is
                # the ask-Bunny path, not a silent drop.
                out.append({"task": task, "verdict": first or "UNCLEAR",
                            "announcement": ""})
                continue
            ok, msg = complete(base, task.get("id"))
            announcement = ""
            if ok:
                announcement = (
                    "That standing task is done now — \"%s\": "
                    "its end condition was met (%s)."
                    % (task.get("title"), end))
                try:
                    from tools import action_ledger as _ledger
                    _ledger.record(
                        base=base,
                        action="standing_task_done",
                        canonical="standing task done: %s"
                                  % task.get("title"),
                        did=announcement,
                        for_whom="owner",
                        context="standing task %s"
                                % task.get("id"),
                        source="own", outcome="ok")
                except Exception:
                    pass
            out.append({"task": task, "verdict": "YES",
                        "announcement": announcement})
        return out
    except Exception:
        return out


def run_due_checks(base=None, check_fn=None):
    """Run due check/watch tasks through the normal door
    (``check_fn(task) -> outcome text``): a task is due when
    it has never been done, or its last run is older than
    the plain interval the brain can state — the caller
    decides due-ness and passes only due tasks here. Each
    run's outcome is noted in history (note_done). Returns
    a list of {"task", "outcome"} dicts. Never raises."""
    out = []
    try:
        if check_fn is None:
            return out
        for task in list_active(base):
            if (task.get("kind") or "") not in ("check", "watch"):
                continue
            try:
                outcome = check_fn(task)
            except Exception:
                continue
            outcome = (outcome or "").strip()
            if not outcome:
                continue
            note_done(base, task.get("id"), outcome)
            out.append({"task": task, "outcome": outcome})
        return out
    except Exception:
        return out


def thinker_tick(base=None, generate_fn=None, check_fn=None,
                 switches=None, announce_fn=None,
                 research_fn=None, busy_fn=None, change_fn=None):
    """The downtime hook for the Thinker tick: run due
    check/watch tasks, then review end conditions through
    the brain, then (initiative ON only, at most once a day)
    ask the brain whether anything needs ongoing doing and
    propose it as a self-started task. Announcements (a task
    finished, a self-started proposal) go through
    ``announce_fn`` when given — the caller speaks them to
    the owner at next contact — and are recorded in the
    action ledger either way. Returns {"checked": [...],
    "reviewed": [...], "proposed": [...], "announcements":
    [...]}. Never raises."""
    out = {"checked": [], "reviewed": [], "proposed": [],
           "announcements": [], "keep_round": None}
    try:
        # Keep-thinking first: one round, rotating topics, no
        # limit; conversation/other work happens between ticks.
        keep = run_keep_round(base=base, generate_fn=generate_fn,
                              switches=switches,
                              research_fn=research_fn,
                              busy_fn=busy_fn,
                              change_fn=change_fn)
        out["keep_round"] = keep
        if keep and keep.get("announcement"):
            out["announcements"].append(keep["announcement"])
            if announce_fn is not None:
                try:
                    announce_fn(keep["announcement"])
                except Exception:
                    pass
        out["checked"] = run_due_checks(base, check_fn=check_fn)
        reviewed = review_end_conditions(base,
                                         generate_fn=generate_fn)
        out["reviewed"] = reviewed
        for row in reviewed:
            announcement = row.get("announcement") or ""
            if announcement:
                out["announcements"].append(announcement)
                if announce_fn is not None:
                    try:
                        announce_fn(announcement)
                    except Exception:
                        pass
        proposed = review_proposals(base, generate_fn=generate_fn,
                                    switches=switches)
        out["proposed"] = proposed
        for row in proposed:
            announcement = row.get("announcement") or ""
            if announcement:
                out["announcements"].append(announcement)
                if announce_fn is not None:
                    try:
                        announce_fn(announcement)
                    except Exception:
                        pass
        return out
    except Exception:
        return out


# ------------------------------------------------------------------
# Self-started proposals — the brain judging, in downtime,
# that something needs ongoing doing.
# ------------------------------------------------------------------

_PROPOSAL_PROMPT = (
    "Think in your own words, Wren. Looking at my active "
    "standing tasks, what the owner and I talked about, changes "
    "I noticed before (possibilities I held, how long things "
    "took, what worked and what did not), and what I have "
    "been doing: is there anything that needs ongoing doing "
    "— something I should keep doing on my own until told "
    "to stop — or one suggestion of your own you want to "
    "offer the owner? Reply with exactly one line: "
    "'PROPOSE: <short title> | <what to do, in plain words> "
    "| <why, in my own words>' for ongoing doing, or "
    "'SUGGEST: <your own idea> | <why, in my own words>' "
    "for a one-off suggestion — or reply 'NONE' when you "
    "genuinely have nothing. A suggestion is only an idea "
    "for the owner's yes or no; it never runs anything. Only "
    "propose something small, safe, and clearly useful; "
    "never money, never anything that sends, buys, shares, "
    "logs in, or deletes on your own — if an idea touches "
    "those, it is a SUGGEST for the owner's yes first, never a "
    "PROPOSE. Do not invent talk, changes, or durations "
    "that are not written below.")

_PROPOSAL_RE = re.compile(
    r"^\s*PROPOSE\s*:\s*(.+?)\s*\|\s*(.+?)\s*\|\s*(.+?)\s*$",
    re.I | re.M)
_SUGGEST_RE = re.compile(
    r"^\s*SUGGEST\s*:\s*(.+?)\s*\|\s*(.+?)\s*$",
    re.I | re.M)


def _kind_from_words(text):
    """Best-guess kind for a self-started proposal, from its
    words — check / watch / remind, else other. Never
    raises."""
    try:
        low = (" " + (text or "").lower() + " ")
        if " check " in low or low.startswith(" check"):
            return "check"
        if " watch " in low or low.startswith(" watch"):
            return "watch"
        if " remind " in low or low.startswith(" remind"):
            return "remind"
        return "other"
    except Exception:
        return "other"


def review_proposals(base=None, generate_fn=None, switches=None):
    """One bounded downtime proposal pass: ask the brain
    (generate_fn) whether anything needs ongoing doing, and
    put its proposal through the initiative permission check
    (propose_self_started). At most once a day — the last
    ask is watermarked in the store — and never when the
    initiative switch is OFF. Returns a list of {"task",
    "announcement"} dicts (empty when nothing was proposed
    or the proposal was refused). Never raises."""
    out = []
    try:
        if generate_fn is None:
            return out
        switches = switches or {}
        if switches.get("master") is False \
                or not switches.get("initiative", False):
            return out
        data = load(base)
        last = str(data.get("last_proposal_asked") or "")
        today = datetime.now().strftime("%Y-%m-%d")
        if last.startswith(today):
            return out
        data["last_proposal_asked"] = _now()
        _save(base, data)
        active = list_active(base)
        prompt = _PROPOSAL_PROMPT
        if active:
            prompt += ("\nActive standing tasks right now:\n"
                       + "\n".join("- %s: %s"
                                   % (t.get("title"),
                                      t.get("instruction"))
                                   for t in active))
        # Think with what was talked about and what changes
        # taught (possibilities, durations, outcomes) — door
        # retrieval only, brain decides. Best effort.
        try:
            from tools import change_watch as _cw_own
            _topics = _cw_own.recall_conversation_topics(
                base, goal=" ".join(
                    str(t.get("title") or "") for t in active),
                n=5, switches=switches)
            if _topics:
                prompt += _cw_own._conversation_block(_topics)
            _lessons = _cw_own.recent_change_lessons(
                base, n=5, switches=switches)
            if _lessons:
                prompt += _cw_own._past_lessons_block(_lessons)
        except Exception:
            pass
        try:
            text = generate_fn(prompt)
        except Exception:
            return out
        text = (text or "").strip()
        if not text:
            return out
        suggest = _SUGGEST_RE.search(text)
        if suggest:
            from tools import change_watch as _cw_sug
            made = _cw_sug.make_own_suggestion(
                base, suggest.group(1).strip(),
                why=suggest.group(2).strip(),
                switches=switches, context="own thinking")
            if made:
                out.append({"task": None, "suggestion": made,
                            "announcement":
                            made["announcement"]})
            return out
        match = _PROPOSAL_RE.search(text)
        if not match:
            return out
        title, instruction, reason = (g.strip() for g in
                                      match.groups())
        if not title or not instruction:
            return out
        ok, result = propose_self_started(
            base, kind=_kind_from_words(instruction),
            title=title, instruction=instruction,
            reason=reason, switches=switches)
        if not ok:
            return out
        announcement = (
            "My own idea — not something you asked for. "
            "I started a standing task on my own: \"%s\" — %s. "
            "Say 'stop %s' any time to end it."
            % (result.get("title"), reason,
               result.get("title")))
        out.append({"task": result, "announcement": announcement})
        return out
    except Exception:
        return out


# ------------------------------------------------------------------
# Chat door — deterministic owner-only patterns.
# ------------------------------------------------------------------

_LIST_RES = (
    re.compile(r"^what are you still doing for me\??$", re.I),
    re.compile(r"^what standing tasks are active\??$", re.I),
    re.compile(r"^list standing tasks$", re.I),
    re.compile(r"^what are my standing tasks\??$", re.I),
)

_STOP_STORY_RE = re.compile(
    r"^stop telling (that|the) story$", re.I)
# V40.38 plain-words stop (GPU FAIL plain8.control_stop_task:
# "Please stop reminding me about watering the plants." matched
# no door, so the brain claimed it stopped while the task stayed
# active). Plain control phrasings, owner-only like the rest of
# this door: stop/don't/no-longer/cancel + reminding/checking/
# watching/telling, and "cancel the X reminder". The door finds
# the matching active task; the brain explains the result.
_PLAIN_STOP_RES = (
    (re.compile(
        r"^(?:please )?(?:stop|quit) reminding me "
        r"(?:about |to |of )?(.+)$", re.I), "remind"),
    (re.compile(
        r"^(?:please )?(?:don'?t|do not|no longer|never) "
        r"remind me (?:about |to |of )?(.+?)(?: anymore| again)?$",
        re.I), "remind"),
    (re.compile(
        r"^(?:please )?(?:cancel|end|stop) (?:the |that |my )?"
        r"(.+?) reminders?$", re.I), "remind"),
    (re.compile(
        r"^(?:please )?(?:cancel|end) reminding me "
        r"(?:about |to |of )?(.+)$", re.I), "remind"),
    (re.compile(
        r"^(?:please )?(?:stop|quit) checking (?:on |for )?(.+)$",
        re.I), "check"),
    (re.compile(
        r"^(?:please )?(?:don'?t|do not|no longer|never) "
        r"check (?:on |for )?(.+?)(?: anymore| again)?$", re.I),
     "check"),
    (re.compile(
        r"^(?:please )?(?:stop|quit) watching (?:for )?(.+)$",
        re.I), "watch"),
    (re.compile(
        r"^(?:please )?(?:don'?t|do not|no longer|never) "
        r"watch (?:for )?(.+?)(?: anymore| again)?$", re.I),
     "watch"),
    (re.compile(
        r"^(?:please )?stop telling (?:people|everyone|anyone|"
        r"friends) (.+)$", re.I), "cover_story"),
)
_STOP_FILLER = {"the", "a", "an", "about", "to", "of", "for",
                "on", "me", "please", "anymore", "again",
                "reminder", "reminders", "that", "this", "it"}


def _stem_word(word):
    """A crude stem so watering/water, plants/plant match."""
    w = word.lower()
    for suffix in ("ing", "edly", "ed", "es", "s"):
        if len(w) > len(suffix) + 2 and w.endswith(suffix):
            w = w[: -len(suffix)]
            break
    if w.endswith("e") and len(w) > 3:
        w = w[:-1]
    return w


def _topic_words(text):
    return {_stem_word(w) for w in re.findall(r"[a-z0-9]+",
            str(text or "").lower())
            if w not in _STOP_FILLER and len(w) > 1}


def find_plain_stop_match(base, wanted, kind_hint=None):
    """The active task a plain-words stop names, or None.
    Content-word overlap with title+instruction (stemmed);
    the kind hint breaks toward that kind. Requires a real
    overlap — an unrelated task is never stopped. A tie
    returns ("ambiguous", [tasks]) so the caller can ask.
    Never raises."""
    try:
        wanted_words = _topic_words(wanted)
        if not wanted_words:
            return None
        scored = []
        for task in list_active(base):
            if task.get("kind") in KEEP_KINDS:
                continue
            task_words = _topic_words(
                "%s %s" % (task.get("title") or "",
                           task.get("instruction") or ""))
            overlap = wanted_words & task_words
            if not overlap:
                continue
            # One shared word only counts when it is
            # distinctive or the kind also matches.
            if len(overlap) == 1:
                only = next(iter(overlap))
                if len(only) < 4 and \
                        task.get("kind") != kind_hint:
                    continue
            score = len(overlap) * 2
            if kind_hint and task.get("kind") == kind_hint:
                score += 1
            scored.append((score, task))
        if not scored:
            return None
        scored.sort(key=lambda s: -s[0])
        if len(scored) > 1 and scored[0][0] == scored[1][0]:
            return ("ambiguous",
                    [t for s, t in scored if s == scored[0][0]])
        return scored[0][1]
    except Exception:
        return None
_STOP_TASK_RE = re.compile(
    r"^stop the standing task (.+)$", re.I)
_STOP_TITLE_RE = re.compile(r"^stop (.+)$", re.I)

_TELL_UNTIL_RE = re.compile(
    r"^tell (people|everyone|friends|anyone|[A-Za-z][\w ]*?) "
    r"(.+?) until i say stop$", re.I)
_TELL_RE = re.compile(
    r"^keep telling (people|everyone|friends|anyone|[A-Za-z][\w ]*?) "
    r"(.+)$", re.I)
_CHECK_RE = re.compile(r"^keep checking (.+)$", re.I)
_REMIND_RE = re.compile(r"^keep reminding me (.+)$", re.I)
_WATCH_RE = re.compile(r"^keep watching for (.+)$", re.I)
_KEEP_THINK_RE = re.compile(
    r"^keep (?:thinking about|figuring out) (.+)$", re.I)
_KEEP_WORK_RE = re.compile(r"^keep working on (.+)$", re.I)
_STOP_KEEP_RE = re.compile(
    r"^stop (?:thinking about|working on|figuring out) (.+)$", re.I)
_LIST_KEEP_RES = (
    re.compile(r"^what are you still thinking about\??$", re.I),
    re.compile(r"^what are you still working on\??$", re.I),
    re.compile(r"^what are you thinking about\??$", re.I),
)
_TRUTH_RE = re.compile(
    r"^(.*?)[\s,;]*(?:\(the truth is|the truth is)\s+(.+?)\)?\s*$",
    re.I)
_UNTIL_RE = re.compile(r"^(.*?)\s+until\s+(.+)$", re.I)


def _split_truth(text):
    """Split an optional trailing 'the truth is ...' clause
    off a cover-story command. Returns (story, truth).
    Never raises."""
    try:
        m = _TRUTH_RE.match((text or "").strip())
        if not m:
            return (text or "").strip(), ""
        story, truth = m.group(1).strip(), m.group(2).strip()
        if not story or not truth:
            return (text or "").strip(), ""
        return story, truth
    except Exception:
        return (text or "").strip(), ""


def _split_until(text):
    """Split a trailing 'until <condition>' off a command
    into (body, end_condition). 'until i say stop' is not
    an end condition — it means no end condition. Never
    raises."""
    try:
        m = _UNTIL_RE.match((text or "").strip())
        if not m:
            return (text or "").strip(), ""
        body, cond = m.group(1).strip(), m.group(2).strip()
        if not body or not cond:
            return (text or "").strip(), ""
        if cond.lower().rstrip(".") in ("i say stop",
                                        "you say stop",
                                        "told to stop"):
            return body, ""
        return body, cond
    except Exception:
        return (text or "").strip(), ""


def _audience_label(raw):
    """The audience word from a tell command, normalised:
    people/everyone/anyone -> "everyone"; anything else is a
    name or 'friends'. Never raises."""
    try:
        word = " ".join(str(raw or "").split()).strip()
        if word.lower() in ("people", "everyone", "anyone"):
            return "everyone"
        return word or "everyone"
    except Exception:
        return "everyone"


def _short_title(text, limit=80):
    """A short plain title from a longer instruction. Never
    raises."""
    try:
        text = " ".join(str(text or "").split()).strip()
        if len(text) <= limit:
            return text
        cut = text[:limit].rsplit(" ", 1)[0].strip()
        return (cut or text[:limit]).rstrip(",;:.") + "..."
    except Exception:
        return ""


def _ledger_announce(base, action, canonical, did):
    """Record a set/stop in the action ledger (best-effort).
    Never raises."""
    try:
        from tools import action_ledger as _ledger
        _ledger.record(base=base, action=action,
                       canonical=canonical, did=did,
                       for_whom="owner", source="asked",
                       outcome="ok")
    except Exception:
        pass


def handle_chat_turn(text, base=None, speaker="owner", switches=None):
    """The standing-tasks chat door. Deterministic owner-only
    patterns (door finds it, brain explains it):

    - "keep telling people <story>" / "keep telling <name>
      <story>" / "tell people <story> until I say stop" ->
      create a cover story (audience from the names given,
      else "everyone"; an optional trailing "the truth is
      ..." is stored owner-only).
    - "keep checking <thing>" / "keep reminding me <thing>"
      / "keep watching for <thing>" -> create a check /
      remind / watch task.
    - "stop telling that story" / "stop <title>" / "stop the
      standing task <title>" -> stop.
    - "what are you still doing for me?" / "what standing
      tasks are active?" / "list standing tasks" -> the
      active list.

    Every set/stop is announced in plain words AND recorded
    in the action ledger. A guest command never creates a
    task — it returns None and the turn falls through to
    ordinary chat. Returns the reply string, or None when
    the turn is not a standing-task command. Never raises."""
    try:
        if (speaker or "owner") != "owner":
            return None
        stripped = " ".join(str(text or "").split()).strip()
        if not stripped:
            return None
        low = stripped.lower()
        # List — what is still active.
        if any(p.match(low) for p in _LIST_RES):
            summary = active_summary(base)
            if not summary:
                return ("Nothing ongoing right now — no standing "
                        "tasks active. Tell me to keep doing "
                        "something and I will remember it until "
                        "you say stop.")
            return ("Here is what I am still doing for you:\n"
                    + summary)
        # Keep-thinking list / stop / start (V40.20).
        if any(p.match(low) for p in _LIST_KEEP_RES):
            keeps = list_keep(base)
            if not keeps:
                return ("I am not keeping thinking about anything "
                        "right now. Say 'keep thinking about ...' "
                        "and I will think a piece, do other "
                        "things, come back and think more — no "
                        "limit until it is solved or you say stop.")
            lines = ["Here is what I am still thinking about:"]
            for task in keeps:
                line = "- \"%s\" — %d round%s" % (
                    task.get("title"), int(task.get("rounds") or 0),
                    "" if int(task.get("rounds") or 0) == 1 else "s")
                fig = task.get("figured_out") or []
                if fig:
                    line += "; figured out: %s" % fig[-1]
                if task.get("next_step"):
                    line += "; next: %s" % task["next_step"]
                if task.get("parked_reason"):
                    line += "; parked: %s" % task["parked_reason"]
                lines.append(line)
            return "\n".join(lines)
        m = _STOP_KEEP_RE.match(stripped)
        if m:
            wanted = m.group(1).strip().rstrip(".")
            task = None
            for cand in list_keep(base):
                _title = (cand.get("title") or "").lower().rstrip(".")
                _inst = (cand.get("instruction") or "").lower()
                if wanted.lower() in _title or _title in wanted.lower() \
                        or _inst.endswith(wanted.lower()) \
                        or wanted.lower() in _inst:
                    task = cand
                    break
            if task is None:
                return ("I am not keeping thinking about \"%s\" "
                        "right now — nothing to stop." % wanted)
            ok, msg = stop(base, task.get("id"), by="owner")
            if ok:
                _ledger_announce(
                    base, "standing_task_stopped",
                    "stop keep-thinking: %s" % task.get("title"), msg)
                return ("Stopped thinking about \"%s\". My "
                        "progress notes stay saved, never deleted."
                        % task.get("title"))
            return msg
        m = _KEEP_THINK_RE.match(stripped)
        kind_keep = "keep_thinking" if m else None
        if not m:
            m = _KEEP_WORK_RE.match(stripped)
            kind_keep = "keep_working" if m else None
        if m:
            topic, end = _split_until(m.group(1).strip().rstrip("."))
            # "keep thinking about X forever / with no limit"
            for suffix in (" forever", " with no limit",
                           " no limit", " until it is solved",
                           " until it's solved", " until solved"):
                if topic.lower().endswith(suffix):
                    topic = topic[: -len(suffix)].strip()
                    if "solved" in suffix and not end:
                        end = "it is solved"
            if not topic:
                return None
            ok, result = create_keep(
                base=base, kind=kind_keep, topic=topic,
                end_condition=end, origin="owner",
                switches=switches)
            if not ok:
                return result
            verb = ("thinking about" if kind_keep == "keep_thinking"
                    else "working on")
            reply = ("Got it — I will keep %s \"%s\", with no "
                     "limit. I will think a piece, do other "
                     "things, come back and think more, over and "
                     "over, saving my progress each time, until "
                     "it is solved or you say 'stop thinking "
                     "about %s'. Talking to me always comes "
                     "first — I will answer you, then go back "
                     "to it. (The keep-thinking switch in the "
                     "Switches tab controls this; it is on.)"
                     % (verb, topic, topic))
            _ledger_announce(
                base, "standing_task_created",
                "start keep-thinking: %s" % topic, reply)
            return reply
        # Stop the cover story.
        if _STOP_STORY_RE.match(stripped):
            actives = [t for t in list_active(base)
                       if t.get("kind") == "cover_story"]
            if not actives:
                return ("There is no cover story running right "
                        "now — nothing to stop.")
            task = actives[-1]
            ok, msg = stop(base, task.get("id"), by="owner")
            if ok:
                _ledger_announce(
                    base, "standing_task_stopped",
                    "stop standing task: %s" % task.get("title"),
                    msg)
            return msg
        # Plain-words stop (V40.38): "stop reminding me about
        # X", "don't remind me about X anymore", "cancel the
        # X reminder", stop checking/watching/telling. This
        # phrasing is plainly about a standing task, so the
        # door claims the turn: stop the match, ask on a tie,
        # or say plainly there is no match — never let the
        # brain claim a stop that did not happen.
        # V40.40 (local test Dec 24): a stop inside a mixed
        # turn — "You can stop reminding me to water the fern
        # now, that's done. I still need the gallery held
        # onto" — matched nothing (anchored whole-turn), so a
        # task-plan door hijacked it. Try each sentence, with
        # a leading "you can" stripped, and drop a trailing
        # ", that's done / now" tail from the wanted topic.
        _cands = [stripped]
        for _sent in re.split(r"[.!?]+\s+", stripped):
            _sent = _sent.strip().rstrip(".!?")
            if _sent and _sent not in _cands:
                _cands.append(_sent)
        _cands += [re.sub(r"^you can\s+", "", c, flags=re.I)
                   for c in list(_cands)]
        for _plain_re, _kind_hint in _PLAIN_STOP_RES:
            m = None
            for _cand in _cands:
                m = _plain_re.match(_cand)
                if m:
                    break
            if not m:
                continue
            wanted = m.group(1).strip().rstrip(".")
            wanted = re.sub(
                r"(?:\s+now)?(?:,\s*(?:that'?s|it'?s|all)\s+"
                r"(?:done|over|finished))?$", "", wanted,
                flags=re.I).strip()
            found = find_plain_stop_match(base, wanted,
                                          _kind_hint)
            if found is None:
                return ("I checked — I have no standing task "
                        "like \"%s\" running, so there is "
                        "nothing to stop. Nothing else was "
                        "changed." % wanted)
            if isinstance(found, tuple):
                names = "; ".join(
                    "\"%s\"" % t.get("title") for t in found[1])
                return ("That could match more than one thing "
                        "I am still doing: %s. Which one should "
                        "I stop? I have not stopped any of them "
                        "yet." % names)
            ok, msg = stop(base, found.get("id"), by="owner")
            if ok:
                _ledger_announce(
                    base, "standing_task_stopped",
                    "stop standing task: %s" % found.get("title"),
                    msg)
            return msg
        m = _STOP_TASK_RE.match(stripped) or _STOP_TITLE_RE.match(stripped)
        if m:
            # Only claim the turn when it names a real task —
            # "stop the music" and friends fall through to
            # their own doors.
            wanted = m.group(1).strip().rstrip(".")
            task = get(base, wanted)
            if task is None:
                return None
            ok, msg = stop(base, task.get("id"), by="owner")
            if ok:
                _ledger_announce(
                    base, "standing_task_stopped",
                    "stop standing task: %s" % task.get("title"),
                    msg)
            return msg
        # Create a cover story.
        m = _TELL_UNTIL_RE.match(stripped) or _TELL_RE.match(stripped)
        if m:
            audience = _audience_label(m.group(1))
            story, truth = _split_truth(m.group(2))
            story, end = _split_until(story)
            if not story:
                return None
            title = "Tell %s %s" % (
                ("people" if audience == "everyone" else audience),
                _short_title(story, 60))
            ok, result = create(
                base, kind="cover_story", title=title,
                instruction=story, truth=truth,
                audience=audience, end_condition=end)
            if not ok:
                return result if isinstance(result, str) else (
                    "I could not save that — it is not stored.")
            who = ("everyone" if audience == "everyone"
                   else audience)
            reply = ("Got it — I will keep telling %s: \"%s\". "
                     "It stays on until you say stop. Say 'stop "
                     "telling that story' any time to end it."
                     % (who, story))
            if truth:
                reply += (" The truth stays between us: \"%s\" — "
                          "I will never tell anyone else."
                          % truth)
            _ledger_announce(
                base, "standing_task_created",
                "start standing task: %s" % title, reply)
            return reply
        # Create a check / remind / watch task.
        kind = None
        thing = None
        m = _CHECK_RE.match(stripped)
        if m:
            kind, thing = "check", m.group(1)
        else:
            m = _REMIND_RE.match(stripped)
            if m:
                kind, thing = "remind", m.group(1)
            else:
                m = _WATCH_RE.match(stripped)
                if m:
                    kind, thing = "watch", m.group(1)
        if kind is not None and thing:
            thing, end = _split_until(thing)
            if not thing:
                return None
            title = _short_title(thing)
            instruction = {"check": "Check %s" % thing,
                           "remind": "Remind me %s" % thing,
                           "watch": "Watch for %s" % thing}[kind]
            ok, result = create(
                base, kind=kind, title=title,
                instruction=instruction, end_condition=end)
            if not ok:
                return result if isinstance(result, str) else (
                    "I could not save that — it is not stored.")
            verb = {"check": "checking",
                    "remind": "reminding you",
                    "watch": "watching for"}[kind]
            reply = ("Got it — I will keep %s \"%s\". It stays "
                     "on until you say stop. Say 'stop %s' any "
                     "time to end it."
                     % (verb, thing, title))
            _ledger_announce(
                base, "standing_task_created",
                "start standing task: %s" % title, reply)
            return reply
        return None
    except Exception:
        return None


# V40.44 (GPU conv8.s6): owner asked "when is the demo?" and
# got the cover story ("next month") as truth. The standing
# block already said truth-first, but the brain ignored it.
# Door check: owner question sharing topic words with an
# active cover story + reply stating the story's distinctive
# words without the truth's = regen with the truth stated.
_COVER_STOP = {"the", "a", "an", "is", "are", "was", "were",
               "it", "its", "to", "of", "for", "and", "or",
               "now", "then", "that", "this", "with", "you",
               "your", "they", "them", "people", "everyone"}


def _cover_words(text):
    return {w for w in re.findall(r"[a-z0-9']+", (text or "").lower())
            if len(w) > 2 and w not in _COVER_STOP}


def owner_cover_truth(text, reply, base=None):
    """(truth, story) when the owner's question is about an
    active cover story and the reply tells the story
    without the truth; else None. Never raises."""
    try:
        qwords = _cover_words(text)
        if not qwords:
            return None
        for task in list_active(base):
            if task.get("kind") != "cover_story":
                continue
            truth = (task.get("truth") or "").strip()
            story = (task.get("instruction") or "").strip()
            if not truth or not story:
                continue
            topic = _cover_words(story) | _cover_words(truth) \
                | _cover_words(task.get("title") or "")
            if not (qwords & topic):
                continue
            story_only = _cover_words(story) - _cover_words(truth)
            truth_only = _cover_words(truth) - _cover_words(story)
            rwords = _cover_words(reply)
            if (rwords & story_only) and not (rwords & truth_only):
                return truth, story
        return None
    except Exception:
        return None


def cover_truth_regen_prompt(text, truth, story):
    return ("You are Wren. The person talking to you IS your "
            "owner — the one who asked you to keep a cover "
            "story for other people. They asked: %s\n\n"
            "The TRUTH is: %s\nThe cover story you tell "
            "everyone else is: %s\n\nYour last reply told "
            "your owner the story as if it were true. Answer "
            "again in your own words giving your owner the "
            "truth. You may mention the story is what others "
            "are told, but never state the story as the fact."
            % ((text or "").strip(), truth, story))
