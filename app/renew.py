# -*- coding: utf-8 -*-
"""Has Claude Code renew its own token once it has expired, by running `claude -p "/usage"`.

/usage is a local command: no model is called and no quota is used, but Claude Code needs a valid token to answer it, so
it renews the one in .credentials.json. The tracker itself never uses the refresh token and never writes that file.
Turned off with "renew_token": false in the widget settings. Standard library only.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

NO_WINDOW = 0x08000000 if os.name == "nt" else 0          # CREATE_NO_WINDOW
TIMEOUT_S = 25                                             # below claude_usage.READING_LOCK_TIMEOUT_S: runs inside a reading
BACKOFF_S = (60, 300, 1800, 3600)                          # after each failure in a row (offline, signed out...)
ARGS = ("-p", "--safe-mode", "--strict-mcp-config", "--tools", "", "--no-session-persistence", "/usage")

_failures = 0
_next_try = 0.0


def find_claude() -> str | None:
    """The `claude` program. A background job often has a short PATH, hence the usual install folder too."""
    local = Path.home() / ".local" / "bin" / ("claude.exe" if os.name == "nt" else "claude")
    return shutil.which("claude") or (str(local) if local.is_file() else None)


def clean_env() -> dict:
    """Without the variables that would make `claude` use another sign-in than the credentials file."""
    return {k: v for k, v in os.environ.items()
            if k == "CLAUDE_CONFIG_DIR" or not k.upper().startswith(("CLAUDE", "ANTHROPIC"))}


def attempt(data_dir: Path, is_renewed) -> str | None:
    """Run `claude` once. Returns what to log, or None when it is too early to try again after a failure.
    `is_renewed()` tells whether the credentials file now holds a valid token."""
    global _failures, _next_try
    if time.monotonic() < _next_try:
        return None
    exe = find_claude()
    if exe is None:
        result = "`claude` not found"
    else:
        try:
            code = subprocess.run([exe, *ARGS], cwd=str(data_dir), env=clean_env(), stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=TIMEOUT_S,
                                  creationflags=NO_WINDOW).returncode      # its output is never logged
            result = f"`claude` ended with code {code}, token not renewed"
        except subprocess.TimeoutExpired:
            result = f"`claude` did not answer in {TIMEOUT_S} s"
        except OSError as e:
            result = f"`claude` did not start: {type(e).__name__}"
    if is_renewed():
        _failures, _next_try = 0, 0.0
        return "TOKEN renewed by Claude Code"
    wait = BACKOFF_S[min(_failures, len(BACKOFF_S) - 1)]
    _failures, _next_try = _failures + 1, time.monotonic() + wait
    return f"WARNING token renewal: {result} (next try in {wait} s at the earliest)"
