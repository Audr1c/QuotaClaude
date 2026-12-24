# -*- coding: utf-8 -*-
"""Update the tracker's own code from GitHub, without touching the user's data (app/data/).

Two cases:
- a git clone: `git pull --ff-only` (refused when tracked files have local changes, so nothing is lost);
- a ZIP download (no .git): download the main branch as a ZIP and write over the code files that changed.
  Nothing is deleted, and app/data/ is never written.
The widget's "Update" button uses `update_official`: the same, but a clone only ever takes the main branch of REPO,
whatever its own remotes are, and is left alone when it is on another branch.
Also tells whether a newer version exists (`check`): app/VERSION here against the one on the main branch, at most once a
day, only when the widget or the menu is open, and never with "update_check": false in the widget settings.
Standard library only.
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import stat
import subprocess
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

REPO = "Audr1c/QuotaClaude"
GIT_URL = f"https://github.com/{REPO}.git"
ZIP_URL = f"https://codeload.github.com/{REPO}/zip/refs/heads/main"
VERSION_URL = f"https://raw.githubusercontent.com/{REPO}/main/app/VERSION"
VERSION_FILE = Path(__file__).resolve().parent.parent / "VERSION"
CHECK_EVERY_S = 24 * 3600
CHECK_NAME = "update.json"                               # in app/data/: {checked_at, latest}
KEEP = ("app/data/",)                                   # the user's data: never written by an update
EXECUTABLE = ("claude-usage-tracker", "app/run.sh", "app/linux/install_task.sh", "app/linux/uninstall_task.sh")


class UpdateError(Exception):
    """An update that could not be done; `code` names the reason, `detail` gives the words."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


# --------------------------------------------------------------------------- is there a newer version?

_check_lock = threading.Lock()


def _parse(text) -> tuple | None:
    """"1.2.0" -> (1, 2, 0); None for anything else (an error page, for example)."""
    m = re.fullmatch(r"\s*(\d{1,4})\.(\d{1,4})\.(\d{1,4})\s*", str(text or ""))
    return tuple(int(x) for x in m.groups()) if m else None


def current_version() -> str:
    try:
        return VERSION_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return "0.0.0"


def fetch_version(timeout: float = 4) -> str:
    req = urllib.request.Request(VERSION_URL, headers={"User-Agent": "claude-usage-tracker-updater"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(64).decode("ascii", "replace").strip()


def check(data_dir: Path, enabled: bool = True, fetch=fetch_version, now: float | None = None) -> dict:
    """{"current", "latest", "available"}. Asks GitHub when the last try is over a day old; offline = the last known answer."""
    now = time.time() if now is None else now
    path, current = data_dir / CHECK_NAME, current_version()
    if not enabled:
        return {"current": current, "latest": None, "available": False}
    with _check_lock:
        try:
            seen = json.loads(path.read_text(encoding="utf-8"))
            last, latest = float(seen["checked_at"]), seen.get("latest")
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            last, latest = 0.0, None
        if not 0 <= now - last < CHECK_EVERY_S:
            try:
                got = fetch()
                latest = got if _parse(got) else latest
            except Exception:                              # offline, proxy, GitHub down: never the user's problem
                pass
            try:                                           # a failed try counts too: no retry at every page load
                data_dir.mkdir(parents=True, exist_ok=True)
                tmp = path.with_name(f"{CHECK_NAME}.{os.getpid()}.tmp")
                tmp.write_text(json.dumps({"checked_at": now, "latest": latest}), encoding="utf-8")
                os.replace(tmp, path)
            except OSError:
                pass
    new, mine = _parse(latest), _parse(current)
    return {"current": current, "latest": latest if new else None, "available": bool(new and mine and new > mine)}


# --------------------------------------------------------------------------- update

def is_git_clone(root: Path) -> bool:
    return (root / ".git").exists() and shutil.which("git") is not None


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    try:
        # nobody is there to answer when the widget's server runs this: a password prompt must fail, not wait
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=120,
                              stdin=subprocess.DEVNULL, env=dict(os.environ, GIT_TERMINAL_PROMPT="0"),
                              creationflags=0x08000000 if os.name == "nt" else 0)      # CREATE_NO_WINDOW
    except (OSError, subprocess.SubprocessError) as e:
        raise UpdateError("git", str(e)) from e


def update_git(root: Path, url: str | None = None) -> dict:
    """`git pull --ff-only`, or with `url` the main branch of that repository. Returns {"how": "git", "changed": number of new commits, "log": [lines]}."""
    dirty = _git(root, "status", "--porcelain", "--untracked-files=no")
    if dirty.returncode != 0:
        raise UpdateError("git", dirty.stderr.strip())
    if dirty.stdout.strip():
        raise UpdateError("dirty", dirty.stdout.strip())
    if url:
        branch = _git(root, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        if branch != "main":
            raise UpdateError("branch", branch)
    before = _git(root, "rev-parse", "HEAD").stdout.strip()
    pull = _git(root, "pull", "--ff-only", *((url, "main") if url else ()))
    if pull.returncode != 0:
        raise UpdateError("git", (pull.stderr or pull.stdout).strip())
    after = _git(root, "rev-parse", "HEAD").stdout.strip()
    log = _git(root, "log", "--oneline", "--no-decorate", f"{before}..{after}").stdout.splitlines() if before != after else []
    return {"how": "git", "changed": len(log), "log": log, "skipped": []}


def download_zip(url: str = ZIP_URL, timeout: float = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "claude-usage-tracker-updater"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def update_zip(root: Path, data: bytes) -> dict:
    """Write the ZIP's files over `root` where they differ. Returns {"how": "zip", "changed": n, "skipped": [paths]}."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise UpdateError("download", str(e)) from e
    names = [n for n in archive.namelist() if not n.endswith("/")]
    if not names:
        raise UpdateError("download", "empty archive")
    top = names[0].split("/", 1)[0] + "/"                # GitHub puts everything under "<repo>-<branch>/"
    changed, skipped = 0, []
    for name in names:
        if not name.startswith(top):
            continue
        rel = name[len(top):]
        if not rel or rel.startswith(KEEP) or ".." in Path(rel).parts:
            continue
        target = root / rel
        new = archive.read(name)
        try:
            if target.is_file() and target.read_bytes() == new:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(target.name + ".update-tmp")
            tmp.write_bytes(new)
            if rel in EXECUTABLE and os.name != "nt":
                tmp.chmod(tmp.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            os.replace(tmp, target)
            changed += 1
        except OSError:                                   # e.g. the .exe launcher in use on Windows
            skipped.append(rel)
            try:
                tmp.unlink()
            except (OSError, UnboundLocalError):
                pass
    return {"how": "zip", "changed": changed, "log": [], "skipped": skipped}


def update_official(root: Path) -> dict:
    """What the widget's button runs: always the main branch of REPO."""
    return update(root, url=GIT_URL)


def update(root: Path, fetch=download_zip, url: str | None = None) -> dict:
    """Update `root` (the folder that holds app/) from GitHub; see the module docstring."""
    if is_git_clone(root):
        return update_git(root, url)
    try:
        data = fetch()
    except OSError as e:                                  # URLError is an OSError
        raise UpdateError("download", str(getattr(e, "reason", e))) from e
    return update_zip(root, data)
