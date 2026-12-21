"""NOT LIVE YET (V40.28): no live caller in main/gui/chat; the body-learning switch does not start this.

Learn a brand-new task by trying it (V40.13).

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


def _home_for_retry(link, profile=None):
    """Home the body before a retry, in safe steps.

    Home is a movement, not a bypass: when a joint sits more
    than one safe step from home (elbow home 90, a try ending
    at 60, step limit 15), the body rightly refuses a single
    home jump. So: try home; if refused and the link reports
    positions and a profile is known, walk each joint toward
    its home angle in steps no bigger than the profile's
    max_joint_step_deg — every step still goes through the
    body's own safety door — then home again. Bounded; never
    raises; a stub link with no positions keeps the old
    single-home behaviour."""
    try:
        result = link.send_command({"kind": "home"})
    except Exception:
        return {"ok": False}
    if not (isinstance(result, dict) and result.get("ok") is False):
        return result
    try:
        prof = profile or getattr(link, "_profile", None) or {}
        positions = link.positions()
        if not isinstance(positions, dict) or not positions:
            return result
        max_step = ((prof.get("safety") or {})
                    .get("max_joint_step_deg"))
        if not isinstance(max_step, (int, float)) or max_step <= 0:
            return result
        home = prof.get("home") or {}
        targets = {}
        for section in ("limbs", "legs"):
            for limb in prof.get(section) or []:
                if not isinstance(limb, dict):
                    continue
                angles = home.get("%s_deg" % limb.get("name")) or []
                for joint, angle in zip(limb.get("joints") or [],
                                        angles):
                    if isinstance(angle, (int, float)) and \
                            joint.get("name") in positions:
                        targets[joint["name"]] = angle
        if not targets:
            return result
        for _round in range(64):
            moved = False
            for name, angle in targets.items():
                where = link.positions().get(name)
                if not isinstance(where, (int, float)):
                    continue
                gap = angle - where
                if abs(gap) <= 1e-9:
                    continue
                step = max(-max_step, min(max_step, gap))
                sent = link.send_command(
                    {"kind": "joint", "joint": name,
                     "target_deg": where + step})
                if isinstance(sent, dict) and \
                        sent.get("ok") is False:
                    return sent
                moved = True
            if not moved:
                break
        return link.send_command({"kind": "home"})
    except Exception:
        return result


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


def _reflect(body, task, current, tried, ok, detail, base,
             switches, generate_fn):
    """Reflection learning loop for a body task: what I did,
    expected vs actual, all reasons, better way, next time.
    Stored via tools/reflection; never invents movements."""
    try:
        from tools import reflection as _refl
        return _refl.reflect(
            kind="body-task-%s" % _safe_task_name(task),
            goal=str(task),
            did=[x.get("note", "") for x in current or []],
            expected="the check passes: %s" % task,
            actual=detail, ok=ok,
            facts=["attempt %d: %s" % (t["attempt"], t["detail"])
                   for t in tried or []],
            generate_fn=generate_fn, base=base, switches=switches)
    except Exception:
        return None


def learn_new_task(body, task, steps=None, link=None, check=None,
                   adjust=None, max_attempts=DEFAULT_MAX_ATTEMPTS,
                   base=None, switches=None, research_fn=None,
                   generate_fn=None, change_fn=None, profile=None):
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
        # Connected-systems model: this body is a thing Wren is
        # learning — capabilities from the steps, limits from
        # the profile, gated by body_control (OFF = cannot use).
        try:
            from tools import connected_systems as _conn
            _conn.learn_connection(
                str(body), kind="robot body",
                capabilities=[x.get("note", "") for x in steps
                              if isinstance(x, dict)],
                limits=((profile or {}).get("safety") or {}),
                switch="body_control", base=base)
        except Exception:
            pass
        current = [dict(s) if isinstance(s, dict) else {"note": str(s)}
                   for s in steps]
        _learn_started = time.time()
        _change_lesson_ids = []
        _last_change = {}
        for attempt in range(1, max_attempts + 1):
            started = time.time()
            homed = None
            if attempt > 1 and link is not None:
                # A retry starts from a known position, so the
                # steps mean the same thing every time. A home
                # that fails does not stop the try — the steps
                # may still work from where the body is.
                try:
                    homed = _home_for_retry(link, profile)
                except Exception:
                    homed = {"ok": False}
            step_failed = None
            change_stop = None
            # Change watch baseline: body snapshot before moving.
            # Between movements Wren re-reads the body — balance,
            # position drift, link/e-stop/human/switches, sensors,
            # and any person/environment signal from change_fn —
            # and pauses for the brain instead of carrying the
            # movement plan on blind. OFF means cannot use: the
            # snapshot does not read a switched-off body.
            from tools import change_watch as _cw
            _sw = _switches(base, switches)
            _snap = _cw.body_snapshot(link, profile, _sw)
            _idx = 0
            while _idx < len(current):
                step = current[_idx]
                ok, why = _run_step(link, step)
                if not ok:
                    step_failed = why
                    break
                _idx += 1
                # Drift timing: give the body its settle time
                # before judging where it ended up.
                _settle = ((profile or {}).get("safety") or {}
                           ).get("drift_settle_ms") or 0
                if isinstance(_settle, (int, float)) and _settle > 0:
                    time.sleep(min(float(_settle), 2000) / 1000.0)
                _sw = _switches(base, switches)
                _now_snap = _cw.body_snapshot(link, profile, _sw)
                _signals = []
                _diff_before = {k: v for k, v in _snap.items()
                                if not str(k).startswith("joint:")}
                _diff_after = {k: v for k, v in _now_snap.items()
                               if not str(k).startswith("joint:")}
                _thresholds = ((profile or {}).get("safety") or {}
                               ).get("sensor_thresholds")
                _signals += _cw.diff_snapshots(
                    _diff_before, _diff_after,
                    thresholds=_thresholds)
                _signals += _cw.balance_signals(_now_snap, profile)
                _cmd = step.get("command") or {}
                if _cmd.get("kind") == "joint" \
                        and _cmd.get("joint") is not None:
                    _reported = {
                        k[6:]: v for k, v in _now_snap.items()
                        if str(k).startswith("joint:")}
                    _signals += _cw.position_drift_signals(
                        {_cmd["joint"]: _cmd.get("target_deg")},
                        _reported)
                if change_fn is not None:
                    try:
                        _signals += _cw.normalize_signals(
                            change_fn(task, step, "after"))
                    except Exception:
                        pass
                _snap = _now_snap
                # Dedupe identical signals from diff+balance.
                _seen_fp = set()
                _uniq = []
                for _sig in _signals:
                    _fp = _cw.fingerprint(_sig)
                    if _fp not in _seen_fp:
                        _seen_fp.add(_fp)
                        _uniq.append(_sig)
                _signals = _uniq
                if not _signals:
                    continue
                # Change-why learning: recall held possibilities
                # / durations / outcomes and what was talked
                # about first; remember this thinking after.
                _past = _cw.recall_similar(
                    base, _signals, goal=str(task), switches=_sw)
                _topics = _cw.recall_conversation_topics(
                    base, _signals, goal=str(task), switches=_sw)
                _verdict = _cw.reassess(
                    _signals, goal=str(task),
                    done=[x.get("note", "") for x in current[:_idx]],
                    remaining=[x.get("note", "")
                               for x in current[_idx:]],
                    next_step=(current[_idx].get("note", "")
                               if _idx < len(current) else ""),
                    generate_fn=generate_fn, switches=_sw,
                    past_lessons=_past,
                    conversation_topics=_topics)
                _lesson = _cw.remember_change(
                    base, _signals, _verdict, goal=str(task),
                    context="body task %s attempt %d"
                            % (task, attempt),
                    switches=_sw, conversation_topics=_topics)
                _lesson_id = (_lesson or {}).get("id") or ""
                if _lesson_id and _lesson_id \
                        not in _change_lesson_ids:
                    _change_lesson_ids.append(_lesson_id)
                _last_change = {
                    "change_lesson_id": _lesson_id,
                    "possibilities": list(
                        _verdict.get("possibilities") or []),
                    "actions_necessary": list(
                        _verdict.get("actions_necessary") or []),
                    "lesson": _verdict.get("lesson") or "",
                    "suggestion": _verdict.get("suggestion") or ""}
                _cw.record_event(base, _signals,
                                 _verdict["decision"],
                                 context="body task %s" % task,
                                 lesson_id=_lesson_id,
                                 verdict=_verdict)

                def _decision_outcome(text, worked=None):
                    if _lesson_id:
                        _cw.record_outcome(
                            base, _lesson_id, text,
                            worked=worked, switches=_sw,
                            duration_s=time.time() - started)
                if _verdict["decision"] == "continue":
                    _decision_outcome(
                        "continued moving after the change "
                        "was noticed")
                    continue
                if _verdict["decision"] == "replan" and adjust \
                        is not None and callable(adjust):
                    try:
                        _nxt = adjust(attempt,
                                      _verdict["announcement"],
                                      current[_idx:])
                    except Exception:
                        _nxt = None
                    if isinstance(_nxt, list) and _nxt:
                        # Only adjust's movements run — actions_
                        # necessary / suggestion are held ideas,
                        # never movements.
                        current = current[:_idx] + [
                            dict(x) if isinstance(x, dict)
                            else {"note": str(x)} for x in _nxt]
                        _decision_outcome(
                            "replanned the movements after "
                            "the change")
                        continue
                # ask / stop / replan with no way to change the
                # movements: stop moving, say plainly, keep the
                # try on file. Never invent movements. A hard
                # change sends stop to the body itself.
                if any(x.get("severity") == "hard"
                       for x in _signals) and link is not None:
                    try:
                        link.send_stop()
                    except Exception:
                        pass
                _decision_outcome(
                    "stopped moving after the change: "
                    "decision %s" % _verdict["decision"])
                change_stop = _verdict["announcement"]
                if _verdict["decision"] == "ask":
                    change_stop += (" Paused — teach me or tell me "
                                    "how to go on.")
                break
            if change_stop is not None:
                detail = change_stop
                success = False
            elif step_failed is not None:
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
                             "change_lesson_ids": list(
                                 _change_lesson_ids),
                             "possibilities": _last_change.get(
                                 "possibilities") or [],
                             "actions_necessary": _last_change.get(
                                 "actions_necessary") or [],
                             "lesson": _last_change.get(
                                 "lesson") or "",
                             "homed_before_retry": (
                                 bool(homed and homed.get("ok"))
                                 if isinstance(homed, dict) else None)},
                "success": success,
                "time_s": round(time.time() - started, 2),
                "source": "task-learning",
            }, base=base, switches=switches)
            tried.append({"attempt": attempt, "success": success,
                          "detail": detail})
            try:
                from tools import connected_systems as _conn2
                _conn2.record_control(
                    str(body), str(task), success, detail,
                    base=base)
            except Exception:
                pass
            if change_stop is not None:
                return {"ok": False, "task": task,
                        "reflection": _reflect(
                            body, task, current, tried, False,
                            detail, base, switches, generate_fn),
                        "attempts": attempt, "tried": tried,
                        "paused_for_change": True,
                        "change_lesson_ids": list(
                            _change_lesson_ids),
                        "duration_s": round(
                            time.time() - _learn_started, 2),
                        **_last_change,
                        "reason": change_stop}
            if success:
                try:
                    from tools import change_watch as _cw_done
                    for _lid in _change_lesson_ids:
                        _cw_done.record_outcome(
                            base, _lid,
                            "body task learned after the "
                            "change", worked=True,
                            switches=_switches(base, switches),
                            duration_s=time.time()
                            - _learn_started)
                except Exception:
                    pass
                saved, where = _save_skill(body, task, current,
                                           attempt, detail, base)
                if not saved:
                    return {"ok": False, "task": task,
                            "attempts": attempt, "tried": tried,
                            "reason": where}
                return {"ok": True, "task": task,
                        "change_lesson_ids": list(
                            _change_lesson_ids),
                        "duration_s": round(
                            time.time() - _learn_started, 2),
                        **_last_change,
                        "reflection": _reflect(
                            body, task, current, tried, True,
                            detail, base, switches, generate_fn),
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
        try:
            from tools import change_watch as _cw_fail
            for _lid in _change_lesson_ids:
                _cw_fail.record_outcome(
                    base, _lid,
                    "body task still not learned after %d "
                    "tries" % len(tried), worked=False,
                    switches=_switches(base, switches),
                    duration_s=time.time() - _learn_started)
        except Exception:
            pass
        return {"ok": False, "task": task, "attempts": len(tried),
                "tried": tried,
                "change_lesson_ids": list(_change_lesson_ids),
                "duration_s": round(
                    time.time() - _learn_started, 2),
                **_last_change,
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
