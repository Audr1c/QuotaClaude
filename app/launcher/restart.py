# -*- coding: utf-8 -*-
"""Restart a long-running script of the tracker (server.py, poller.py) on its new code, after an update.

On Linux and macOS the process replaces itself (os.execv): same pid, so systemd keeps following it. Windows has no such
thing: a new detached process starts and this one ends. Standard library only.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IS_WINDOWS = os.name == "nt"
NO_WINDOW = 0x08000000 if IS_WINDOWS else 0               # CREATE_NO_WINDOW


def loads(module: str) -> bool:
    """Does the code now on disk at least import? If not, the running (older) code is worth keeping."""
    try:
        return subprocess.run([sys.executable, "-c", f"import {module}"], cwd=str(ROOT), stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30,
                              creationflags=NO_WINDOW).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def replace_process(script: str, args: list[str]) -> None:
    """Does not return. The caller has released its port or its lock first."""
    cmd = [sys.executable, str(ROOT / script), *args]
    if not IS_WINDOWS:
        os.execv(sys.executable, cmd)
    # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW, as in app.open_widget
    subprocess.Popen(cmd, cwd=str(ROOT), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=0x00000008 | 0x00000200 | NO_WINDOW)
    os._exit(0)
