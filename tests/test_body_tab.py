"""Tests for the Robot Body tab (V40.11, Wave C).

Headless where possible is not possible here: the tab is a real
ttk.Notebook page, so every test builds the app and skips plainly
when there is no display — run under Xvfb (xvfb-run) to prove it
live, like the other GUI smoke tests in test_gui.py.

All body work runs against the simulated FakeBodyLink — no real
hardware, no real network. Disk writes (ledger, profiles,
demonstrations, safety log) are redirected to a temp dir so the
tests never touch the live self/ tree.
"""

import sys
import tkinter as tk
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from gui import app as appmod
from gui import switches_info
from gui.app import WrenGui
from tools import action_ledger as ledger_mod
from tools import body_learn as learn_mod
from tools import body_profile as profile_mod
from tools import body_safety as safety_mod

REMOTE_LINE = "Wren can control any robot body from toy to industrial."


# --- one shared app for the module (building it takes seconds) ------

@pytest.fixture(scope="module")
def body_app(tmp_path_factory):
    """A live WrenGui with every body disk write redirected to tmp
    and the body switches ON. Restores everything on teardown."""
    tmp = tmp_path_factory.mktemp("body-tab")
    switch_state = {"body_control": True, "body_learning": True}

    # Neuter the two startup paths that start a real 8B server when
    # the event loop is pumped (conftest neuters the model load
    # per-test, but this app is built once in a module fixture —
    # before any per-test neuter runs — and the bound after()
    # callback is fixed at __init__ time, so the neuter must be
    # in place BEFORE WrenGui(root)). The resume announcement is
    # the second one: __init__ phrases a half-finished job with
    # the brain, which starts a server too. Both are covered by
    # their own suites; this suite tests the Body tab, not them.
    saved_app = {}
    saved_app["startup_load"] = appmod.WrenGui._startup_load_models
    saved_app["announce_resume"] = appmod.WrenGui._announce_resume
    appmod.WrenGui._startup_load_models = lambda self: None
    appmod.WrenGui._announce_resume = lambda self, job: None

    saved = {}
    saved["read_switches"] = switches_info.read_switches
    saved["ledger_base"] = ledger_mod.BASE
    saved["profile_body_dir"] = profile_mod.BODY_DIR
    saved["learn_base"] = learn_mod.BASE
    saved["learn_gate"] = learn_mod.human_present_gate
    saved["learn_switches"] = learn_mod._switches

    def _read_switches(*_a, **_k):
        out = dict(switches_info._DEFAULTS)
        out.update(switch_state)
        return out

    switches_info.read_switches = _read_switches
    ledger_mod.BASE = tmp
    profile_mod.BODY_DIR = tmp / "self" / "body"
    learn_mod.BASE = tmp
    learn_mod.human_present_gate = lambda: True
    learn_mod._switches = lambda base=None, switches=None: {
        "body_control": bool(switch_state.get("body_control")),
        "body_learning": bool(switch_state.get("body_learning"))}

    try:
        root = tk.Tk()
    except tk.TclError as e:
        appmod.WrenGui._startup_load_models = \
            saved_app["startup_load"]
        appmod.WrenGui._announce_resume = saved_app["announce_resume"]
        switches_info.read_switches = saved["read_switches"]
        ledger_mod.BASE = saved["ledger_base"]
        profile_mod.BODY_DIR = saved["profile_body_dir"]
        learn_mod.BASE = saved["learn_base"]
        learn_mod.human_present_gate = saved["learn_gate"]
        learn_mod._switches = saved["learn_switches"]
        pytest.skip("no display for the GUI smoke test (%s)" % e)
    try:
        root.withdraw()
        app = WrenGui(root)
        root.update_idletasks()
        app._body_use_fake = True
        yield {"app": app, "root": root, "tmp": tmp,
               "switches": switch_state}
    finally:
        # No wait_for_background_threads here: a pre-existing
        # startup worker in this app waits on a brain server that
        # never comes up here, and joining it just burns the
        # timeout per stuck thread. The workers are daemon threads;
        # destroying the root is the teardown.
        try:
            root.destroy()
        except tk.TclError:
            pass
        appmod.WrenGui._startup_load_models = \
            saved_app["startup_load"]
        appmod.WrenGui._announce_resume = saved_app["announce_resume"]
        switches_info.read_switches = saved["read_switches"]
        ledger_mod.BASE = saved["ledger_base"]
        profile_mod.BODY_DIR = saved["profile_body_dir"]
        learn_mod.BASE = saved["learn_base"]
        learn_mod.human_present_gate = saved["learn_gate"]
        learn_mod._switches = saved["learn_switches"]


