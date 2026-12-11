"""Wren update button (V40.15, Bunny Dec 11).

Door facts only: version comparison, the switch gate (OFF
means no network call at all), offline / rate-limit /
malformed handling, picking the right download, a stopped
or incomplete download leaving nothing half-finished, and —
the critical one — an update cycle preserving Wren's memory,
self, personality and standing tasks byte for byte even when
the zip tries to overwrite them.
"""

import hashlib
import inspect
import io
import json
import sys
import threading
import urllib.error
import zipfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from tools import update_check as upd

ON = {"master": True, "network": True, "web": True}


def _release(tag="v40.16", assets=None, body="## What's new\n"
             "Standing tasks and an **update button**."):
    if assets is None:
        assets = [
            {"name": "wren-v40.16-all-in-one.zip", "size": 100,
             "browser_download_url":
                 "https://github.com/bunnyxoii/wren/releases/"
                 "download/v40.16/wren-v40.16-all-in-one.zip"},
            {"name": "wren-v40.16-pc-linux.zip", "size": 200,
             "browser_download_url":
                 "https://github.com/bunnyxoii/wren/releases/"
                 "download/v40.16/wren-v40.16-pc-linux.zip"},
            {"name": "wren-v40.16-pc-windows.zip", "size": 300,
             "browser_download_url":
                 "https://github.com/bunnyxoii/wren/releases/"
                 "download/v40.16/wren-v40.16-pc-windows.zip"},
        ]
    return {"tag_name": tag, "name": "Wren " + tag,
            "body": body,
            "html_url": "https://github.com/bunnyxoii/wren/"
                        "releases/tag/" + tag,
            "assets": assets}


def _opener(payload, calls=None):
    def open_url(url, timeout):
        if calls is not None:
            calls.append(url)
        return io.BytesIO(json.dumps(payload).encode())
    return open_url


# -- version parsing / comparison -----------------------------

def test_parse_version_shapes():
    assert upd.parse_version("Wren V40.14") == (40, 14)
    assert upd.parse_version("v40.15") == (40, 15)
    assert upd.parse_version("40.15.1") == (40, 15, 1)
    assert upd.parse_version("v40") is None
    assert upd.parse_version("latest") is None
    assert upd.parse_version("") is None
    assert upd.parse_version(None) is None


def test_compare_versions():
    assert upd.compare_versions((40, 14), (40, 15)) == -1
    assert upd.compare_versions((40, 15), (40, 15)) == 0
    assert upd.compare_versions((40, 15), (40, 14)) == 1
    assert upd.compare_versions((40, 15), (40, 15, 1)) == -1
    assert upd.compare_versions((41, 0), (40, 99)) == 1


# -- the switch gate: OFF means no network call ---------------

def test_blocked_when_network_off_makes_no_call():
    calls = []
    result = upd.check_for_updates(
        "Wren V40.15",
        switches={"master": True, "network": False,
                  "web": True},
        opener=_opener(_release(), calls))
    assert result["status"] == "blocked"
    assert result["blockers"] == ["Network"]
    assert calls == []
    assert "OFF" in result["message"]


def test_blocked_when_web_off_and_master_off():
    calls = []
    result = upd.check_for_updates(
        "Wren V40.15",
        switches={"master": False, "network": True,
                  "web": False},
        opener=_opener(_release(), calls))
    assert result["status"] == "blocked"
    assert result["blockers"] == ["Master", "Web"]
    assert calls == []


def test_network_defaults_off_so_plain_check_is_blocked():
    # Missing keys take the real defaults: network OFF.
    result = upd.check_for_updates(
        "Wren V40.15", switches={},
        opener=_opener(_release()))
    assert result["status"] == "blocked"
    assert "Network" in result["blockers"]


# -- check outcomes --------------------------------------------

def test_up_to_date_message():
    result = upd.check_for_updates(
        "Wren V40.15", switches=ON,
        opener=_opener(_release(tag="v40.15")))
    assert result["status"] == "up_to_date"
    assert "up to date" in result["message"]
    assert "V40.15" in result["message"]


def test_ahead_of_github_message():
    result = upd.check_for_updates(
        "Wren V40.15", switches=ON,
        opener=_opener(_release(tag="v40.14")))
    assert result["status"] == "ahead"
    assert "newer than" in result["message"]


