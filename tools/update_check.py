"""Wren update button (V40.15, Bunny Dec 11): check GitHub
for a newer Wren, offer the right download, and install it
without ever touching who Wren is.

Door finds it, brain explains it: this module is the door. It
gathers the facts deterministically (running version, latest
GitHub release, the right file for this system) and hands them
back as plain facts. It never speaks for Wren and it never
checks on its own — only when the owner presses the button,
and only when the switches allow it.

Switch law: the Master, Network and Web switches must all be
ON before any network call happens. OFF means cannot use: a
blocked check makes no network call at all and says plainly
which switch is off. There is no background/automatic check.
No telemetry and no personal data is sent — the request is a
plain read of the public releases page for bunnyxoii/wren.

Preserve the person: an update replaces program files only.
The protected folders below — self/ (memory, personality,
standing tasks, cover stories, conversation, switches),
models/, projects/ and the other owner-data folders — are
never written by an update, even if a downloaded zip tries
to include them. Replaced program files are backed up first
so a failed install rolls back instead of half-updating.

Stdlib only. Failures are plain messages, never crashes:
offline, GitHub unreachable, rate limit, malformed release
data and interrupted downloads all come back as a status the
GUI can show in plain words.
"""

import json
import platform
import re
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent

REPO = "bunnyxoii/wren"
API_URL = ("https://api.github.com/repos/%s/releases/latest"
           % REPO)
RELEASES_URL = "https://github.com/%s/releases" % REPO

# Owner-data folders an update must NEVER write. self/ holds
# Wren's memory, self, personality, standing tasks, cover
# stories, conversation and switches — updating the program
# must not change who Wren is.
PROTECTED_TOP = frozenset({
    "self", "models", "projects", "backups", "runs", "work",
    "workbench", "videos", "downloads", ".git",
})

# Switches that must all be ON before the network is touched,
# with the defaults main.py / the GUI use when a key is
# missing (network is the real gate and defaults OFF).
_GATES = (("master", "Master", True),
          ("network", "Network", False),
          ("web", "Web", True))

_DOWNLOAD_HOSTS = frozenset({
    "github.com", "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
})

_VERSION_RE = re.compile(r"[Vv]?(\d+)\.(\d+)(?:\.(\d+))?")


class UpdateError(Exception):
    """A plain-words update failure. ``kind`` is one of
    offline / rate_limited / no_release / malformed / http /
    cancelled / bad_file."""

    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind
        self.message = message


def parse_version(text):
    """``"Wren V40.14"`` / ``"v40.15"`` / ``"40.15.1"`` ->
    a comparable tuple, or None when the text carries no
    usable version (a bare ``"v40"`` is not a version)."""
    if not text:
        return None
    match = _VERSION_RE.search(str(text))
    if not match:
        return None
    parts = [int(match.group(1)), int(match.group(2))]
    if match.group(3) is not None:
        parts.append(int(match.group(3)))
    return tuple(parts)


def format_version(parts):
    return "V" + ".".join(str(p) for p in parts)


def _pad(parts, length=3):
    return tuple(parts) + (0,) * (length - len(parts))


def compare_versions(current, latest):
    """-1 current older, 0 same, 1 current newer."""
    a, b = _pad(current), _pad(latest)
    return (a > b) - (a < b)


def gate_blockers(switches):
    """Labels of the gate switches that are OFF. Empty list
    means the check may use the network."""
    switches = switches or {}
    return [label for key, label, default in _GATES
            if not switches.get(key, default)]


def _default_opener(url, timeout):
    request = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "Wren-update-check",
    })
    return urllib.request.urlopen(request, timeout=timeout)


def _read_response(response):
    try:
        return response.read()
    finally:
        close = getattr(response, "close", None)
        if close is not None:
            try:
                close()
            except Exception:
                pass


