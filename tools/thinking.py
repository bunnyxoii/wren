"""One unified thinking system (Wren V40.7, Slice 3, item H).

ReAct loop + Mem0-style memory + hybrid retrieval, built as
ONE system on Wren's actual code, from the research report
(2026-12-06): a tight Thought -> one Action -> Observation
loop with a small validated tool set, atomic-fact memory
with ADD/UPDATE/DELETE decisions, and one hybrid retrieval
function for memory (facts + episodes + sights + files).

The loop:

- Thought (1-2 sentences, private) -> one Action (one JSON
  tool call against the narrow tool set below — never an
  invented tool) -> Observation (the truncated tool result)
  -> think again, with NO step limit (Bunny, Dec 14), until
  done, needing her yes, or truly stuck repeating itself —
  then it asks or summarises plainly.
- Executor validation: every call is schema-checked in code
  (unknown tool, missing or mistyped arg, path outside the
  allowlist), and a bad call comes back as a typed error
  Observation so the model can repair once, then the loop
  stops.
- Destructive actions (overwrite a file) are never executed
  silently: without a confirmation they return a typed
  "needs confirmation" Observation and the loop stops to ask.
  There is no delete tool and no script runner in this set at
  all — the loop cannot reach them.

Cost on a small local PC: retrieval returns the top few
only; tool results are truncated; there is no step cap;
memory extraction (tools/memory_extract.py) runs after the
reply, never in the reply path.

Stdlib only. Never raises: a loop that cannot run returns a
stopped result with a plain reason, never a crash.
"""

from __future__ import annotations

import json
import math
import re
import time
from pathlib import Path

# No step cap (Bunny, Dec 14: no caps at all). The loop ends
# when done, needing confirmation, or repeating the same
# failing call — never at a count.

# A tool result is truncated to this — the model sees the
# shape of what happened, not a whole file dumped into its
# context.
OBSERVATION_MAX_CHARS = 2000

# A thought is 1-2 sentences: long reasoning in a 1-3B model
# drifts, so a thought over this is cut, never fed back whole.
THOUGHT_MAX_CHARS = 500


# --- Tool registry -------------------------------------------------------
# The narrow tool set. Each entry: name, one-line description
# (what the brain sees), arg schema {field: (type, required)},
# whether it has side effects, whether it needs a confirmation
# before it runs, and the handler. The model never invents a
# tool: an unknown name is a typed error, not a run.

def _is_str(value):
    return isinstance(value, str)


_ARG_TYPES = {"str": _is_str}


def _schema():
    return {
        "search_memory": {
            "description": (
                "Search memory for something said or learned "
                "before — facts, past turns, and things seen on "
                "the screen or camera."),
            "args": {"query": ("str", True)},
            "side_effect": False, "destructive": False,
        },
        "read_file": {
            "description": (
                "Read a file from the computer and say what is "
                "in it. Paths are inside this tree only."),
            "args": {"path": ("str", True)},
            "side_effect": False, "destructive": False,
        },
        "list_files": {
            "description": (
                "List the files in a folder inside this tree."),
            "args": {"dir": ("str", False)},
            "side_effect": False, "destructive": False,
        },
        "write_file": {
            "description": (
                "Write text to a file, creating it or replacing "
                "what is there. Needs the owner's confirmation "
                "first — it overwrites."),
            "args": {"path": ("str", True),
                     "content": ("str", True)},
            "side_effect": True, "destructive": True,
        },
        "remember_fact": {
            "description": (
                "Remember one atomic fact for later — a name, "
                "a preference, a date, a decision."),
            "args": {"fact": ("str", True)},
            "side_effect": True, "destructive": False,
        },
        "create_task": {
            "description": (
                "Add one open task to the task list."),
            "args": {"text": ("str", True),
                     "project": ("str", False)},
            "side_effect": True, "destructive": False,
        },
        "create_calendar_event": {
            "description": (
                "Add an event to the calendar. Start (and end, "
                "when given) are ISO dates or datetimes, like "
                "2026-12-07 or 2026-12-07 14:00."),
            "args": {"summary": ("str", True),
                     "start": ("str", True),
                     "end": ("str", False),
                     "description": ("str", False)},
            "side_effect": True, "destructive": False,
        },
        "get_activity": {
            "description": (
                "What Wren is doing right now — running jobs, "
                "steps done and left, open tasks."),
            "args": {},
            "side_effect": False, "destructive": False,
        },
        "final": {
            "description": (
                "Finish: the answer, or the question to ask "
                "when something is missing or needs a yes."),
            "args": {"answer": ("str", True)},
            "side_effect": False, "destructive": False,
        },
    }


def tool_catalog():
    """The tool set as the brain sees it: name, description,
    and args, one line each. Never raises."""
    try:
        lines = []
        for name, spec in _schema().items():
            args = ", ".join(
                "%s: %s%s" % (field, kind,
                              "" if required else " (optional)")
                for field, (kind, required)
                in spec["args"].items())
            lines.append("- %s(%s): %s" % (
                name, args, spec["description"]))
        return "\n".join(lines)
    except Exception:
        return ""