@pytest.fixture(autouse=True)
def reset_body_state(body_app):
    """Each test starts detached, stop cleared, switches ON, and
    on the XLeRobot template — so tests never depend on each
    other's body state."""
    app = body_app["app"]
    body_app["switches"]["body_control"] = True
    body_app["switches"]["body_learning"] = True
    try:
        safety_mod.set_human_present(True)
        safety_mod.clear_estop()
    except Exception:
        pass
    try:
        app._body_detach()
    except Exception:
        pass
    app._body_estop_latched = False
    try:
        app._body_clear_stop_btn.configure(state="disabled")
    except Exception:
        pass
    app._body_pick_var.set("XLeRobot")
    app._body_load_template()
    body_app["root"].update_idletasks()
    yield
    try:
        app._body_detach()
    except Exception:
        pass


def _tab_texts(app):
    """Every widget's text on the Robot Body tab, for plain-words
    assertions — including labels driven by StringVars."""
    texts = []
    try:
        for widget in app._body_tab.winfo_children():
            texts.extend(_widget_texts(widget))
    except Exception:
        pass
    for var_name in ("_body_status_var", "_body_caps_var",
                     "_body_doing_var", "_body_people_var",
                     "_body_teach_var", "_body_joint_result_var",
                     "_body_change_var"):
        try:
            texts.append(getattr(app, var_name).get())
        except Exception:
            pass
    return texts


def _widget_texts(widget):
    out = []
    try:
        text = widget.cget("text")
        if text:
            out.append(text)
    except Exception:
        pass
    try:
        if isinstance(widget, tk.Text):
            out.append(widget.get("1.0", "end"))
    except Exception:
        pass
    try:
        for child in widget.winfo_children():
            out.extend(_widget_texts(child))
    except Exception:
        pass
    return out


def _tab_titles(app):
    return [app.notebook.tab(i, "text")
            for i in range(app.notebook.index("end"))]


# --- the tab itself --------------------------------------------------

def test_robot_body_tab_exists_and_is_after_models(body_app):
    app = body_app["app"]
    titles = _tab_titles(app)
    assert "Robot Body" in titles
    assert titles.index("Robot Body") == titles.index("Models") + 1
    assert app._body_tab is not None


def test_remote_control_line_is_visible_on_tab(body_app):
    """Bunny Dec 8: the tab says plainly that Wren can control
    any robot body from toy to industrial."""
    app = body_app["app"]
    texts = _tab_texts(app)
    assert any(REMOTE_LINE in t for t in texts), texts
    assert app._body_status_var.get()  # status line exists too


def test_tab_bar_fits_all_titles_at_default_size(body_app):
    """Every tab title is present, non-empty, and the bar holds
    them all at the default 980x720 window: the width the titles
    need (measured with the real tab font and padding) fits inside
    the real notebook width. ttk.Notebook clips overflow tabs
    silently, so the measured width is the check."""
    from tkinter import font as tkfont
    app = body_app["app"]
    root = body_app["root"]
    root.deiconify()
    root.geometry("980x720")
    root.update_idletasks()
    root.update()
    try:
        titles = _tab_titles(app)
        assert len(titles) == 14, titles
        assert all(t.strip() for t in titles), titles
        style = appmod.ttk.Style()
        tab_font = getattr(app, "_tab_font", None)
        if tab_font is None:
            font = style.lookup("TNotebook.Tab", "font")
            tab_font = tkfont.Font(font=font) if font else tkfont.Font(
                name="TkDefaultFont")
        padding = style.lookup("TNotebook.Tab", "padding") or (3, 2)
        if isinstance(padding, str):
            padding = tuple(int(v) for v in padding.split())
        pad_x = padding[0] if isinstance(padding, (list, tuple)) \
            else 3
        needed = sum(tab_font.measure(t) + 2 * pad_x + 2
                     for t in titles)
        available = app.notebook.winfo_width()
        assert available >= 980 - 4, available
        assert needed <= available, (
            "tab bar needs %d px but the notebook is %d px — "
            "the last tabs would be clipped off" % (needed, available))
    finally:
        root.withdraw()


