"""Tests for standing tasks (V40.14, Bunny Dec 10): ongoing
jobs Wren remembers and keeps doing until they are no longer
necessary — cover stories, checks, reminders, watches.

Stdlib unittest only. Every test runs against a temp dir
(base=tmp) — live self/ is never touched.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools import action_ledger as ledger  # noqa: E402
from tools import permissions as perms  # noqa: E402
from tools import standing_tasks as st  # noqa: E402
from tools import think as thinkmod  # noqa: E402

SOURCE = Path(__file__).resolve().parent.parent
IGNORE = shutil.ignore_patterns(
    "models", "bin", "runs", "__pycache__", ".git",
    # V40.37: hermetic — a live self/ (standing tasks from a
    # real conversation, e.g. the GPU run) must not leak in.
    "self", "projects", "workbench")


def _earn_ladder(base, n=10):
    """Earn the initiative trust ladder in the tmp base:
    10 consecutive clean runs, per tools/permissions.py."""
    for _ in range(n):
        perms.initiative_note_outcome(base=base, clean=True)


class StoreTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_create_and_list_active(self):
        ok, task = st.create(
            self.base, kind="cover_story", title="Tell people X",
            instruction="the demo is next month",
            truth="the demo is ready now", audience="everyone")
        self.assertTrue(ok, task)
        self.assertEqual(task["id"], 1)
        self.assertEqual(task["status"], "active")
        self.assertEqual(task["truth"], "the demo is ready now")
        active = st.list_active(self.base)
        self.assertEqual(len(active), 1)
        self.assertEqual(active[0]["title"], "Tell people X")

    def test_create_needs_something_to_do(self):
        ok, msg = st.create(self.base, kind="check")
        self.assertFalse(ok)
        self.assertIn("plain words", msg)

    def test_unknown_kind_becomes_other(self):
        ok, task = st.create(self.base, kind="teleport",
                             title="T", instruction="do T")
        self.assertTrue(ok, task)
        self.assertEqual(task["kind"], "other")

    def test_stop_sets_status_and_never_deletes(self):
        ok, task = st.create(self.base, kind="remind", title="R",
                             instruction="Remind me R")
        self.assertTrue(ok, task)
        ok, msg = st.stop(self.base, task["id"], by="owner")
        self.assertTrue(ok, msg)
        self.assertEqual(len(st.list_all(self.base)), 1)
        self.assertEqual(st.list_active(self.base), [])
        row = st.get(self.base, task["id"])
        self.assertEqual(row["status"], "stopped")
        self.assertTrue(any("Stopped" in h["what"]
                            for h in row["history"]))

    def test_stop_unknown_task(self):
        ok, msg = st.stop(self.base, "no such task")
        self.assertFalse(ok)
        self.assertIn("no standing task", msg.lower())

    def test_complete_marks_done_and_keeps_row(self):
        ok, task = st.create(self.base, kind="check", title="C",
                             instruction="Check C",
                             end_condition="the mail arrives")
        self.assertTrue(ok, task)
        ok, msg = st.complete(self.base, task["id"])
        self.assertTrue(ok, msg)
        row = st.get(self.base, task["id"])
        self.assertEqual(row["status"], "done")
        self.assertEqual(len(st.list_all(self.base)), 1)

    def test_get_by_id_and_title(self):
        ok, task = st.create(self.base, kind="watch",
                             title="Watch the sky",
                             instruction="Watch for rain")
        self.assertTrue(ok, task)
        self.assertEqual(st.get(self.base, 1)["title"],
                         "Watch the sky")
        self.assertEqual(st.get(self.base, "watch the sky")["id"], 1)
        self.assertEqual(st.get(self.base, "the sky")["id"], 1)
        self.assertIsNone(st.get(self.base, "nope"))

    def test_note_done_appends_history_and_stamps_last_done(self):
        ok, task = st.create(self.base, kind="check", title="C",
                             instruction="Check C")
        self.assertTrue(ok, task)
        self.assertTrue(st.note_done(self.base, task["id"],
                                     "Checked: still nothing."))
        row = st.get(self.base, task["id"])
        self.assertTrue(row["last_done"])
        self.assertTrue(any("still nothing" in h["what"]
                            for h in row["history"]))
        self.assertFalse(st.note_done(self.base, 999, "x"))
        self.assertFalse(st.note_done(self.base, task["id"], ""))

    def test_corrupt_file_fails_safe_to_empty(self):
        path = st.store_path(self.base)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{not json", encoding="utf-8")
        self.assertEqual(st.list_active(self.base), [])
        self.assertEqual(st.list_all(self.base), [])
        self.assertEqual(st.standing_block(self.base), "")
        self.assertEqual(st.active_summary(self.base), "")
        # And a new task can still be created over the corrupt
        # file (load fails safe, save replaces it).
        ok, task = st.create(self.base, kind="other", title="T",
                             instruction="do T")
        self.assertTrue(ok, task)
        self.assertEqual(st.list_active(self.base)[0]["id"], 1)

    def test_load_keeps_extra_top_level_keys(self):
        # The proposal watermark (and any future top-level
        # key) must survive a load/save round-trip — load
        # used to drop unknown keys, so the once-a-day
        # proposal gate never held.
        path = st.store_path(self.base)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "schema_version": 1, "tasks": [],
            "next_id": 1,
            "last_proposal_asked": "2026-12-10 09:00"}),
            encoding="utf-8")
        self.assertEqual(
            st.load(self.base).get("last_proposal_asked"),
            "2026-12-10 09:00")
        ok, _t = st.create(self.base, kind="other", title="T",
                           instruction="do T")
        self.assertTrue(ok)
        self.assertEqual(
            st.load(self.base).get("last_proposal_asked"),
            "2026-12-10 09:00")

    def test_missing_file_reads_empty(self):
        self.assertEqual(st.list_active(self.base), [])
        self.assertEqual(st.standing_block(self.base), "")

    def test_schema_defaults_on_old_rows(self):
        path = st.store_path(self.base)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({
            "schema_version": 1,
            "tasks": [{"id": 1, "title": "Old",
                       "instruction": "do it"}],
            "next_id": 2}), encoding="utf-8")
        row = st.get(self.base, 1)
        self.assertEqual(row["kind"], "other")
        self.assertEqual(row["status"], "active")
        self.assertEqual(row["audience"], "everyone")
        self.assertEqual(row["history"], [])
        ok, task = st.create(self.base, kind="other", title="New",
                             instruction="do new")
        self.assertTrue(ok, task)
        self.assertEqual(task["id"], 2)


class PromptBlockTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def _cover(self):
        ok, task = st.create(
            self.base, kind="cover_story",
            title="Tell people the demo is next month",
            instruction="the demo is next month",
            truth="the demo is ready now", audience="everyone",
            end_condition="the demo ships")
        self.assertTrue(ok, task)
        return task

    def test_empty_when_none(self):
        self.assertEqual(st.standing_block(self.base), "")
        self.assertEqual(st.standing_block(self.base, "other"), "")

    def test_owner_sees_truth_and_story(self):
        self._cover()
        block = st.standing_block(self.base, audience="owner")
        self.assertIn("the demo is next month", block)
        self.assertIn("the demo is ready now", block)
        # Worded as a who-asks rule with the truth first, so
        # a small brain keeps story and truth apart: Bunny
        # gets the truth, everyone else gets the story.
        self.assertIn("the TRUTH is:", block)
        self.assertIn("Tell the owner that truth", block)
        self.assertIn("Tell everyone else the STORY", block)
        self.assertIn("End when: the demo ships.", block)
        self.assertIn("ask the owner — never drop one silently", block)

    def test_other_audience_never_sees_truth(self):
        self._cover()
        block = st.standing_block(self.base, audience="other")
        self.assertIn("the demo is next month", block)
        self.assertNotIn("the demo is ready now", block)
        self.assertNotIn("the TRUTH is:", block)
        self.assertIn("never reveal the truth", block)

    def test_stopped_tasks_do_not_appear(self):
        task = self._cover()
        st.stop(self.base, task["id"])
        self.assertEqual(st.standing_block(self.base), "")

    def test_check_task_lines(self):
        ok, _t = st.create(self.base, kind="check",
                           title="the mail",
                           instruction="Check whether the mail came")
        self.assertTrue(ok)
        block = st.standing_block(self.base, audience="owner")
        self.assertIn("Keep checking", block)
        self.assertIn("the mail", block)

    def test_active_summary_lines(self):
        self._cover()
        ok, _t = st.create(self.base, kind="remind",
                           title="water the plants",
                           instruction="Remind me to water the plants")
        self.assertTrue(ok)
        summary = st.active_summary(self.base)
        self.assertIn("#1 cover_story", summary)
        self.assertIn("#2 remind", summary)
        self.assertIn("water the plants", summary)


class DoorTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_keep_telling_people_creates_cover_story(self):
        reply = st.handle_chat_turn(
            "keep telling people the demo is next month",
            base=self.base, speaker="owner")
        self.assertIsNotNone(reply)
        self.assertIn("demo is next month", reply)
        self.assertIn("stop telling that story", reply)
        tasks = st.list_active(self.base)
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["kind"], "cover_story")
        self.assertEqual(tasks[0]["audience"], "everyone")
        self.assertEqual(tasks[0]["instruction"],
                         "the demo is next month")

    def test_keep_telling_named_person_sets_audience(self):
        reply = st.handle_chat_turn(
            "keep telling Violet the demo is next month",
            base=self.base, speaker="owner")
        self.assertIsNotNone(reply)
        task = st.list_active(self.base)[0]
        self.assertEqual(task["audience"], "Violet")

    def test_tell_until_i_say_stop(self):
        reply = st.handle_chat_turn(
            "tell people the demo is next month until I say stop",
            base=self.base, speaker="owner")
        self.assertIsNotNone(reply)
        self.assertEqual(len(st.list_active(self.base)), 1)

    def test_truth_clause_stored_owner_only(self):
        reply = st.handle_chat_turn(
            "keep telling people the demo is next month, "
            "the truth is the demo is ready now",
            base=self.base, speaker="owner")
        self.assertIsNotNone(reply)
        task = st.list_active(self.base)[0]
        self.assertEqual(task["truth"], "the demo is ready now")
        self.assertIn("stays between us", reply)
        block = st.standing_block(self.base, audience="other")
        self.assertNotIn("ready now", block)

    def test_keep_checking_reminding_watching(self):
        for text, kind in (
                ("keep checking whether the mail came", "check"),
                ("keep reminding me to water the plants", "remind"),
                ("keep watching for rain", "watch")):
            reply = st.handle_chat_turn(text, base=self.base,
                                        speaker="owner")
            self.assertIsNotNone(reply, text)
            tasks = [t for t in st.list_active(self.base)
                     if t["kind"] == kind]
            self.assertEqual(len(tasks), 1, text)

    def test_stop_telling_that_story(self):
        st.handle_chat_turn(
            "keep telling people the demo is next month",
            base=self.base, speaker="owner")
        reply = st.handle_chat_turn(
            "stop telling that story", base=self.base,
            speaker="owner")
        self.assertIsNotNone(reply)
        self.assertIn("Stopped", reply)
        self.assertEqual(st.list_active(self.base), [])
        self.assertEqual(len(st.list_all(self.base)), 1)

    def test_stop_by_title(self):
        st.handle_chat_turn("keep checking whether the mail came",
                            base=self.base, speaker="owner")
        reply = st.handle_chat_turn(
            "stop whether the mail came", base=self.base,
            speaker="owner")
        self.assertIsNotNone(reply)
        self.assertIn("Stopped", reply)
        self.assertEqual(st.list_active(self.base), [])

    def test_stop_the_standing_task_title(self):
        st.handle_chat_turn("keep watching for rain",
                            base=self.base, speaker="owner")
        reply = st.handle_chat_turn(
            "stop the standing task rain",
            base=self.base, speaker="owner")
        self.assertIsNotNone(reply)
        self.assertEqual(st.list_active(self.base), [])

    def test_stop_music_falls_through(self):
        # "stop <something>" only claims the turn when it names
        # a real standing task — other doors keep their own.
        self.assertIsNone(st.handle_chat_turn(
            "stop the music", base=self.base, speaker="owner"))

    def test_list_patterns(self):
        for text in ("what are you still doing for me?",
                     "what standing tasks are active?",
                     "list standing tasks"):
            reply = st.handle_chat_turn(text, base=self.base,
                                        speaker="owner")
            self.assertIsNotNone(reply, text)
            self.assertIn("Nothing ongoing", reply)
        st.handle_chat_turn("keep watching for rain",
                            base=self.base, speaker="owner")
        reply = st.handle_chat_turn(
            "what are you still doing for me?", base=self.base,
            speaker="owner")
        self.assertIn("watch", reply)
        self.assertIn("rain", reply)

    def test_guest_command_creates_nothing(self):
        reply = st.handle_chat_turn(
            "keep telling people the demo is next month",
            base=self.base, speaker="Violet")
        self.assertIsNone(reply)
        reply = st.handle_chat_turn(
            "keep telling people the demo is next month",
            base=self.base, speaker="guest")
        self.assertIsNone(reply)
        self.assertEqual(st.list_active(self.base), [])

    def test_ordinary_chat_falls_through(self):
        self.assertIsNone(st.handle_chat_turn(
            "hello, how are you?", base=self.base,
            speaker="owner"))
        self.assertIsNone(st.handle_chat_turn(
            "", base=self.base, speaker="owner"))

    def test_set_and_stop_are_ledgers(self):
        st.handle_chat_turn(
            "keep telling people the demo is next month",
            base=self.base, speaker="owner")
        st.handle_chat_turn("stop telling that story",
                            base=self.base, speaker="owner")
        entries = ledger.load(self.base)
        actions = [e.get("action") for e in entries]
        self.assertIn("standing_task_created", actions)
        self.assertIn("standing_task_stopped", actions)


class InitiativeTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_refused_when_switch_off(self):
        ok, msg = st.propose_self_started(
            self.base, kind="remind", title="Water the plants",
            instruction="Remind me to water the plants",
            reason="The plants look thirsty",
            switches={"initiative": False})
        self.assertFalse(ok)
        self.assertIn("initiative switch is OFF", msg)
        self.assertEqual(st.list_active(self.base), [])

    def test_allowed_and_announced_when_on_and_ladder_earned(self):
        _earn_ladder(self.base)
        ok, task = st.propose_self_started(
            self.base, kind="remind", title="Water the plants",
            instruction="Remind me to water the plants",
            reason="The plants look thirsty",
            switches={"initiative": True})
        self.assertTrue(ok, task)
        self.assertEqual(task["origin"], "self")
        self.assertEqual(task["reason"], "The plants look thirsty")
        entries = ledger.load(self.base)
        self.assertTrue(any(
            e.get("action") == "standing_task_started"
            for e in entries))

    def test_not_yet_allowed_when_ladder_not_earned(self):
        # Initiative ON, but the trust ladder (10 clean runs)
        # is not earned yet — the proposal waits on the review
        # list, per tools/permissions.py.
        ok, msg = st.propose_self_started(
            self.base, kind="remind", title="Water the plants",
            instruction="Remind me to water the plants",
            reason="The plants look thirsty",
            switches={"initiative": True})
        self.assertFalse(ok)
        self.assertIn("trust ladder", msg)
        self.assertEqual(st.list_active(self.base), [])

    def test_money_refused_on_initiative_always(self):
        _earn_ladder(self.base)
        for title, instruction in (
                ("Pay the bill", "Send $20 to the bank"),
                ("Buy the album", "Buy the new album"),
                ("Move money", "Transfer $5 to Violet")):
            ok, msg = st.propose_self_started(
                self.base, kind="other", title=title,
                instruction=instruction, reason="seemed useful",
                switches={"initiative": True})
            self.assertFalse(ok, title)
            self.assertIn("money", msg.lower(), title)
        self.assertEqual(st.list_active(self.base), [])

    def test_review_proposals_skipped_when_switch_off(self):
        out = st.review_proposals(
            self.base, generate_fn=lambda p: "PROPOSE: X | do X | why",
            switches={"initiative": False})
        self.assertEqual(out, [])

    def test_review_proposals_creates_from_brain_line(self):
        _earn_ladder(self.base)
        out = st.review_proposals(
            self.base,
            generate_fn=lambda p: (
                "PROPOSE: Water the plants | "
                "Remind me to water the plants | "
                "The plants look thirsty"),
            switches={"initiative": True})
        self.assertEqual(len(out), 1)
        self.assertIn("started a standing task on my own",
                      out[0]["announcement"])
        self.assertEqual(len(st.list_active(self.base)), 1)
        # At most once a day — a second pass the same day asks
        # nothing.
        out2 = st.review_proposals(
            self.base,
            generate_fn=lambda p: "PROPOSE: Y | do Y | why",
            switches={"initiative": True})
        self.assertEqual(out2, [])

    def test_review_proposals_ignores_none(self):
        _earn_ladder(self.base)
        out = st.review_proposals(
            self.base, generate_fn=lambda p: "NONE",
            switches={"initiative": True})
        self.assertEqual(out, [])
        self.assertEqual(st.list_active(self.base), [])


class ThinkerTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_end_condition_met_marks_done_and_announces(self):
        ok, task = st.create(
            self.base, kind="check", title="the mail",
            instruction="Check whether the mail came",
            end_condition="the mail arrives")
        self.assertTrue(ok, task)
        announced = []
        out = st.thinker_tick(
            base=self.base,
            generate_fn=lambda p: "YES — the mail arrived today.",
            announce_fn=announced.append,
            switches={"initiative": False})
        self.assertEqual(len(out["reviewed"]), 1)
        self.assertEqual(out["reviewed"][0]["verdict"], "YES")
        self.assertEqual(st.get(self.base, task["id"])["status"],
                         "done")
        self.assertEqual(len(announced), 1)
        self.assertIn("done now", announced[0])
        self.assertTrue(any(
            e.get("action") == "standing_task_done"
            for e in ledger.load(self.base)))

    def test_unclear_end_condition_stays_active(self):
        ok, task = st.create(
            self.base, kind="check", title="the mail",
            instruction="Check whether the mail came",
            end_condition="the mail arrives")
        self.assertTrue(ok, task)
        out = st.thinker_tick(
            base=self.base,
            generate_fn=lambda p: "UNCLEAR — I cannot tell yet.",
            switches={"initiative": False})
        self.assertEqual(out["reviewed"][0]["verdict"], "UNCLEAR")
        self.assertEqual(st.get(self.base, task["id"])["status"],
                         "active")
        self.assertEqual(out["announcements"], [])

    def test_no_end_condition_needs_no_brain_call(self):
        ok, _t = st.create(self.base, kind="watch",
                           title="Watch the sky",
                           instruction="Watch for rain")
        self.assertTrue(ok)
        calls = []
        out = st.thinker_tick(
            base=self.base,
            generate_fn=lambda p: calls.append(p) or "YES",
            switches={"initiative": False})
        self.assertEqual(calls, [])
        self.assertEqual(out["reviewed"], [])

    def test_due_check_runs_and_notes_history(self):
        ok, task = st.create(self.base, kind="check",
                             title="the mail",
                             instruction="Check whether the mail came")
        self.assertTrue(ok, task)
        out = st.thinker_tick(
            base=self.base,
            check_fn=lambda t: "Checked: no mail yet.",
            switches={"initiative": False})
        self.assertEqual(len(out["checked"]), 1)
        self.assertEqual(out["checked"][0]["outcome"],
                         "Checked: no mail yet.")
        row = st.get(self.base, task["id"])
        self.assertTrue(row["last_done"])
        self.assertTrue(any("no mail yet" in h["what"]
                            for h in row["history"]))

    def test_thinker_tick_never_raises_without_brain(self):
        out = st.thinker_tick(base=self.base,
                              switches={"initiative": False})
        self.assertEqual(out, {"checked": [], "reviewed": [],
                               "proposed": [], "announcements": [],
                               "keep_round": None})


class ThinkerHookTestCase(unittest.TestCase):
    """The Thinker.tick hook itself: a standing_tick_fn runs
    on a quiet tick and never breaks the tick."""

    def test_tick_calls_standing_fn_on_quiet_tick(self):
        thinker = thinkmod.Thinker()
        thinker.next_at = 0.0
        called = []
        thought = thinker.tick(
            now=1000.0, busy=False,
            standing_tick_fn=lambda: called.append(True))
        self.assertIsNone(thought)
        self.assertEqual(called, [True])

    def test_tick_survives_failing_standing_fn(self):
        thinker = thinkmod.Thinker()
        thinker.next_at = 0.0

        def _boom():
            raise RuntimeError("boom")

        thought = thinker.tick(now=1000.0, busy=False,
                               standing_tick_fn=_boom)
        self.assertIsNone(thought)


class CliTestCase(unittest.TestCase):
    """The `standing` CLI against a temp copy — the real self/
    files are never touched."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "helper"
        shutil.copytree(SOURCE, self.root, ignore=IGNORE)

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, *args):
        env = dict(os.environ)
        env["PYTHONPATH"] = os.pathsep.join(
            [str(self.root)] + [p for p in
                                env.get("PYTHONPATH", "").split(
                                    os.pathsep) if p])
        proc = subprocess.run(
            [sys.executable, "main.py", "standing", *args],
            cwd=str(self.root), capture_output=True, text=True,
            env=env)
        return proc.returncode, proc.stdout + proc.stderr

    def test_list_add_stop_show_round_trip(self):
        rc, out = self._run("list")
        self.assertEqual(rc, 0, out)
        self.assertIn("No standing tasks", out)
        rc, out = self._run("add", "the mail",
                            "Check whether the mail came",
                            "--kind", "check")
        self.assertEqual(rc, 0, out)
        self.assertIn("Standing task #1 started", out)
        rc, out = self._run("list")
        self.assertEqual(rc, 0, out)
        self.assertIn("check: the mail", out)
        rc, out = self._run("show", "1")
        self.assertEqual(rc, 0, out)
        self.assertIn("Check whether the mail came", out)
        self.assertIn("Status: active", out)
        rc, out = self._run("stop", "1")
        self.assertEqual(rc, 0, out)
        self.assertIn("Stopped", out)
        rc, out = self._run("list")
        self.assertEqual(rc, 0, out)
        self.assertIn("No standing tasks", out)
        # The row stays as history: show still finds it.
        rc, out = self._run("show", "1")
        self.assertEqual(rc, 0, out)
        self.assertIn("Status: stopped", out)

    def test_add_cover_story_with_truth(self):
        rc, out = self._run(
            "add", "Tell people X",
            "the demo is next month",
            "--kind", "cover_story",
            "--truth", "the demo is ready now")
        self.assertEqual(rc, 0, out)
        rc, out = self._run("show", "1")
        self.assertEqual(rc, 0, out)
        self.assertIn("Truth (owner-only): the demo is ready now",
                      out)

    def test_stop_unknown_is_an_error(self):
        rc, out = self._run("stop", "no such task")
        self.assertEqual(rc, 1, out)
        self.assertIn("no standing task", out.lower())


if __name__ == "__main__":
    unittest.main()