# --- Path allowlist ------------------------------------------------------
# The same rules the do-channel file read uses: inside this
# tree only, never Wren's own records (self/), never hidden
# files, never secrets. A path outside the allowlist is a
# typed error, never a run.

# A preference as the brain actually phrases it in
# remember_fact: the canonical "User prefers: X over Y",
# but also the natural paraphrases the real 8B produced in
# the GPU tests ("The user prefers coffee over tea.",
# "User prefers coffee over tea." V40.23; "coffee preferred
# over tea" V40.24 think.real t01 — while t11's canonical
# "User prefers: tea over coffee" stored fine). Those stored
# as plain facts with no polarity, so get_preferences never
# saw them. Group 1 is the preferred thing, group 2 the
# dispreferred alternative, in every pattern.
_PREFER_RES = (
    re.compile(
        r"^(?:the\s+)?(?:user|owner)\s+prefers:?\s*(.+?)"
        r"(?:\s+(?:over|instead of|rather than)\s+(.+?))?"
        r"\s*[.!?]?$", re.I),
    re.compile(
        r"^(?:the\s+)?(?:user|owner)(?:'s)?\s+preference"
        r"(?:\s+is)?\s*:?\s*(?:for\s+)?(.+?)"
        r"(?:\s+(?:over|instead of|rather than)\s+(.+?))?"
        r"\s*[.!?]?$", re.I),
    re.compile(
        r"^preference\s+for\s+(.+?)"
        r"(?:\s+(?:over|instead of|rather than)\s+(.+?))?"
        r"\s*[.!?]?$", re.I),
    re.compile(
        r"^(?:i\s+)?prefer\s+(.+?)"
        r"(?:\s+(?:over|instead of|rather than)\s+(.+?))?"
        r"\s*[.!?]?$", re.I),
    # "coffee preferred over tea" / "coffee is preferred
    # to tea" — the thing itself leads, no subject.
    re.compile(
        r"^(.+?)\s+(?:is\s+)?preferred\s+"
        r"(?:over|to|instead of|rather than)\s+(.+?)"
        r"\s*[.!?]?$", re.I),
)


def _preference_pair(fact):
    """(preferred, dispreferred-or-None) when a remember_fact
    fact states a preference in any of the brain's natural
    phrasings, else None. Short noun phrases only: a long
    clause that merely contains "preferred over" is a plain
    fact, not a structured preference. Never raises."""
    try:
        text = re.sub(r"^(?:remember|note)\s*:\s*", "",
                      (fact or "").strip(), flags=re.I)
        for pattern in _PREFER_RES:
            m = pattern.match(text)
            if not m:
                continue
            preferred = (m.group(1) or "").strip().lower()
            dispreferred = (m.group(2) or "").strip().lower() \
                or None
            # A trailing reason is not part of the thing:
            # "tea because mornings" -> "tea".
            if dispreferred:
                dispreferred = re.split(
                    r"\s+(?:because|since|as)\s+",
                    dispreferred)[0].strip() or None
            if not preferred or len(preferred.split()) > 8:
                continue
            if dispreferred and len(dispreferred.split()) > 8:
                continue
            if preferred == dispreferred:
                continue
            return preferred, dispreferred
        return None
    except Exception:
        return None

_SECRET_PARTS = (".env", "credentials")
_SECRET_SUFFIXES = (".pem", ".key")


def _allowed_path(base, path_text):
    """Resolve ``path_text`` under ``base``. Returns the
    resolved Path, or None when it is outside the allowlist.
    Never raises."""
    try:
        base = Path(base).resolve() if base else \
            Path(__file__).resolve().parent.parent
        target = (base / (path_text or "")).resolve()
        target.relative_to(base)
    except Exception:
        return None
    try:
        rel = target.relative_to(base)
    except Exception:
        return None
    parts = [p.lower() for p in rel.parts]
    if any(p.startswith(".") for p in parts):
        return None
    if "self" in parts:
        return None
    lowered = "/".join(parts)
    if any(s in lowered for s in _SECRET_PARTS):
        return None
    if any(lowered.endswith(s) for s in _SECRET_SUFFIXES):
        return None
    return target


def _truncate(text, limit=OBSERVATION_MAX_CHARS):
    try:
        text = str(text or "")
    except Exception:
        return ""
    if len(text) > limit:
        return text[:limit] + "\n…(truncated)"
    return text


# --- Tool handlers -------------------------------------------------------
# Each handler returns {"ok": bool, "text": str} or
# {"ok": False, "error": str}. ``ctx`` carries base, store,
# store_path, jobs_dir, projects_dir, tasks_path, files_db,
# screen_caption, and confirm_fn. Handlers never raise.