def fetch_latest_release(opener=None, timeout=15, sleep=None,
                         attempts=3):
    """Read the latest public release from GitHub.

    Transient failures (network blip, GitHub 5xx) retry a
    bounded number of times; a rate limit or auth refusal
    stops at once — retrying those only makes it worse.
    Returns a normalised release dict or raises UpdateError
    with a plain-words message."""
    opener = opener or _default_opener
    sleep = sleep if sleep is not None else time.sleep
    last_error = None
    for attempt in range(max(1, attempts)):
        try:
            raw = _read_response(opener(API_URL, timeout))
            break
        except urllib.error.HTTPError as e:
            if e.code in (403, 429):
                raise UpdateError(
                    "rate_limited",
                    "GitHub asked us to slow down (rate limit) "
                    "— the update check stopped there. Try "
                    "again later; nothing was changed.")
            if e.code == 404:
                raise UpdateError(
                    "no_release",
                    "GitHub has no published Wren release to "
                    "check against yet — nothing was changed.")
            last_error = UpdateError(
                "http",
                "GitHub answered with an error (HTTP %s) — "
                "the update check did not finish. Nothing "
                "was changed." % e.code)
            if e.code < 500:
                raise last_error
        except (urllib.error.URLError, TimeoutError,
                ConnectionError, OSError) as e:
            last_error = UpdateError(
                "offline",
                "I could not reach GitHub — this PC may be "
                "offline, or GitHub may be unreachable right "
                "now. Nothing was changed. (%s)"
                % (getattr(e, "reason", None) or e))
        if attempt + 1 < attempts:
            sleep(1.0 * (attempt + 1))
    else:
        raise last_error
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        raise UpdateError(
            "malformed",
            "GitHub's answer could not be read — the update "
            "check did not finish. Nothing was changed.")
    if not isinstance(data, dict):
        raise UpdateError(
            "malformed",
            "GitHub's answer was not a release — the update "
            "check did not finish. Nothing was changed.")
    tag = data.get("tag_name") or ""
    version = parse_version(tag)
    if version is None:
        raise UpdateError(
            "malformed",
            "The latest GitHub release (%r) does not carry a "
            "version I can compare — nothing was changed."
            % (tag or "untagged"))
    assets = []
    for row in data.get("assets") or []:
        if not isinstance(row, dict):
            continue
        name = row.get("name") or ""
        url = row.get("browser_download_url") or ""
        if name and url:
            assets.append({
                "name": name,
                "size": row.get("size"),
                "url": url,
            })
    return {
        "tag": tag,
        "version": version,
        "version_label": format_version(version),
        "name": data.get("name") or tag,
        "notes": data.get("body") or "",
        "html_url": data.get("html_url") or RELEASES_URL,
        "assets": assets,
    }


def plain_notes(notes, limit=1200):
    """Release notes as plain words for the GUI: markdown
    markers stripped, length capped, never empty."""
    text = str(notes or "")
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"(?m)^\s{0,3}#{1,6}\s*", "", text)
    text = text.replace("**", "").replace("`", "")
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0].rstrip() + " …"
    return text or "No release notes were published."


def pick_asset(assets, system=None):
    """The right download for updating this Wren, with plain
    guidance. The all-in-one zip is preferred for an update:
    it is the program only (small), and this PC already has
    its models and setup, which an update preserves. The
    big per-system installer build is the fallback — it is
    really for a fresh install. Returns
    (asset_or_None, guidance)."""
    system = (system or platform.system() or "").lower()
    zips = [a for a in (assets or [])
            if a.get("name", "").lower().endswith(".zip")]
    if not zips:
        return None, ("The newest release has no downloadable "
                      "zip yet — open the releases page to "
                      "look by hand.")
    if system.startswith("win"):
        wanted, label = ("windows", "win"), "Windows"
    elif system.startswith("darwin") or system == "mac":
        wanted, label = ("mac", "darwin", "osx"), "Mac"
    else:
        wanted, label = ("linux",), "Linux"

    def score(asset):
        name = asset["name"].lower()
        points = 0
        if any(w in name for w in wanted):
            points += 4
        if "installer" in name or "setup" in name:
            points += 2
        if "all-in-one" in name or "all_in_one" in name:
            points += 6
        return points

    best = max(zips, key=score)
    name = best["name"].lower()
    if any(w in name for w in wanted):
        guidance = ("This is the %s build — the right one "
                    "for this PC. It is the big installer "
                    "download; the all-in-one zip was not in "
                    "this release. Download it, then install "
                    "it; your Wren's memory, personality and "
                    "standing tasks stay exactly as they are."
                    % label)
    elif "all-in-one" in name:
        guidance = ("This is the all-in-one update zip — "
                    "the program only, so it is the small "
                    "download, and it keeps this PC's existing "
                    "setup and models. (The big installer "
                    "build is for setting Wren up fresh.) "
                    "Download it, then install it from here; "
                    "your Wren's memory, personality and "
                    "standing tasks stay exactly as they "
                    "are.")
    else:
        guidance = ("This is the closest match in the newest "
                    "release for this PC. Download it, then "
                    "install it; your Wren's memory, "
                    "personality and standing tasks stay "
                    "exactly as they are.")
    return best, guidance


