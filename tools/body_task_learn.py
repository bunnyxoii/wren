"""Learn a brand-new task by trying it (V40.13).

Bunny's order, Dec 9 2026: when Wren meets a task it has never
done — say, picking up a glass and putting it in the
dishwasher — it should be able to learn it: look up how people
do it, act it out, check whether it worked, and try again
until it gets it right, then remember the working way.

The loop, in order:
  1. GATE: ``body_learning`` ON, ``body_control`` ON, and a
     human present and watching. Learning never runs while
     Bunny is asleep, away, or not watching — the same gate
     as ``tools/body_learn.py``.
  2. HOW-TO: the steps come from research (the web, trusted
     sources — the brain turns what it finds into movements)
     or from the owner teaching it. If there are no steps and
     research finds nothing, it says so plainly and asks to
     be taught — it never invents steps.
  3. TRY: each step is sent to the body. Learning caps apply
     (half speed/force) through the body's own limits.
  4. CHECK: after the steps, Wren senses whether the task is
     done right. The check is the task's own test — for a
     glass in the dishwasher, the cup stands straight up,
     does not move, and is in a secure spot. The check is
     supplied by the caller: in real use the brain reads the
     camera and the senses; in tests a scripted check. Without
     a check there is no learning — it refuses plainly.
  5. RETRY: when the check fails, the approach changes
     (``adjust``) and it tries again, up to ``max_attempts``.
     A retry starts from a known position — the body is
     homed first, so the steps mean the same thing every
     time. Every attempt is logged as an episode — what was
     tried, what happened, whether it worked — so the tries
     are the training data.
  6. REMEMBER: when the check passes, the working steps are
     saved as a learned skill under
     ``self/body/<name>/learned/skills/<task>/``, with a
     scorecard (from the episodes) and a plain-words note,
     so Wren can do it again — and so the backup carries it.

Safety: learning caps, the human-present gate, the
``body_learning`` switch, and the body's own limits
(``enforce_limits``) apply to every attempt. A failed run is
never saved as a learned skill. A step the body refuses is
logged and ends that attempt — it never forces a movement.

Stdlib only. Never raises: a bad step, a refused command, or
a corrupt store returns an ``ok: False`` dict with a plain
reason.
"""

import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent

try:
    from tools import body_learn as learnmod
except Exception:  # body_learn not landed yet — no learning at all
    learnmod = None

try:
    from tools import body_safety as safetymod
except Exception:
    safetymod = None

try:
    from tools import research as researchmod
except Exception:
    researchmod = None

# How many times a new task is tried before Wren says it could
# not get it right yet (and keeps the tries on file).
DEFAULT_MAX_ATTEMPTS = 5


def _switches(base=None, switches=None):
    """Current switches as a dict; a missing or unreadable file
    reads as {} — same shape as body_learn."""
    if isinstance(switches, dict):
        return switches
    try:
        import json
        path = (Path(base) if base else BASE) / "self" / "switches.json"
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _learning_allowed(body, base=None, switches=None):
    """The gates for learning a new task: ``body_learning`` ON,
    ``body_control`` ON (the body must be attachable at all),
    and a human present and watching. Returns (allowed, reason).
    Mirrors ``body_learn._learning_allowed``."""
    sw = _switches(base, switches)
    if not sw.get("body_learning"):
        return False, "body_learning is OFF — learning is not allowed"
    if not sw.get("body_control"):
        return False, ("body_control is OFF — learning needs control; "
                       "the body cannot be attached or moved")
    present = True
    if safetymod is not None:
        try:
            present = bool(safetymod.human_present_gate())
        except Exception:
            present = False
    if not present:
        return False, ("no human present and watching — learning "
                       "never runs while Bunny is asleep, away, or "
                       "not watching")
    return True, ""


def _safe_task_name(task):
    """A task name safe for a folder: letters, digits, - _ and
    spaces (spaces become _)."""
    safe = "".join(c for c in str(task or "").strip()
                   if c.isalnum() or c in ("-", "_", " "))
    return safe.strip().replace(" ", "_") or "task"