def _root_listing_hint(ctx):
    """The real names at the top of the tree, as a steering
    hint for a file tool that just failed. V40.24 GPU
    think.real t04: asked what the note says about the
    garden, the brain searched memory, then invented
    "path/to/garden_note.txt" and "/home/user/Documents"
    instead of listing "." and reading the real notes.txt.
    An error that names the files that DO exist lets the
    brain pick the right one next step — door finds it,
    brain reads it. Hidden entries and self/ (Wren's own
    records) are never named. Never raises."""
    try:
        base = Path(ctx.get("base")).resolve() \
            if ctx.get("base") else \
            Path(__file__).resolve().parent.parent
        names = sorted(
            p.name + ("/" if p.is_dir() else "")
            for p in base.iterdir()
            if not p.name.startswith(".")
            and p.name.lower() != "self")
        if not names:
            return ""
        return (" The real files and folders here are: %s. "
                "Use list_files to look inside a folder, "
                "then read_file the exact name — never "
                "invent a path." % ", ".join(names[:30]))
    except Exception:
        return ""


def _h_search_memory(args, ctx):
    query = (args.get("query") or "").strip()
    if not query:
        return {"ok": False, "error": "There was nothing to search for."}
    try:
        hits = retrieve(query, store=ctx.get("store"),
                        top_k=5, embedder=ctx.get("embedder"),
                        files_db=ctx.get("files_db"),
                        base=ctx.get("base"))
    except Exception:
        hits = []
    if not hits:
        # t04: memory being empty does not mean the answer
        # is nowhere — a note/file question is answered by
        # reading the file, so say where to look next.
        return {"ok": True,
                "text": ("Nothing in memory about %r. If it "
                         "might be written in a note or file "
                         "instead, list_files with dir '.' "
                         "to see the real file names, then "
                         "read_file the one that fits."
                         % query)}
    return {"ok": True, "text": format_retrieved(hits)}


def _h_read_file(args, ctx):
    path_text = (args.get("path") or "").strip().strip("\"'")
    if not path_text:
        return {"ok": False, "error": "No file was named."}
    target = _allowed_path(ctx.get("base"), path_text)
    if target is None:
        return {"ok": False,
                "error": "That file is outside what I can "
                         "read." + _root_listing_hint(ctx)}
    if not target.is_file():
        return {"ok": False,
                "error": "There is no file at %r." % path_text
                         + _root_listing_hint(ctx)}
    try:
        if target.stat().st_size > 100 * 1024:
            return {"ok": False,
                    "error": "That file is too big to read in chat."}
        text = target.read_text(encoding="utf-8")
    except Exception:
        return {"ok": False,
                "error": "I could not read %r — it may not be text."
                         % path_text}
    return {"ok": True,
            "text": "From %s:\n%s" % (path_text, text)}


def _h_list_files(args, ctx):
    dir_text = (args.get("dir") or ".").strip() or "."
    target = _allowed_path(ctx.get("base"), dir_text)
    if target is None:
        return {"ok": False,
                "error": "That folder is outside what I can "
                         "list." + _root_listing_hint(ctx)}
    if not target.is_dir():
        return {"ok": False,
                "error": "There is no folder at %r." % dir_text
                         + _root_listing_hint(ctx)}
    try:
        names = sorted(
            p.name for p in target.iterdir()
            if not p.name.startswith("."))
    except Exception:
        return {"ok": False,
                "error": "I could not list %r." % dir_text}
    if not names:
        return {"ok": True, "text": "%s is empty." % dir_text}
    return {"ok": True,
            "text": "%s:\n%s" % (dir_text, "\n".join(names[:50]))}


def _h_write_file(args, ctx):
    path_text = (args.get("path") or "").strip().strip("\"'")
    content = args.get("content") or ""
    if not path_text:
        return {"ok": False, "error": "No file was named."}
    target = _allowed_path(ctx.get("base"), path_text)
    if target is None:
        return {"ok": False,
                "error": "That file is outside what I can write."}
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    except Exception as e:
        return {"ok": False,
                "error": "I could not write %r (%s)."
                         % (path_text, e.__class__.__name__)}
    return {"ok": True,
            "text": "Wrote %s (%d characters)."
                    % (path_text, len(content))}


def _h_remember_fact(args, ctx):
    fact = (args.get("fact") or "").strip()
    if not fact:
        return {"ok": False, "error": "There was no fact to remember."}
    try:
        from tools import forever_memory as fm
        store = ctx.get("store")
        if store is None:
            store = fm.load_memories(ctx.get("store_path"))
        # A preference rides as a preference row — the
        # structured pair, so the next choice finds it and a
        # contradicting preference supersedes it instead of
        # piling up beside it.
        extras = {}
        pair = _preference_pair(fact)
        if pair:
            extras = {"polarity": "prefer",
                      "preferred": pair[0]}
            if pair[1]:
                extras["dispreferred"] = pair[1]
        row = fm.store_row(
            store, fact, kind="semantic", importance=60,
            confidence=70, source="thinking loop",
            topic=" ".join(fact.lower().split()[:4]), **extras)
        if ctx.get("store_path"):
            fm.save_memories(store, ctx.get("store_path"))
        return {"ok": True,
                "text": "Remembered: %s" % fact}
    except Exception as e:
        return {"ok": False,
                "error": "I could not remember that (%s)."
                         % e.__class__.__name__}