def check_for_updates(current_version, switches=None,
                      opener=None, system=None, sleep=None):
    """One owner-pressed update check. Never raises.

    Returns a dict: status is blocked / up_to_date / ahead /
    update_available / error, with a plain-words message and,
    when an update exists, the release facts and the picked
    download. A blocked check makes NO network call."""
    current = parse_version(current_version)
    if current is None:
        return {"status": "error", "kind": "malformed",
                "message": ("I could not read this Wren's own "
                            "version (%r), so I cannot compare "
                            "it — nothing was changed."
                            % (current_version,))}
    blockers = gate_blockers(switches)
    if blockers:
        return {
            "status": "blocked",
            "blockers": blockers,
            "current_label": format_version(current),
            "message": ("The %s switch is OFF, so I did not "
                        "check GitHub — OFF means I cannot use "
                        "the network. Turn it on and press "
                        "Check for updates again."
                        % " and ".join(blockers)),
        }
    try:
        release = fetch_latest_release(opener=opener,
                                       sleep=sleep)
    except UpdateError as e:
        return {"status": "error", "kind": e.kind,
                "current_label": format_version(current),
                "message": e.message}
    order = compare_versions(current, release["version"])
    result = {
        "current_label": format_version(current),
        "latest_label": release["version_label"],
        "release": release,
        "notes": plain_notes(release["notes"]),
    }
    if order == 0:
        result["status"] = "up_to_date"
        result["message"] = (
            "You're up to date — this Wren is %s, the newest "
            "on GitHub." % result["current_label"])
    elif order > 0:
        result["status"] = "ahead"
        result["message"] = (
            "This Wren (%s) is newer than the newest GitHub "
            "release (%s) — nothing to download."
            % (result["current_label"],
               result["latest_label"]))
    else:
        asset, guidance = pick_asset(release["assets"],
                                     system=system)
        result["status"] = "update_available"
        result["asset"] = asset
        result["guidance"] = guidance
        result["message"] = (
            "A newer Wren (%s) is available — this one is %s. "
            "%s" % (result["latest_label"],
                    result["current_label"], guidance))
    return result


def _record(base, action, did, outcome="ok"):
    try:
        from tools import action_ledger
        action_ledger.record(
            base=base, action=action,
            canonical=action.replace("_", " "),
            did=did, source="asked", outcome=outcome)
    except Exception:
        pass


def download_update(asset, base=None, opener=None,
                    cancel_event=None, progress=None,
                    timeout=60):
    """Download one release asset into ``downloads/``.

    Streams to a ``.part`` file and renames only when the
    whole file arrived (and matches the published size), so
    an interrupted or stopped download never leaves a
    half-file that looks finished. ``progress(done, total)``
    is called as bytes arrive. Never raises."""
    base = Path(base) if base else BASE
    name = Path((asset or {}).get("name") or "").name
    url = (asset or {}).get("url") or ""
    host = urllib.parse.urlparse(url).hostname or ""
    if not name or host not in _DOWNLOAD_HOSTS:
        return {"status": "error", "kind": "bad_file",
                "message": ("That download did not look like a "
                            "GitHub release file, so I did "
                            "not download it. Nothing was "
                            "changed.")}
    dest_dir = base / "downloads"
    dest = dest_dir / name
    part = dest_dir / (name + ".part")
    opener = opener or _default_opener
    total = asset.get("size")
    done = 0
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
        response = opener(url, timeout)
        try:
            with open(part, "wb") as fh:
                while True:
                    if (cancel_event is not None
                            and cancel_event.is_set()):
                        raise UpdateError(
                            "cancelled",
                            "Download stopped — nothing was "
                            "installed and nothing changed.")
                    chunk = response.read(262144)
                    if not chunk:
                        break
                    fh.write(chunk)
                    done += len(chunk)
                    if progress is not None:
                        try:
                            progress(done, total)
                        except Exception:
                            pass
        finally:
            close = getattr(response, "close", None)
            if close is not None:
                try:
                    close()
                except Exception:
                    pass
        if total and done != int(total):
            raise UpdateError(
                "bad_file",
                "The download came down incomplete (%s of %s "
                "bytes), so I threw the partial file away. "
                "Nothing was installed." % (done, total))
        part.replace(dest)
    except UpdateError as e:
        _discard(part)
        _record(base, "update_download",
                "Update download did not finish: %s" % e.message,
                outcome="failed")
        return {"status": "error", "kind": e.kind,
                "message": e.message}
    except Exception as e:
        _discard(part)
        message = ("The download did not finish (%s) — "
                   "nothing was installed and nothing "
                   "changed." % e)
        _record(base, "update_download", message,
                outcome="failed")
        return {"status": "error", "kind": "offline",
                "message": message}
    _record(base, "update_download",
            "Downloaded the Wren update file %s (%s bytes) "
            "from GitHub." % (name, done))
    return {"status": "downloaded", "path": str(dest),
            "name": name, "size": done,
            "message": ("Downloaded %s. Nothing is installed "
                        "yet — press Install downloaded "
                        "update when you are ready, and "
                        "restart Wren afterwards." % name)}