def _research_steps(task, research_fn=None):
    """How-to steps for a task, from research. Returns a list of
    steps (each a dict with a ``note`` and a ``command`` that may
    be None — the brain turns what research finds into
    movements), or [] when research finds nothing. Never
    invents steps: no results means no steps."""
    fn = research_fn
    if fn is None:
        if researchmod is None:
            return []
        def fn(query):
            try:
                return researchmod.search(query)
            except Exception:
                return {"ok": False, "results": []}
    try:
        res = fn("how to %s" % task)
    except Exception:
        return []
    if not isinstance(res, dict) or not res.get("ok"):
        return []
    steps = []
    for hit in res.get("results") or []:
        if not isinstance(hit, dict):
            continue
        note = (hit.get("snippet") or hit.get("title") or "").strip()
        if note:
            steps.append({"note": note, "command": None})
        if len(steps) >= 8:
            break
    return steps


def _run_step(link, step):
    """Send one step's command to the body. Returns (ok, reason):
    ok is False when there is no command, no link, or the body
    refuses it. Never raises."""
    command = step.get("command") if isinstance(step, dict) else None
    if not isinstance(command, dict) or not command:
        return False, "that step has no movement to send"
    if link is None:
        return False, "no body attached — nothing to move"
    try:
        result = link.send_command(command)
    except Exception as exc:
        return False, "the body refused that movement (%s)" % exc
    if isinstance(result, dict) and result.get("ok") is False:
        return False, str(result.get("message") or result.get("reason")
                          or "the body refused that movement")
    return True, ""


def _save_skill(body, task, steps, attempts, detail, base=None):
    """Save the working steps as a learned skill under
    ``learned/skills/<task>/skill.json``, with a plain-words
    note. Returns (ok, path_or_reason)."""
    if learnmod is None:
        return False, "body learning is not available"
    try:
        folder = (learnmod._learned_dir(body, base) / "skills"
                  / _safe_task_name(task))
        folder.mkdir(parents=True, exist_ok=True)
        data = {
            "name": str(task).strip(),
            "source": "task-learning",
            "status": "learned",
            "steps": steps,
            "attempts": attempts,
            "check": detail,
            "learned_at": time.time(),
        }
        path = folder / "skill.json"
        import json
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False)
                        + "\n", encoding="utf-8")
        learnmod.add_plain_words_note(
            body, ("I learned how to %s: %s"
                   % (task, detail)), base=base)
        return True, str(path)
    except Exception as exc:
        return False, "could not save the skill (%s)" % exc


