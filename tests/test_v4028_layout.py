"""V40.28 Tier 4 layout: history docs moved, not-live modules
labelled honestly, initiative/reach-out switch wording,
switch-default drift guard, packaging exclusion note, and the
version bump. Text/AST checks only — no main/gui import, no
brain, no network."""

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

NOT_LIVE = ("body_sim", "body_task_learn", "connected_systems",
            "nvda", "owner_item", "reach_out", "tool_calls")


def _text(rel):
    return (ROOT / rel).read_text(encoding="utf-8", errors="ignore")


def test_no_stale_patch_or_tests_docs_at_root():
    stale = sorted(p.name for p in ROOT.glob("PATCH_*.md"))
    stale += sorted(p.name for p in ROOT.glob("TESTS_*.md"))
    assert stale == []
    # Current docs stay at the root.
    for name in ("README.md", "INSTALL-README.md",
                 "SWITCHES_AND_FEATURES.md", "LICENSE"):
        assert (ROOT / name).is_file(), name


def test_history_docs_present_with_index():
    hist = ROOT / "docs" / "history"
    names = sorted(p.name for p in hist.glob("*.md"))
    assert "README.md" in names
    assert any(n.startswith("PATCH_") for n in names)
    assert any(n.startswith("TESTS_") for n in names)
    index = _text("docs/history/README.md")
    for name in names:
        if name != "README.md":
            assert name in index, name


def test_refs_point_at_history_not_root():
    # Every PATCH_/TESTS_ reference in current docs/code we own
    # must carry the docs/history/ prefix. (tools/brain.py is
    # another worker's file this tier and is excluded here.)
    checked = ["README.md", "MODEL_GUIDE.md", "tools/tracker.py",
               "tools/work_backup.py", "tools/watch_learn.py",
               "tools/runner.py", "tools/ollama.py",
               "tests/test_multimodel.py", "tests/test_slots.py"]
    for rel in checked:
        for match in re.finditer(r"(?:PATCH|TESTS)_[A-Z0-9_]+\.md",
                                 _text(rel)):
            start = max(0, match.start() - len("docs/history/"))
            assert _text(rel)[start:match.start()] == \
                "docs/history/", (rel, match.group(0))


def test_not_live_modules_labelled_in_code_and_docs():
    switches = _text("SWITCHES_AND_FEATURES.md")
    assert "Built but not live yet" in switches
    for mod in NOT_LIVE:
        assert "tools/%s.py" % mod in switches, mod
        head = _text("tools/%s.py" % mod)[:400]
        assert ("NOT LIVE YET" in head
                or "TESTS ONLY" in head), mod


def test_no_live_caller_claims_for_not_live_modules():
    # The honesty label must stay true: main/gui/chat do not
    # import these modules. If a future tier wires one in, this
    # test failing is the signal to update the labels too.
    live = ""
    for rel in ("main.py", "gui/app.py", "gui/chat.py"):
        if (ROOT / rel).is_file():
            live += _text(rel)
    for mod in NOT_LIVE:
        assert not re.search(
            r"(from tools import[^\n]*\b%s\b|import %s\b|"
            r"tools\.%s\b)" % (mod, mod, mod), live), mod


def test_reach_out_and_initiative_switch_honesty():
    info = _text("gui/switches_info.py")
    assert "NOT LIVE YET" in info
    assert "turning this on by itself sends nothing" in info
    assert "not a general engine" in info
    help_text = _text("tools/feature_help.py")
    assert "not live yet and no switch makes them run" in help_text
    assert "no live part proposes a reach-out yet" in help_text
    switches = _text("SWITCHES_AND_FEATURES.md")
    assert "turning the switch on by" in switches
    assert "itself sends nothing" in switches


def _defaults(rel, name):
    tree = ast.parse(_text(rel))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                getattr(t, "id", "") == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError("%s not found in %s" % (name, rel))


def test_switch_defaults_do_not_drift():
    # No single registry home yet (needs main.py); until then
    # the two copies must match, except gui-only "multimodel".
    main_defaults = _defaults("main.py", "_DEFAULT_SWITCHES")
    gui_defaults = _defaults("gui/switches_info.py", "_DEFAULTS")
    assert set(gui_defaults) - set(main_defaults) == {"multimodel"}
    assert set(main_defaults) - set(gui_defaults) == set()
    for key, value in main_defaults.items():
        assert gui_defaults[key] == value, key
    assert main_defaults["initiative"] is False
    assert main_defaults["reach_out"] is False


def test_version_bumped_to_40_28():
    assert 'VERSION = "Wren V40.28"' in _text("main.py")
    assert 'DEFAULT_VERSION = "Wren V40.28"' in \
        _text("gui/licenses.py")
    assert "Wren installer -- Wren V40.28 --" in _text("install.py")
    assert _text("README.md").startswith("# Wren V40.28")
    assert "# Wren V40.28" in _text("INSTALL-README.md")
    assert "V40.28" in _text("SWITCHES_AND_FEATURES.md")[:600]
    # Historical V40.27 changelog mentions are kept on purpose.
    assert "Plain-language asks (V40.27)" in _text("README.md")


def test_builder_note_excludes_projects_personal():
    note = (ROOT.parent / "v40.28-build"
            / "BUILDER-NOTES-v40.28.md")
    if not note.is_file():
        pytest.skip("builder note lives outside the shipped tree")
    text = note.read_text(encoding="utf-8")
    assert '"personal"' in text
    assert "projects/personal/" in text
    assert "must never ship" in text
    assert '"docs"' in text  # docs/history ships, refs resolve