def test_stop_button_exists_and_calls_estop(body_app):
    """STOP latches the stop in the tab AND in the safety module,
    says so in the status line, and Clear stop (pressed by the
    human at the PC) unlatches both."""
    app = body_app["app"]
    assert app._body_stop_btn.cget("text") == "STOP"
    assert app._body_stop_btn.cget("bg") == "#cc0000"
    app._body_attach_now()
    app._body_stop_btn.invoke()
    assert app._body_estop_latched is True
    assert safety_mod.is_estop_latched() is True
    assert "STOPPED" in app._body_status_var.get()
    # A latched stop refuses moves.
    assert "STOP is latched" in app._body_test_joint("shoulder_pan")
    # Clear stop: the human pressing it is the presence confirm.
    app._body_clear_stop_btn.invoke()
    assert app._body_estop_latched is False
    assert safety_mod.is_estop_latched() is False
    assert "STOPPED" not in app._body_status_var.get()


def test_stop_latches_with_no_body_attached(body_app):
    """STOP works even with no link — the latch alone stops every
    later move, and Attach refuses while it is latched."""
    app = body_app["app"]
    app._body_stop()
    assert app._body_estop_latched is True
    assert safety_mod.is_estop_latched() is True
    res = app._body_attach_now()
    assert res.get("ok") is False
    assert res.get("reason") == "stop latched"
    assert app._body_clear_stop() is True
    assert app._body_estop_latched is False


# --- status + attach -------------------------------------------------

def test_status_line_updates_not_attached_to_attached(body_app):
    app = body_app["app"]
    assert app._body_status_var.get() == "Not attached"
    res = app._body_attach_now()
    assert res.get("ok") is True, res
    status = app._body_status_var.get()
    assert "Attached to XLeRobot" in status, status
    assert "heartbeat alive" in status, status
    assert "body control ON" in status, status
    assert app._body_link is not None
    link_status = app._body_link.status()
    assert link_status.get("attached") is True
    assert link_status.get("battery_percent") is not None
    app._body_detach()
    assert app._body_status_var.get() == "Not attached"
    assert app._body_link is None


def test_attach_button_in_thread_lands(body_app):
    """The Attach button (threaded, like the other long jobs)
    lands and the status line follows. The wait drives the event
    loop: _run_in_thread reports back through after(), so joining
    threads is not enough — and a pre-existing startup worker in
    this app waits on a brain server that never comes up here,
    so wait_for_background_threads would sit on it instead."""
    import time
    app = body_app["app"]
    root = body_app["root"]
    app._body_attach_btn.invoke()
    deadline = time.time() + 30
    while app._body_link is None and time.time() < deadline:
        root.update()
        time.sleep(0.05)
    assert app._body_link is not None
    assert "Attached to XLeRobot" in app._body_status_var.get()


def test_body_control_off_disables_attach(body_app):
    """OFF means cannot use: Attach does nothing and the tab says
    so in plain words."""
    app = body_app["app"]
    body_app["switches"]["body_control"] = False
    assert app._body_control_on() is False
    res = app._body_attach_now()
    assert res.get("ok") is False
    assert res.get("reason") == "body_control off"
    assert app._body_link is None
    assert "Body control is OFF" in app._body_status_var.get()


def test_connection_lost_line_when_link_drops(body_app):
    """A dropped link reads as lost — the body stopped itself —
    not as still attached."""
    app = body_app["app"]
    app._body_attach_now()
    app._body_link.simulate_drop()
    app._body_refresh_status()
    assert "Connection lost" in app._body_status_var.get()
    assert "stopped itself" in app._body_status_var.get()


# --- profile editor --------------------------------------------------

def test_profile_editor_loads_known_body_templates(body_app):
    """Picking a known body fills the editor from its template:
    SO-101 is one arm, XLeRobot is two arms + wheels + head."""
    app = body_app["app"]
    app._body_pick_var.set("SO-101 arm")
    app._body_load_template()
    assert app._body_name_var.get() == "SO-101"
    joints = app._body_joints(app._body_profile)
    names = [j.get("name") for _l, j in joints]
    assert "shoulder_pan" in names
    assert "elbow" in names
    assert len(names) == 5, names
    app._body_pick_var.set("XLeRobot")
    app._body_load_template()
    assert app._body_name_var.get() == "XLeRobot"
    joints = app._body_joints(app._body_profile)
    names = [j.get("name") for _l, j in joints]
    assert names.count("shoulder_pan") == 2, names
    assert "neck_pan" in names and "neck_tilt" in names
    assert "wheels" in app._body_caps_var.get() or \
        "drive" in app._body_caps_var.get(), app._body_caps_var.get()
    assert "camera" in app._body_caps_var.get()
    # One Test button per joint in the profile.
    buttons = [c for c in app._body_joint_frame.winfo_children()
               if c.cget("text").startswith("Test ")]
    assert len(buttons) == len(joints), (
        len(buttons), len(joints))