def _h_create_calendar_event(args, ctx):
    summary = (args.get("summary") or "").strip()
    start = (args.get("start") or "").strip()
    if not summary:
        return {"ok": False, "error": "An event needs a title."}
    if not start:
        return {"ok": False, "error": "An event needs a start time."}
    try:
        from tools import calendar as _cal
        store = _cal.CalendarStore(base=ctx.get("base"))
        ok, event = store.add_event(
            summary, start,
            end=(args.get("end") or "").strip() or None,
            description=(args.get("description") or "").strip())
        if not ok:
            return {"ok": False, "error": str(event)}
        return {"ok": True,
                "text": "Added to the calendar: %s at %s."
                        % (summary, event.get("start") or start)}
    except Exception as e:
        return {"ok": False,
                "error": "I could not add that event (%s)."
                         % e.__class__.__name__}


def _h_create_task(args, ctx):
    text = (args.get("text") or "").strip()
    if not text:
        return {"ok": False, "error": "There was no task to add."}
    try:
        from tools import tasks as _tasks
        project = (args.get("project") or "").strip()
        # A project name only wins when it is a real project
        # folder. The real 8B invented project="Personal" for
        # a plain "add to my tasks" (V40.23 GPU test) and the
        # task landed in a stray projects/Personal/tasks.md
        # instead of the owner's task list — a made-up name
        # must fall back to the default list, never create a
        # shadow one.
        project_dir = None
        if project:
            candidates = [Path(project)]
            if ctx.get("projects_dir"):
                candidates.append(
                    Path(ctx["projects_dir"]) / project)
            if ctx.get("base"):
                candidates.append(
                    Path(ctx["base"]) / "projects" / project)
            project_dir = next(
                (c for c in candidates if c.is_dir()), None)
        if project_dir is not None:
            target = str(project_dir)
        elif ctx.get("tasks_path"):
            target = ctx.get("tasks_path")
        elif ctx.get("base"):
            target = str(Path(ctx["base"]) / "desktop" / "tasks.md")
        else:
            target = "tasks.md"
        ok, msg, _parsed = _tasks.add_task(
            target, text, projects_dir=ctx.get("projects_dir"))
        if not ok:
            return {"ok": False, "error": msg}
        return {"ok": True, "text": "Added task: %s" % text}
    except Exception as e:
        return {"ok": False,
                "error": "I could not add that task (%s)."
                         % e.__class__.__name__}


def _h_get_activity(args, ctx):
    try:
        from tools import activity as _act
        facts = _act.activity_facts(
            _act.current_activity(base=ctx.get("base"),
                                  jobs_dir=ctx.get("jobs_dir")))
        return {"ok": True, "text": facts}
    except Exception:
        return {"ok": False,
                "error": "I could not tell what I am doing right now."}


_HANDLERS = {
    "search_memory": _h_search_memory,
    "read_file": _h_read_file,
    "list_files": _h_list_files,
    "write_file": _h_write_file,
    "remember_fact": _h_remember_fact,
    "create_task": _h_create_task,
    "create_calendar_event": _h_create_calendar_event,
    "get_activity": _h_get_activity,
}


# --- Executor ------------------------------------------------------------

def execute_tool(name, args, ctx=None):
    """Run one tool call, validated in code. Returns
    {"ok", "text"} on success, {"ok": False, "error"} on a
    typed failure, and {"ok": False, "error", "needs_confirmation":
    True} when a destructive action needs the owner's yes
    first — in which case NOTHING was executed. The result
    text is truncated: the Observation the model sees is
    short by construction. Never raises."""
    ctx = dict(ctx or {})
    try:
        name = (name or "").strip()
        spec = _schema().get(name)
        if spec is None:
            return {"ok": False,
                    "error": ("There is no tool called %r — the "
                              "tools are: %s."
                              % (name, ", ".join(sorted(_schema()))))}
        if name == "final":
            # "final" is the loop's finish, not a tool that
            # runs: the loop reads its answer directly.
            return {"ok": True, "text": ""}
        args = args if isinstance(args, dict) else {}
        # Schema check: every required field present and the
        # right type, no unknown fields at all.
        for field, (kind, required) in spec["args"].items():
            if field not in args:
                if required:
                    return {"ok": False,
                            "error": ("The %s call is missing %r."
                                      % (name, field))}
                continue
            checker = _ARG_TYPES.get(kind)
            if checker is not None and not checker(args[field]):
                return {"ok": False,
                        "error": ("The %s call's %r must be %s."
                                  % (name, field, kind))}
        for field in args:
            if field not in spec["args"]:
                return {"ok": False,
                        "error": ("The %s call has an unknown "
                                  "argument %r." % (name, field))}
        # Destructive actions go through confirmation — never
        # executed silently by the loop.
        if spec.get("destructive"):
            confirm_fn = ctx.get("confirm_fn")
            confirmed = False
            try:
                confirmed = bool(confirm_fn(name, args)) \
                    if callable(confirm_fn) else False
            except Exception:
                confirmed = False
            if not confirmed:
                return {"ok": False,
                        "needs_confirmation": True,
                        "error": (
                            "That would overwrite %r, so it needs "
                            "the owner's confirmation first — "
                            "nothing was written. Ask them."
                            % (args.get("path") or "a file"))}
        handler = _HANDLERS.get(name)
        if handler is None:
            return {"ok": False,
                    "error": "There is no runner for %r." % name}
        try:
            out = handler(args, ctx)
        except Exception as e:
            return {"ok": False,
                    "error": "The %s tool failed (%s)."
                             % (name, e.__class__.__name__)}
        if not isinstance(out, dict):
            return {"ok": False,
                    "error": "The %s tool gave back nothing usable."
                             % name}
        if out.get("ok"):
            return {"ok": True,
                    "text": _truncate(out.get("text") or "")}
        return {"ok": False,
                "error": _truncate(out.get("error")
                                   or "The %s tool failed." % name)}
    except Exception as e:
        return {"ok": False,
                "error": "The tool call could not run (%s)."
                         % e.__class__.__name__}