def learn_new_task(body, task, steps=None, link=None, check=None,
                   adjust=None, max_attempts=DEFAULT_MAX_ATTEMPTS,
                   base=None, switches=None, research_fn=None):
    """Learn a brand-new task by trying it.

    ``task`` is the name (\"put a glass in the dishwasher\").
    ``steps`` is the how-to — a list of {\"note\": ..., \"command\":
    {...}} — from research (the brain turns what it finds into
    movements) or from the owner teaching it. When ``steps`` is
    None, research is tried; when research finds nothing, it
    refuses plainly and asks to be taught. ``link`` is the body
    link (``BodyLink`` / ``FakeBodyLink``). ``check`` is the
    task's own test — a callable returning {\"ok\": bool,
    \"detail\": str} — and is required: without a way to tell
    whether it worked, there is no learning. ``adjust`` is how
    the approach changes after a failed try — a callable
    (attempt, detail, steps) returning new steps, or None to
    stop; when it is not given, the same steps are tried again.

    Returns {\"ok\", \"task\", \"attempts\", \"tried\", ...}: ok means
    the check passed and the skill was saved; otherwise the
    reason names what stopped it, and ``tried`` lists every
    attempt (each with its detail) so it can be resumed or
    taught later. Never raises."""
    try:
        if not (task or "").strip():
            return {"ok": False, "task": task, "attempts": 0,
                    "tried": [], "reason": "a task needs a name"}
        if learnmod is None:
            return {"ok": False, "task": task, "attempts": 0,
                    "tried": [],
                    "reason": "body learning is not available"}
        allowed, reason = _learning_allowed(body, base, switches)
        if not allowed:
            return {"ok": False, "task": task, "attempts": 0,
                    "tried": [], "reason": reason}
        if check is None or not callable(check):
            return {"ok": False, "task": task, "attempts": 0,
                    "tried": [],
                    "reason": ("I need a way to tell whether it "
                               "worked — a check for this task — "
                               "before I can learn it")}
        if steps is None:
            steps = _research_steps(task, research_fn)
        if not isinstance(steps, list) or not steps:
            return {"ok": False, "task": task, "attempts": 0,
                    "tried": [],
                    "reason": ("I could not look up how to do that, "
                               "and I have no steps — teach me the "
                               "steps and I will learn it")}
        if not any(isinstance(s, dict)
                   and isinstance(s.get("command"), dict)
                   and s.get("command") for s in steps):
            return {"ok": False, "task": task, "attempts": 0,
                    "tried": [],
                    "reason": ("I found how people do it, but the "
                               "steps still need to be turned into "
                               "movements — teach me the movements, "
                               "or let the brain work them out")}
        try:
            max_attempts = max(1, int(max_attempts))
        except Exception:
            max_attempts = DEFAULT_MAX_ATTEMPTS
        tried = []
        current = [dict(s) if isinstance(s, dict) else {"note": str(s)}
                   for s in steps]
        for attempt in range(1, max_attempts + 1):
            started = time.time()
            homed = None
            if attempt > 1 and link is not None:
                # A retry starts from a known position, so the
                # steps mean the same thing every time. A home
                # that fails does not stop the try — the steps
                # may still work from where the body is.
                try:
                    homed = link.send_command({"kind": "home"})
                except Exception:
                    homed = {"ok": False}
            step_failed = None
            for step in current:
                ok, why = _run_step(link, step)
                if not ok:
                    step_failed = why
                    break
            if step_failed is not None:
                detail = step_failed
                success = False
            else:
                try:
                    result = check()
                except Exception as exc:
                    result = {"ok": False,
                              "detail": "the check failed (%s)" % exc}
                if not isinstance(result, dict):
                    result = {"ok": bool(result), "detail": ""}
                success = bool(result.get("ok"))
                detail = str(result.get("detail") or
                             ("it worked" if success
                              else "it did not work"))
            learnmod.record_episode(body, {
                "skill": str(task).strip(),
                "command": {"steps": [s.get("note", "")
                                      for s in current]},
                "observed": {"detail": detail,
                             "homed_before_retry": (
                                 bool(homed and homed.get("ok"))
                                 if isinstance(homed, dict) else None)},
                "success": success,
                "time_s": round(time.time() - started, 2),
                "source": "task-learning",
            }, base=base, switches=switches)
            tried.append({"attempt": attempt, "success": success,
                          "detail": detail})
            if success:
                saved, where = _save_skill(body, task, current,
                                           attempt, detail, base)
                if not saved:
                    return {"ok": False, "task": task,
                            "attempts": attempt, "tried": tried,
                            "reason": where}
                return {"ok": True, "task": task,
                        "attempts": attempt, "tried": tried,
                        "skill": _safe_task_name(task),
                        "path": where,
                        "message": ("I learned how to %s — it took "
                                    "%d %s. %s"
                                    % (task, attempt,
                                       "try" if attempt == 1 else "tries",
                                       detail))}
            if attempt >= max_attempts:
                break
            if adjust is not None and callable(adjust):
                try:
                    nxt = adjust(attempt, detail, current)
                except Exception:
                    nxt = None
                if nxt is None:
                    break
                if isinstance(nxt, list) and nxt:
                    current = [dict(s) if isinstance(s, dict)
                               else {"note": str(s)} for s in nxt]
        return {"ok": False, "task": task, "attempts": len(tried),
                "tried": tried,
                "reason": ("I tried %d %s and still could not get it "
                           "right — last: %s. The tries are on file, "
                           "so teach me what to change and I will "
                           "try again."
                           % (len(tried),
                              "time" if len(tried) == 1 else "times",
                              tried[-1]["detail"] if tried else ""))}
    except Exception as exc:
        return {"ok": False, "task": task, "attempts": 0,
                "tried": [], "reason": "could not learn that task "
                "(%s)" % exc}


def skill_steps(body, task, base=None):
    """The working steps for a task learned this way, or [] when
    it has not been learned (or was learned another way)."""
    if learnmod is None:
        return []
    try:
        folder = (learnmod._learned_dir(body, base) / "skills"
                  / _safe_task_name(task))
        import json
        data = json.loads((folder / "skill.json").read_text(
            encoding="utf-8"))
        if not isinstance(data, dict):
            return []
        steps = data.get("steps")
        return steps if isinstance(steps, list) else []
    except Exception:
        return []


def learned_tasks(body, base=None):
    """Tasks learned by trying them (source \"task-learning\"),
    newest first, each with its scorecard. Never raises."""
    if learnmod is None:
        return []
    try:
        return [s for s in learnmod.skills(body, base)
                if s.get("source") == "task-learning"]
    except Exception:
        return []