def test_update_available_picks_system_file_and_notes():
    result = upd.check_for_updates(
        "Wren V40.15", switches=ON, system="Linux",
        opener=_opener(_release()))
    assert result["status"] == "update_available"
    assert result["latest_label"] == "V40.16"
    # An update prefers the small all-in-one program zip;
    # this PC already has its setup and models.
    assert result["asset"]["name"] == \
        "wren-v40.16-all-in-one.zip"
    assert "all-in-one" in result["guidance"]
    assert "memory" in result["guidance"]
    # Notes are plain words: markdown markers stripped.
    assert "What's new" in result["notes"]
    assert "**" not in result["notes"]
    assert "##" not in result["notes"]


def test_update_available_windows_and_installer_fallback():
    result = upd.check_for_updates(
        "Wren V40.15", switches=ON, system="Windows",
        opener=_opener(_release()))
    assert result["asset"]["name"].endswith("all-in-one.zip")
    # No all-in-one in the release: the per-system build.
    installers = _release(assets=_release()["assets"][1:])
    result = upd.check_for_updates(
        "Wren V40.15", switches=ON, system="Linux",
        opener=_opener(installers))
    assert result["asset"]["name"] == \
        "wren-v40.16-pc-linux.zip"
    assert "Linux" in result["guidance"]
    result = upd.check_for_updates(
        "Wren V40.15", switches=ON, system="Windows",
        opener=_opener(installers))
    assert result["asset"]["name"] == \
        "wren-v40.16-pc-windows.zip"


def test_offline_is_plain_and_retries_then_stops():
    calls = []

    def dead(url, timeout):
        calls.append(url)
        raise urllib.error.URLError("no route to host")

    result = upd.check_for_updates(
        "Wren V40.15", switches=ON, opener=dead,
        sleep=lambda _s: None)
    assert result["status"] == "error"
    assert result["kind"] == "offline"
    assert "offline" in result["message"]
    assert "Nothing was changed" in result["message"]
    assert len(calls) == 3  # bounded transient retry


def test_rate_limit_stops_without_retry():
    calls = []

    def limited(url, timeout):
        calls.append(url)
        raise urllib.error.HTTPError(url, 403, "rate limit",
                                     {}, None)

    result = upd.check_for_updates(
        "Wren V40.15", switches=ON, opener=limited,
        sleep=lambda _s: None)
    assert result["status"] == "error"
    assert result["kind"] == "rate_limited"
    assert len(calls) == 1


def test_malformed_release_data():
    def garbage(url, timeout):
        return io.BytesIO(b"not json at all")

    result = upd.check_for_updates(
        "Wren V40.15", switches=ON, opener=garbage)
    assert result["status"] == "error"
    assert result["kind"] == "malformed"

    result = upd.check_for_updates(
        "Wren V40.15", switches=ON,
        opener=_opener(_release(tag="nightly")))
    assert result["status"] == "error"
    assert result["kind"] == "malformed"


def test_unreadable_own_version():
    result = upd.check_for_updates(
        "Wren", switches=ON, opener=_opener(_release()))
    assert result["status"] == "error"
    assert "own version" in result["message"]


# -- download ---------------------------------------------------

def _asset(name="wren-v40.16-pc-linux.zip", size=5):
    return {"name": name, "size": size,
            "url": "https://github.com/bunnyxoii/wren/"
                   "releases/download/v40.16/" + name}


def test_download_success_and_ledger(tmp_path):
    seen = []
    result = upd.download_update(
        _asset(), base=tmp_path,
        opener=lambda url, timeout: io.BytesIO(b"12345"),
        progress=lambda d, t: seen.append((d, t)))
    assert result["status"] == "downloaded"
    assert Path(result["path"]).read_bytes() == b"12345"
    assert seen and seen[-1] == (5, 5)
    ledger = json.loads(
        (tmp_path / "self" / "action_ledger.json")
        .read_text())
    assert ledger[-1]["action"] == "update_download"
    assert ledger[-1]["outcome"] == "ok"


def test_download_rejects_non_github_host(tmp_path):
    asset = _asset()
    asset["url"] = "https://example.com/evil.zip"
    result = upd.download_update(
        asset, base=tmp_path,
        opener=lambda url, timeout: io.BytesIO(b"12345"))
    assert result["status"] == "error"
    assert not (tmp_path / "downloads").exists()


def test_download_incomplete_throws_partial_away(tmp_path):
    result = upd.download_update(
        _asset(size=99), base=tmp_path,
        opener=lambda url, timeout: io.BytesIO(b"12345"))
    assert result["status"] == "error"
    assert "incomplete" in result["message"]
    assert list((tmp_path / "downloads").iterdir()) == []


def test_download_stop_leaves_nothing(tmp_path):
    cancel = threading.Event()
    cancel.set()
    result = upd.download_update(
        _asset(), base=tmp_path, cancel_event=cancel,
        opener=lambda url, timeout: io.BytesIO(b"12345"))
    assert result["status"] == "error"
    assert result["kind"] == "cancelled"
    assert list((tmp_path / "downloads").iterdir()) == []