# --- Hybrid retrieval ----------------------------------------------------
# ONE retrieval function for memory (facts + episodes + sights
# + files): keyword (BM25-style, via fm.retrieve) + embedding
# similarity where an embedder is available, else keyword +
# recency/importance weighting — fused by reciprocal rank,
# returning the top few (3-5) with source + date each. The
# memory leg is the existing smart retrieval (vector_search):
# with an embedder it fuses BM25 + vector + graph; without
# one it is keyword-only, never a crash. The files leg is the
# document library's own hybrid search, when a library index
# is given. Sights are memory rows (kind "sight"), so they
# ride the memory leg — a sight about the query surfaces
# like any other row.

def _memory_hits(query, store, top_k, embedder, people,
                 graph_leg=True):
    """The memory leg: [{text, source, date, kind, score}]."""
    try:
        from tools import forever_memory as fm
        from tools import vector_search as vs
        store = store if store is not None else fm.empty_store()
        result = vs.smart_retrieve(
            store, query, top_k=top_k, embedder=embedder,
            graph_leg=graph_leg, people=people)
        hits = []
        for hit in result.get("hits") or []:
            row = hit.get("row") or {}
            text = (row.get("text") or "").strip()
            if not text:
                continue
            kind = row.get("kind") or ""
            source = "sight (%s)" % (row.get("sight_source") or "")
            if kind != "sight":
                source = "memory"
            hits.append({
                "id": row.get("id"),
                "text": text,
                "source": source,
                "date": row.get("date") or row.get("created") or "",
                "kind": kind or "fact",
                "score": float(hit.get("score") or 0.0),
            })
        return hits
    except Exception:
        return []


def _file_hits(query, files_db, top_k, embedder):
    """The files leg: [{text, source, date, kind, score}]."""
    try:
        if not files_db:
            return []
        from tools import document_library as _lib
        result = _lib.search(files_db, query, top_k=top_k,
                             embedder=embedder)
        hits = []
        for chunk in result.get("hits") or []:
            text = (chunk.get("text") or "").strip()
            if not text:
                continue
            path = chunk.get("path") or chunk.get("file") or ""
            hits.append({
                "id": None,
                "text": text,
                "source": "file %s" % path if path else "file",
                "date": chunk.get("date") or "",
                "kind": "file",
                "score": float(chunk.get("rrf") or 0.0),
            })
        return hits
    except Exception:
        return []


def retrieve(query, store=None, top_k=5, embedder=None,
             files_db=None, base=None, people=None,
             graph_leg=True):
    """One retrieval for memory and files. ``query`` is the
    question or task; ``store`` a loaded memory store (the
    live one when None); ``files_db`` a document-library
    index path (the files leg is skipped without one).
    Returns the top few hits, best first, each with text,
    source, date, kind, and score — fused by reciprocal rank
    across the legs, so neither leg can drown the other.
    Never raises: a failed leg is an empty leg, never a
    crash and never an invented hit."""
    try:
        query = (query or "").strip()
        if not query:
            return []
        top_k = max(1, min(int(top_k or 5), 10))
    except Exception:
        return []
    try:
        memory = _memory_hits(query, store, top_k, embedder,
                              people, graph_leg=graph_leg)
    except Exception:
        memory = []
    try:
        files = _file_hits(query, files_db, top_k, embedder)
    except Exception:
        files = []
    # Reciprocal-rank fusion across the two legs (k=60, the
    # same shape the memory and library legs use inside).
    fused = {}
    for leg in (memory, files):
        for rank, hit in enumerate(leg):
            key = (hit.get("kind"), hit.get("text"))
            rrf = 1.0 / (60.0 + rank + 1)
            if key in fused:
                fused[key]["score"] = fused[key]["score"] + rrf
            else:
                fused[key] = dict(hit)
                fused[key]["score"] = rrf
    out = sorted(fused.values(),
                 key=lambda h: -h.get("score", 0.0))
    return out[:top_k]