def test_new_body_has_the_six_field_minimum(body_app):
    app = body_app["app"]
    app._body_pick_var.set("New body")
    app._body_load_template()
    profile = app._body_profile
    assert profile.get("name") == "New body"
    assert profile.get("connection", {}).get("type") == "fake"
    assert profile.get("safety", {}).get(
        "max_tool_speed_mm_s") == 100
    assert profile.get("safety", {}).get("max_grip_force_n") == 5
    assert profile.get("safety", {}).get("max_joint_step_deg") == 15
    assert app._body_joints(profile) == []


def test_save_profile_records_safety_change(body_app):
    """Changing a safety limit asks 'are you sure?' and records
    who changed it and when; the saved file carries the change."""
    app = body_app["app"]
    app._body_confirm = lambda *a: True
    app._body_grip_var.set("4")
    assert app._body_save_profile() is True
    saved = body_app["tmp"] / "self" / "body" / "xlerobot" \
        / "profile.json"
    assert saved.is_file()
    import json
    data = json.loads(saved.read_text(encoding="utf-8"))
    assert data["safety"]["max_grip_force_n"] == 4.0
    changes = data.get("changes") or []
    assert changes, "safety change was not recorded"
    assert changes[-1]["field"] == "max_grip_force_n"
    assert changes[-1]["old"] == 5
    assert changes[-1]["new"] == 4.0
    assert changes[-1]["by"] == "owner"
    assert changes[-1]["when"]
    assert "max_grip_force_n" in app._body_change_var.get()


def test_save_profile_cancel_keeps_old_limit(body_app):
    """Answering 'no' to 'are you sure?' leaves the old limit in
    place — in the editor and on disk (the file is byte-identical
    to before, whether or not an earlier test saved one)."""
    import json
    app = body_app["app"]
    app._body_confirm = lambda *a: False
    saved = body_app["tmp"] / "self" / "body" / "xlerobot" \
        / "profile.json"
    before = saved.read_bytes() if saved.is_file() else None
    app._body_grip_var.set("9")
    assert app._body_save_profile() is False
    assert app._body_grip_var.get() == "5"
    after = saved.read_bytes() if saved.is_file() else None
    assert after == before, "a cancelled save still wrote the profile"
    if after is not None:
        assert json.loads(after)["safety"]["max_grip_force_n"] != 9


# --- test one joint + diagram ----------------------------------------

def test_test_one_joint_moves_and_reports(body_app):
    """One joint moves a few degrees slowly and back; the tab
    shows commanded vs reported."""
    app = body_app["app"]
    res = app._body_attach_now()
    assert res.get("ok") is True, res
    result = app._body_test_joint("shoulder_pan")
    assert "shoulder_pan: commanded 5° → reported 5°" in result, \
        result
    assert "back home" in result
    # The joint is back at home afterwards.
    angles = app._body_joint_angles()
    assert angles.get("shoulder_pan") == 0
    # The diagram drew the joints at their angles.
    app._body_draw_diagram()
    items = app._body_diagram.find_all()
    assert len(items) > 5, "diagram drew nothing"


def test_test_one_joint_needs_attach(body_app):
    app = body_app["app"]
    result = app._body_test_joint("shoulder_pan")
    assert "Not attached" in result


