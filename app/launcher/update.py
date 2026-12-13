# -*- coding: utf-8 -*-
"""Update the tracker's own code from GitHub, without touching the user's data (app/data/).

Two cases:
- a git clone: `git pull --ff-only` (refused when tracked files have local changes, so nothing is lost);
- a ZIP download (no .git): download the main branch as a ZIP and write over the code files that changed.
  Nothing is deleted, and app/data/ is never written.
Standard library only.
"""
from __future__ import annotations

import io
import os
import shutil
import stat
import subprocess
import urllib.request
import zipfile
from pathlib import Path

REPO = "Audr1c/QuotaClaude"
ZIP_URL = f"https://codeload.github.com/{REPO}/zip/refs/heads/main"
KEEP = ("app/data/",)                                   # the user's data: never written by an update
EXECUTABLE = ("claude-usage-tracker", "app/run.sh", "app/linux/install_task.sh", "app/linux/uninstall_task.sh")


class UpdateError(Exception):
    """An update that could not be done; `code` names the reason, `detail` gives the words."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


def is_git_clone(root: Path) -> bool:
    return (root / ".git").exists() and shutil.which("git") is not None


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=120)


def update_git(root: Path) -> dict:
    """`git pull --ff-only`. Returns {"how": "git", "changed": number of new commits, "log": [lines]}."""
    dirty = _git(root, "status", "--porcelain", "--untracked-files=no")
    if dirty.returncode != 0:
        raise UpdateError("git", dirty.stderr.strip())
    if dirty.stdout.strip():
        raise UpdateError("dirty", dirty.stdout.strip())
    before = _git(root, "rev-parse", "HEAD").stdout.strip()
    pull = _git(root, "pull", "--ff-only")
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


def update(root: Path, fetch=download_zip) -> dict:
    """Update `root` (the folder that holds app/) from GitHub; see the module docstring."""
    if is_git_clone(root):
        return update_git(root)
    try:
        data = fetch()
    except OSError as e:                                  # URLError is an OSError
        raise UpdateError("download", str(getattr(e, "reason", e))) from e
    return update_zip(root, data)