def format_retrieved(hits):
    """Retrieved hits as plain lines for a prompt — each with
    its source and date, so the brain can tell memory from
    the current request. Never raises."""
    try:
        lines = []
        for hit in hits or []:
            text = (hit.get("text") or "").strip()
            if not text:
                continue
            source = (hit.get("source") or "memory").strip()
            date = (hit.get("date") or "").strip()
            if date:
                lines.append("From %s (%s): %s"
                             % (source, date, text))
            else:
                lines.append("From %s: %s" % (source, text))
        return "\n".join(lines)
    except Exception:
        return ""


# --- Context for the loop ------------------------------------------------

def build_context(task, store=None, base=None,
                  screen_caption=None, embedder=None,
                  files_db=None, people=None):
    """The loop's context: core memory (the standing
    preferences that bear on this task, always on) + the top
    retrieved facts + the screen caption when one is given.
    Small by construction — the top few only. Never raises."""
    try:
        parts = []
        try:
            from tools import forever_memory as fm
            store = store if store is not None else fm.empty_store()
            prefs = fm.preferences_for(store, task or "")
            if prefs:
                lines = []
                for row in prefs[:3]:
                    text = (row.get("text") or "").strip()
                    if text:
                        lines.append(text)
                if lines:
                    parts.append(
                        "Standing preferences:\n"
                        + "\n".join("- " + l for l in lines))
        except Exception:
            pass
        try:
            hits = retrieve(task or "", store=store, top_k=3,
                            embedder=embedder, files_db=files_db,
                            base=base, people=people)
            block = format_retrieved(hits)
            if block:
                parts.append("What you remember that bears on "
                             "this:\n" + block)
        except Exception:
            pass
        if (screen_caption or "").strip():
            parts.append("On the screen right now:\n%s"
                         % (screen_caption or "").strip())
        return "\n\n".join(parts)
    except Exception:
        return ""


# --- The ReAct loop ------------------------------------------------------

_SYSTEM = (
    "You are Wren, a local assistant on this PC. Work through "
    "the task step by step.\n"
    "You have these tools, and no others:\n{tools}\n"
    "Each turn, reply with ONE JSON object and nothing else:\n"
    '{"thought": "1-2 sentences, private, what you think now", '
    '"action": {"tool": "<one tool name>", "args": {{"...": "..."}}}}\n'
    "To finish, use the final tool with your answer, or with "
    "the question to ask when something is missing or needs a "
    "yes:\n"
    '{"thought": "...", "action": {"tool": "final", '
    '"args": {"answer": "..."}}}\n'
    "Rules: use only the tools listed — never invent one. One "
    "tool call per turn. Never repeat a tool call you already "
    "made with the same arguments: if it succeeded, that part "
    "is already done — do the next different part, or finish "
    "with the final tool. If a tool call comes back as an error, "
    "fix it once or finish with what you have. If an action "
    "needs confirmation, do not run it again — finish by asking "
    "the owner. Answer in plain words, never as a report. "
    # V40.23 GPU think.real t02: asked "Which should I have,
    # coffee or tea?" the brain re-remembered the preference
    # instead of looking it up. A question about what is
    # already known is a search, never a remember.
    "If the task is a question about something already "
    "known — a preference, a fact, what they like — use "
    "search_memory first and answer from what it returns; "
    "never use remember_fact to confirm or re-store an "
    "answer. Use remember_fact only when the owner tells "
    "you something new or asks you to remember it. "
    # V40.24 GPU think.real t04: "What does the note say
    # about the garden?" — the brain searched memory, then
    # invented paths, and never read the real notes.txt.
    "If the task mentions a note, a file, or a document, "
    "the answer is in a file: list_files with dir '.' "
    "first to see the real names, then read_file the one "
    "that fits and answer from what it says. Never invent "
    "a path like 'path/to/...' — only read names "
    "list_files actually showed you. Searching memory is "
    "for things the owner told you, not for what a note "
    "says. "
    # V40.24 GPU think.real t01: the fact was phrased
    # "coffee preferred over tea" and stored as a plain
    # fact. The door now parses that too; the canonical
    # form is still the clearest for the brain to emit.
    "When you remember a preference, phrase the fact "
    "exactly as 'User prefers: X over Y'. "
    # V40.23 GPU think.real t03: a list written to a file
    # came out comma-joined on one line.
    "When you write a list to a file, put each item on "
    "its own line."
)


def _call_brain(generate_fn, prompt):
    """One brain call. ``generate_fn`` takes a prompt string
    and returns a runner-style {"ok", "text"} dict or a plain
    string. Returns the text stripped, or "" on any failure.
    Never raises."""
    try:
        out = generate_fn(prompt)
    except Exception:
        return ""
    try:
        if isinstance(out, str):
            return out.strip()
        if isinstance(out, dict):
            if not out.get("ok", True):
                return ""
            return (out.get("text") or "").strip()
    except Exception:
        return ""
    return ""


_ACTION_RE = re.compile(r"\{.*\}", re.S)