def test_test_one_joint_picks_the_named_limb_not_the_first_match(body_app):
    """V40.12 fix (s0 Tab reachability follow-up): two limbs share
    a joint name, but their homes differ — testing the right
    arm's shoulder_pan must command the RIGHT arm's target
    (home 10 + 5 = 15°), not the left arm's (home 0 + 5 = 5°).
    Before the fix, _body_test_joint took the first name match,
    so every same-named button moved the same (first) joint."""
    app = body_app["app"]
    app._body_attach_now()
    app._body_profile = {
        "format": "wren-body-profile", "version": 1,
        "name": "twins", "kind": "wheeled-dual-arm",
        "limbs": [
            {"name": "left_arm", "kind": "arm", "joints": [
                {"name": "shoulder_pan", "servo_id": 1,
                 "min_deg": -90, "max_deg": 90, "home_deg": 0}]},
            {"name": "right_arm", "kind": "arm", "joints": [
                {"name": "shoulder_pan", "servo_id": 6,
                 "min_deg": -90, "max_deg": 90, "home_deg": 10}]},
        ],
        "safety": {"max_tool_speed_mm_s": 100,
                   "max_grip_force_n": 5, "max_joint_step_deg": 15},
    }
    right = app._body_test_joint("shoulder_pan", limb="right_arm")
    assert "commanded 15°" in right, right
    left = app._body_test_joint("shoulder_pan", limb="left_arm")
    assert "commanded 5°" in left, left
    # Without a limb, the old first-match behaviour still holds
    # (older callers, tests) — it picks the left arm's target.
    plain = app._body_test_joint("shoulder_pan")
    assert "commanded 5°" in plain, plain


def test_go_home_returns_joints_home(body_app):
    app = body_app["app"]
    app._body_attach_now()
    app._body_test_joint("elbow")
    assert app._body_go_home() is True
    angles = app._body_joint_angles()
    assert angles.get("elbow") == 90  # XLeRobot elbow home


# --- teach me + learned ----------------------------------------------

def test_teach_me_records_a_demonstration(body_app):
    """Teach me records while the owner moves the arm; Done saves
    a demonstration file with real frames."""
    app = body_app["app"]
    app._body_confirm = lambda *a: True
    assert app._body_save_profile() is True
    app._body_attach_now()
    assert app._body_teach_toggle() == "recording"
    assert "Move the arm now" in app._body_teach_var.get()
    # Two live ticks collect real joint frames.
    app._body_refresh_tick()
    app._body_refresh_tick()
    assert len(app._body_teach_frames) >= 1
    saved = app._body_teach_toggle()
    assert "Saved demonstration" in saved, saved
    demos = list((body_app["tmp"] / "self" / "body" / "xlerobot"
                  / "learned" / "demonstrations").glob("*.json"))
    assert len(demos) == 1, demos
    import json
    data = json.loads(demos[0].read_text(encoding="utf-8"))
    assert data["frame_count"] >= 1
    assert "shoulder_pan" in data["frames"][0]["joints"]


def test_teach_me_needs_attach(body_app):
    app = body_app["app"]
    assert app._body_teach_toggle() == ""
    assert "Not attached" in app._body_teach_var.get()


def test_learned_scorecard_shows_from_episodes(body_app):
    """What Wren has learned shows a per-skill scorecard from
    real episodes, in plain words."""
    app = body_app["app"]
    for _i in range(3):
        entry = learn_mod.record_episode(
            "xlerobot",
            {"skill": "wave", "command": {"joints": {}},
             "observed": {"joints": {}}, "success": True,
             "miss_mm": 8, "time_s": 2.0, "smoothness": 0.9},
            switches={"body_control": True, "body_learning": True})
        assert entry.get("id"), entry
    text = app._body_refresh_learned()
    assert "wave" in text, text
    assert "3 tries" in text, text
    assert "average miss 8 mm" in text, text


# --- movement log + people -------------------------------------------

def test_movement_log_lists_attach_newest_first(body_app):
    app = body_app["app"]
    app._body_attach_now()
    app._body_test_joint("shoulder_pan")
    text = app._body_refresh_log()
    assert "attach" in text.lower(), text
    assert "test joint" in text.lower(), text
    lines = [l for l in text.splitlines() if l.strip()]
    assert len(lines) >= 2


def test_people_session_introduce_and_forget(body_app):
    """Session-only people: introduce the owner, see them listed,
    forget everyone at the end of the session."""
    app = body_app["app"]
    app._body_person_var.set("Bunny")
    app._body_person_owner_var.set(True)
    assert app._body_introduce_person() is True
    label = app._body_refresh_people_label()
    assert "Bunny (owner)" in label, label
    app._body_person_var.set("Violet")
    app._body_person_owner_var.set(False)
    assert app._body_introduce_person() is True
    label = app._body_refresh_people_label()
    assert "Violet" in label
    app._body_forget_people()
    assert "No one introduced" in app._body_people_var.get()