def _discard(path):
    try:
        Path(path).unlink()
    except Exception:
        pass


def _safe_members(zf):
    """(relative_path, ZipInfo) for program files only.

    Skips protected owner-data folders, absolute paths,
    ``..`` traversal and symlinks. A single wrapper folder
    (``wren-v40.15/main.py``) is stripped so its contents
    land in the tree root."""
    rows = []
    for info in zf.infolist():
        name = info.filename.replace("\\", "/")
        if name.endswith("/"):
            continue
        mode = (info.external_attr >> 16) & 0o170000
        if mode == 0o120000:  # symlink — never follow one in
            continue
        parts = [p for p in name.split("/") if p not in ("", ".")]
        if not parts or ".." in parts or name.startswith("/"):
            continue
        rows.append((parts, info))
    # Strip one wrapper folder when everything sits inside it
    # and it holds the program entry point.
    if rows and all(len(p) > 1 for p, _ in rows):
        tops = {p[0] for p, _ in rows}
        if len(tops) == 1 and any(
                p[1:] == ["main.py"] for p, _ in rows):
            rows = [(p[1:], info) for p, info in rows]
    out = []
    skipped = 0
    for parts, info in rows:
        if parts[0].lower() in PROTECTED_TOP:
            skipped += 1
            continue
        out.append(("/".join(parts), info))
    return out, skipped


def apply_update_zip(zip_path, base=None, version_label=""):
    """Install a downloaded update zip over the program
    files, preserving the person.

    Protected folders are never written. Every replaced file
    is backed up first; a failure mid-install rolls the
    program files back, so Wren is never left half-updated.
    Never raises."""
    base = Path(base) if base else BASE
    zip_path = Path(zip_path)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    label = (version_label or "update").replace("/", "-")
    staging = base / "backups" / (".update-staging-" + stamp)
    backup_dir = base / "backups" / (
        "pre-update-%s-%s" % (label, stamp))
    replaced = []
    added = []
    try:
        with zipfile.ZipFile(zip_path) as zf:
            members, skipped = _safe_members(zf)
            names = {rel for rel, _ in members}
            if "main.py" not in names and \
                    "gui/app.py" not in names:
                return {"status": "error", "kind": "bad_file",
                        "message": ("That zip does not look "
                                    "like a Wren update (no "
                                    "program files in it), so "
                                    "nothing was installed.")}
            staging.mkdir(parents=True, exist_ok=True)
            for rel, info in members:
                target = staging / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, \
                        open(target, "wb") as fh:
                    shutil.copyfileobj(src, fh)
        # Back up every program file about to be replaced,
        # then copy the staged files over.
        for rel, _info in members:
            dest = base / rel
            if dest.is_file():
                keep = backup_dir / rel
                keep.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dest, keep)
        for rel, _info in members:
            dest = base / rel
            existed = dest.is_file()
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(staging / rel, dest)
            (replaced if existed else added).append(rel)
    except Exception as e:
        # Roll back: restore replaced files, remove added
        # ones. Owner data was never touched either way.
        for rel in replaced:
            try:
                shutil.copy2(backup_dir / rel, base / rel)
            except Exception:
                pass
        for rel in added:
            _discard(base / rel)
        message = ("The update did not install (%s) — the "
                   "program files were put back as they were, "
                   "and Wren's memory and self were never "
                   "touched." % e)
        _record(base, "update_install", message,
                outcome="failed")
        return {"status": "error", "kind": "bad_file",
                "message": message}
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    _record(base, "update_install",
            "Installed the Wren %s update (%s program files "
            "replaced, %s added); memory, self and standing "
            "tasks untouched. Backup: %s"
            % (label, len(replaced), len(added), backup_dir))
    return {
        "status": "installed",
        "replaced": len(replaced),
        "added": len(added),
        "skipped_protected": skipped,
        "backup_dir": str(backup_dir),
        "message": ("Update installed — %s program files "
                    "replaced. Wren's memory, personality, "
                    "standing tasks and conversation were "
                    "not touched. Please close and restart "
                    "Wren so the new program takes over. "
                    "(The old program files are backed up in "
                    "%s.)" % (len(replaced), backup_dir)),
    }