def _parse_action(raw_text):
    """Parse one Thought->Action reply. Returns (thought,
    tool, args) or (None, None, None) when it does not parse.
    The JSON may ride inside prose — the first {...} block
    is what counts. Never raises."""
    try:
        raw = (raw_text or "").strip()
        if not raw:
            return None, None, None
        m = _ACTION_RE.search(raw)
        if not m:
            return None, None, None
        data = json.loads(m.group(0))
        if not isinstance(data, dict):
            return None, None, None
        thought = (data.get("thought") or "").strip()
        action = data.get("action")
        if isinstance(action, str):
            # {"thought": ..., "action": "final"} — no args.
            return thought, action, {}
        if not isinstance(action, dict):
            return None, None, None
        tool = (action.get("tool") or "").strip()
        args = action.get("args")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            return None, None, None
        if not tool:
            return None, None, None
        return thought, tool, args
    except Exception:
        return None, None, None


def _summary_from_steps(task, steps):
    """A plain summary of where the loop stopped, built from
    the steps themselves — no model call. Never raises."""
    try:
        done = [s for s in steps if s.get("ok")]
        lines = ["Stopped partway through %r." % (task or "the task")]
        if done:
            lines.append("Finished: %s."
                         % "; ".join(
                             "%s" % (s.get("tool") or "")
                             for s in done))
        failed = [s for s in steps if not s.get("ok")]
        if failed:
            last = failed[-1]
            lines.append("Last problem: %s"
                         % (last.get("observation") or "unknown"))
        return " ".join(lines)
    except Exception:
        return "Stopped partway through the task."


def _done_summary_from_steps(steps):
    """A plain done summary from the successful steps — used
    when the brain keeps repeating a call that already
    succeeded instead of finishing. Built from the steps
    themselves, no model call. Never raises."""
    try:
        done = [s for s in steps
                if s.get("ok") and not s.get("duplicate")]
        observations = [(s.get("observation") or "").strip()
                        for s in done]
        observations = [o for o in observations if o]
        if observations:
            return "Done — %s" % "; ".join(observations)
        return "Done."
    except Exception:
        return "Done."