# -- install: preserve the person -------------------------------

def _hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _tree(tmp_path):
    (tmp_path / "self").mkdir()
    (tmp_path / "gui").mkdir()
    (tmp_path / "main.py").write_text("VERSION = 'old'\n")
    (tmp_path / "gui" / "app.py").write_text("# old gui\n")
    (tmp_path / "self" / "memories.json").write_text(
        '{"memories": ["Bunny is my person"]}')
    (tmp_path / "self" / "SELF.md").write_text(
        "I am Wren. I remember who matters to me.")
    (tmp_path / "self" / "standing_tasks.json").write_text(
        json.dumps({"tasks": [{"id": 1, "kind": "cover_story",
                               "status": "active"}]}))
    (tmp_path / "self" / "switches.json").write_text(
        '{"master": true, "network": false}')
    (tmp_path / "self" / "selfvoice.json").write_text(
        '{"voice": "my own"}')
    return tmp_path


def _update_zip(tmp_path, wrapper=False):
    path = tmp_path / "update.zip"
    prefix = "wren-v40.16/" if wrapper else ""
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(prefix + "main.py", "VERSION = 'new'\n")
        zf.writestr(prefix + "gui/app.py", "# new gui\n")
        zf.writestr(prefix + "tools/new_tool.py", "# new\n")
        # A hostile/buggy zip trying to overwrite the person:
        zf.writestr(prefix + "self/memories.json",
                    '{"memories": []}')
        zf.writestr(prefix + "self/standing_tasks.json",
                    '{"tasks": []}')
        zf.writestr(prefix + "self/SELF.md", "I am nobody.")
        zf.writestr("../escape.py", "evil")
    return path


def test_update_preserves_memory_self_and_standing_tasks(
        tmp_path):
    base = _tree(tmp_path)
    protected = [base / "self" / name for name in
                 ("memories.json", "SELF.md",
                  "standing_tasks.json", "switches.json",
                  "selfvoice.json")]
    before = {p.name: _hash(p) for p in protected}
    result = upd.apply_update_zip(
        _update_zip(tmp_path), base=base,
        version_label="V40.16")
    assert result["status"] == "installed", result
    # Program files really updated.
    assert "new" in (base / "main.py").read_text()
    assert "new gui" in (base / "gui" / "app.py").read_text()
    assert (base / "tools" / "new_tool.py").is_file()
    # The person is byte-for-byte untouched.
    for p in protected:
        assert _hash(p) == before[p.name], p.name
    assert result["skipped_protected"] == 3
    # No traversal escape.
    assert not (tmp_path.parent / "escape.py").exists()
    # Old program files backed up for rollback.
    backup = Path(result["backup_dir"])
    assert "old" in (backup / "main.py").read_text()
    # Recorded in the ledger (itself under self/, appended
    # by the ledger — the one sanctioned self/ write).
    ledger = json.loads(
        (base / "self" / "action_ledger.json").read_text())
    assert ledger[-1]["action"] == "update_install"


def test_update_wrapper_folder_zip(tmp_path):
    base = _tree(tmp_path)
    result = upd.apply_update_zip(
        _update_zip(tmp_path, wrapper=True), base=base,
        version_label="V40.16")
    assert result["status"] == "installed", result
    assert "new" in (base / "main.py").read_text()
    assert "Bunny" in (base / "self" / "memories.json") \
        .read_text()


def test_non_wren_zip_installs_nothing(tmp_path):
    base = _tree(tmp_path)
    path = tmp_path / "random.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("hello.txt", "hi")
    result = upd.apply_update_zip(path, base=base)
    assert result["status"] == "error"
    assert "old" in (base / "main.py").read_text()


# -- GUI wiring ---------------------------------------------------

def test_gui_has_update_button_and_confirmed_steps():
    from gui.app import WrenGui
    src = inspect.getsource(WrenGui._build_licenses)
    assert 'text="Check for updates"' in src
    assert 'text="Download update"' in src
    assert 'text="Stop download"' in src
    assert 'text="Install downloaded update"' in src
    # Stopping is named alongside its safety, plainly.
    assert "Stopping a download is safe" in src
    check = inspect.getsource(WrenGui._update_check_clicked)
    assert "gate_blockers" in check
    assert "askyesno" in check  # owner decides on switches
    download = inspect.getsource(
        WrenGui._update_download_clicked)
    assert "askyesno" in download
    install = inspect.getsource(
        WrenGui._update_install_clicked)
    assert "askyesno" in install
    assert "never" in install and "touched" in install