def run_react(task, generate_fn, ctx=None, max_steps=None,
              confirm_fn=None, store=None, base=None,
              screen_caption=None, embedder=None, files_db=None,
              people=None):
    """Run one task through the ReAct loop: Thought -> one
    Action -> Observation -> think again, NO step limit
    (``max_steps`` accepted for old callers, ignored), until
    done / needs her yes / stuck repeating itself. ``generate_fn`` is the brain (a prompt
    string in, {"ok", "text"} or a plain string out).
    ``confirm_fn(tool, args)`` says yes to a destructive
    action; without it nothing destructive ever runs.
    ``ctx`` carries the tool context (base, store_path,
    jobs_dir, projects_dir, tasks_path, files_db); ``store``
    is a loaded memory store (the live one when None).

    Returns {"ok", "answer", "steps", "stopped", "question"}:
    "steps" is the per-step trace ([{"thought", "tool",
    "args", "observation", "ok"}]); "stopped" is None on a
    clean finish, else "stuck", "parse", "confirmation",
    or "error"; "question" is the ask when the loop stopped
    to ask the owner. Never raises."""
    task = (task or "").strip()
    if not task:
        return {"ok": False, "answer": "There was no task to work on.",
                "steps": [], "stopped": "error", "question": None}
    if not callable(generate_fn):
        return {"ok": False,
                "answer": "There was no brain to think with.",
                "steps": [], "stopped": "error", "question": None}
    # max_steps ignored: no cap (Bunny, Dec 14).
    ctx = dict(ctx or {})
    if base is not None:
        ctx.setdefault("base", base)
    if store is not None:
        ctx.setdefault("store", store)
    if confirm_fn is not None:
        ctx["confirm_fn"] = confirm_fn
    if embedder is not None:
        ctx.setdefault("embedder", embedder)
    if files_db is not None:
        ctx.setdefault("files_db", files_db)
    try:
        from tools import forever_memory as fm
        if ctx.get("store") is None:
            try:
                ctx["store"] = fm.load_memories(
                    ctx.get("store_path"))
            except Exception:
                ctx["store"] = fm.empty_store()
    except Exception:
        pass
    steps = []
    try:
        context = build_context(
            task, store=ctx.get("store"), base=ctx.get("base"),
            screen_caption=screen_caption, embedder=embedder,
            files_db=files_db, people=people)
        system = _SYSTEM.replace("{tools}", tool_catalog())
        history = []
        parse_failures = 0
        awaiting_confirmation = None
        # Identical tool+args already executed in this run:
        # sig -> {"ok", "observation", "nudged"}. A duplicate
        # is NEVER executed again (Dec 19 GPU test: the 8B
        # brain repeated a successful calendar call and a
        # second event was created before the old stuck check
        # noticed). The brain is told it is already done; if
        # it repeats again after that, a prior success finishes
        # plainly as done and a prior failure is genuinely
        # stuck.
        _seen_calls = {}
        while True:
            prompt = system
            if context:
                prompt += "\n\nContext:\n" + context
            prompt += "\n\nTask: %s" % task
            if history:
                prompt += "\n\nSo far:\n" + "\n".join(history)
            prompt += ("\n\nReply with ONE JSON object: your "
                       "thought, then your one action.")
            raw = _call_brain(generate_fn, prompt)
            thought, tool, args = _parse_action(raw)
            if tool is None:
                parse_failures += 1
                observation = (
                    "That did not parse as a tool call — reply "
                    "with one JSON object: {\"thought\": \"...\", "
                    "\"action\": {\"tool\": \"...\", "
                    "\"args\": {...}}}.")
                steps.append({"thought": "",
                              "tool": None, "args": {},
                              "observation": observation,
                              "ok": False})
                history.append("Observation: %s" % observation)
                if parse_failures >= 2:
                    return {"ok": False,
                            "answer": _summary_from_steps(task, steps),
                            "steps": steps, "stopped": "parse",
                            "question": None}
                continue
            thought = (thought or "")[:THOUGHT_MAX_CHARS]
            if tool == "final":
                answer = (args.get("answer") or "").strip()
                if not answer:
                    if any(s.get("ok") for s in steps):
                        answer = _done_summary_from_steps(steps)
                    else:
                        answer = _summary_from_steps(task, steps)
                return {"ok": True, "answer": answer,
                        "steps": steps, "stopped": None,
                        "question": None}
            if awaiting_confirmation is not None:
                # The last observation said this needs a yes.
                # Trying anything but finishing means the loop
                # stops and asks the owner instead.
                question = (
                    "That needs your yes first — %s. Should I "
                    "go ahead?" % awaiting_confirmation)
                return {"ok": False, "answer": question,
                        "steps": steps, "stopped": "confirmation",
                        "question": question}
            _sig = (tool,
                    json.dumps(args, sort_keys=True, default=str))
            _prior = _seen_calls.get(_sig)
            if _prior is not None:
                # Identical call already executed — do NOT run
                # it again, whatever it is (a repeated write,
                # calendar event, or task would land twice).
                if _prior["nudged"]:
                    if _prior["ok"]:
                        observation = (
                            "That exact %s call already ran and "
                            "succeeded — it was not run again. "
                            "Result: %s"
                            % (tool, _prior["observation"]))
                        steps.append(
                            {"thought": thought, "tool": tool,
                             "args": args,
                             "observation": observation,
                             "ok": True, "duplicate": True})
                        return {"ok": True,
                                "answer": _done_summary_from_steps(
                                    steps),
                                "steps": steps, "stopped": None,
                                "question": None}
                    observation = (
                        "That exact %s call already ran and "
                        "failed — it was not run again. "
                        "Result: %s"
                        % (tool, _prior["observation"]))
                    steps.append({"thought": thought, "tool": tool,
                                  "args": args,
                                  "observation": observation,
                                  "ok": False, "duplicate": True})
                    return {"ok": False,
                            "answer": _summary_from_steps(task, steps)
                            + " I tried the same way twice and it "
                              "came back with the same result both "
                              "times, so I stopped there instead "
                              "of looping — tell me another way "
                              "or say keep going and I will think "
                              "of a different approach.",
                            "steps": steps, "stopped": "stuck",
                            "question": None}
                _prior["nudged"] = True
                if _prior["ok"]:
                    observation = (
                        "Already done: that exact %s call already "
                        "ran and succeeded, so it was NOT run "
                        "again. Result: %s Do not repeat it. If "
                        "the task is finished, finish now with "
                        "the final tool; otherwise do the next "
                        "different part of the task."
                        % (tool, _prior["observation"]))
                else:
                    observation = (
                        "Already tried: that exact %s call "
                        "already ran and failed, so it was NOT "
                        "run again. Result: %s Do not repeat it "
                        "unchanged — change the arguments, try a "
                        "different way, or finish with what you "
                        "have." % (tool, _prior["observation"]))
                steps.append({"thought": thought, "tool": tool,
                              "args": args,
                              "observation": observation,
                              "ok": bool(_prior["ok"]),
                              "duplicate": True})
                history.append(
                    "Thought: %s\nAction: %s(%s)\nObservation: %s"
                    % (thought, tool,
                       json.dumps(args)[:300], observation))
                continue
            result = execute_tool(tool, args, ctx)
            if isinstance(result, dict) \
                    and result.get("needs_confirmation"):
                awaiting_confirmation = (
                    result.get("error") or "a destructive action")
                observation = result["error"]
                ok = False
            elif isinstance(result, dict) and result.get("ok"):
                observation = result.get("text") or ""
                ok = True
            else:
                observation = (result.get("error")
                               if isinstance(result, dict)
                               else "The tool failed.")
                ok = False
            _seen_calls[_sig] = {"ok": bool(ok),
                                 "observation": observation,
                                 "nudged": False}
            steps.append({"thought": thought, "tool": tool,
                          "args": args, "observation": observation,
                          "ok": bool(ok)})
            history.append(
                "Thought: %s\nAction: %s(%s)\nObservation: %s"
                % (thought, tool,
                   json.dumps(args)[:300], observation))
    except Exception as e:
        return {"ok": False,
                "answer": "The thinking loop hit a problem (%s) "
                          "— nothing more was done."
                          % e.__class__.__name__,
                "steps": steps, "stopped": "error",
                "question": None}
