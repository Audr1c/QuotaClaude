# -*- coding: utf-8 -*-
"""Launcher logic: the interactive menu, its actions, and the matching command-line interface.

The menu only dispatches. "Take a reading" and "open the widget" are done in Python (same on every
OS); only installing/removing the background job is OS specific, so that part calls the right
script: windows/*.ps1 (Task Scheduler) or linux/*.sh (systemd timer, or cron).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import claude_usage as cu
import poller
from server import DEFAULT_PORT, ping

from . import banner, tui
from .strings import LANG_NAMES, LANGS, STRINGS

ROOT = Path(__file__).resolve().parent.parent
DATA = cu.DATA_DIR
CONFIG_FILE = DATA / "config.json"
TASK_NAME = "Claude Usage"
CRON_MARKER = "# claude-usage"
# Names used up to 1.5.0: an install made then is still ours until it is reinstalled or removed.
OLD_TASK_NAME = "Claude Usage Tracker"
SYSTEMD_UNITS = ("claude-usage.service", "claude-usage-tracker.service")
CRON_LINE = re.compile(r"# claude-usage(-tracker)?\s*$", re.M)          # the marker, old or new, ends our lines
IS_WINDOWS = os.name == "nt"
IS_LINUX = sys.platform.startswith("linux")


# --------------------------------------------------------------------------- settings

def load_config() -> dict:
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_config(cfg: dict) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cfg, indent=1), encoding="utf-8")
    os.replace(tmp, CONFIG_FILE)


class Ui:
    """Holds the menu language and formats messages."""

    def __init__(self, lang: str):
        self.lang = lang if lang in LANGS else "en"

    def t(self, key: str, **kw) -> str:
        text = STRINGS[self.lang].get(key) or STRINGS["en"][key]
        return text.format(**kw) if kw else text

    def say(self, key: str, **kw) -> None:
        print(self.t(key, **kw))

    def error_text(self, code: str | None, raw: str | None) -> str:
        key = f"error.{code}"
        return self.t(key) if code and key in STRINGS["en"] else (raw or "?")

    # --- formatting that depends on the language
    def pct(self, v) -> str:
        if v is None:
            return "—"
        s = f"{v:g}"
        return s.replace(".", ",") + " %" if self.lang == "fr" else s + "%"

    def duration(self, seconds: float) -> str:
        m = max(0, int(round(seconds / 60)))
        d, rest = divmod(m, 1440)
        h, mm = divmod(rest, 60)
        if self.lang == "fr":
            return f"{d} j {h} h" if d else f"{h} h {mm:02d}" if h else f"{mm} min"
        return f"{d}d {h}h" if d else f"{h}h {mm:02d}m" if h else f"{mm} min"

    def when(self, dt: datetime) -> str:
        local = dt.astimezone()
        names = self.t("weekdays").split(",")
        return f"{names[local.weekday()]} {local:%H:%M}"


def ago(iso_text: str | None) -> float | None:
    """Seconds since an ISO timestamp, or None."""
    dt = cu.parse_dt(iso_text)
    return (cu.now_utc() - dt).total_seconds() if dt else None


# --------------------------------------------------------------------------- actions

def read_now(ui: Ui) -> bool:
    ui.say("read.running")
    row, error, state = cu.run()
    if error:
        print(ui.t("read.fail", msg=ui.error_text(state.get("error_code"), error)))
        return False
    ui.say("read.ok")
    for key, label in (("five_hour", "read.five"), ("seven_day", "read.seven")):
        window = state.get(key) or {}
        reset = cu.parse_dt(window.get("resets_at"))
        if reset and reset > cu.now_utc():
            left = ui.duration((reset - cu.now_utc()).total_seconds())
            print("  " + ui.t("read.line", label=ui.t(label), pct=ui.pct(window.get("pct")), left=left, when=ui.when(reset)))
        else:
            print("  " + ui.t("read.line.none", label=ui.t(label), pct=ui.pct(window.get("pct"))))
    return True


def background_python() -> str:
    """The interpreter for background processes: pythonw.exe on Windows (no console window)."""
    if IS_WINDOWS:
        candidate = Path(sys.executable).with_name("pythonw.exe")
        if candidate.exists():
            return str(candidate)
    return sys.executable


def open_widget(ui: Ui, browser: bool = True) -> bool:
    """Start the widget server if it is not running; open the browser too unless browser=False."""
    if not browser and ping(DEFAULT_PORT):
        ui.say("server.already", url=f"http://127.0.0.1:{DEFAULT_PORT}/")
        return True
    ui.say("open.starting" if browser else "server.starting")
    DATA.mkdir(parents=True, exist_ok=True)
    cmd = [background_python(), str(ROOT / "server.py"), "--lang", ui.lang] + (["--open"] if browser else [])
    opts: dict = {"stdin": subprocess.DEVNULL, "cwd": str(ROOT)}
    log = None
    if IS_WINDOWS:
        # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW: survives this window, shows no console
        opts.update(creationflags=0x00000008 | 0x00000200 | 0x08000000,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        log = open(DATA / "server.log", "ab")
        opts.update(stdout=log, stderr=log, start_new_session=True)
    try:
        subprocess.Popen(cmd, **opts)
    finally:
        if log:
            log.close()
    for _ in range(24):                                   # up to ~6 s for the server to answer
        if ping(DEFAULT_PORT):
            ui.say("open.ok" if browser else "server.ok", url=f"http://127.0.0.1:{DEFAULT_PORT}/")
            return True
        time.sleep(0.25)
    ui.say("open.fail")
    return False


def _pid_refusal(pid) -> str | None:
    """Return a reason not to kill `pid`, or None if it plausibly is our server."""
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 1:
        return "invalid pid"
    if pid == os.getpid():
        return "pid is the launcher itself"
    # On Windows os.kill terminates the process and there is no cheap command-line check: keep it as is.
    if sys.platform.startswith("linux"):
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                cmdline = f.read()
        except OSError:
            return None                                   # /proc unreadable: cannot check further
        if b"server.py" not in cmdline:
            return "pid does not belong to server.py"
    return None


def stop_server(ui: Ui) -> bool:
    info = ping(DEFAULT_PORT)
    if not info:
        ui.say("stop.none")
        return True
    pid = info.get("pid")
    if not pid:
        ui.say("stop.nopid")
        return False
    reason = _pid_refusal(pid)
    if reason:
        print(ui.t("stop.fail", msg=reason))
        return False
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError as e:
        print(ui.t("stop.fail", msg=str(e)))
        return False
    for _ in range(20):
        if not ping(DEFAULT_PORT):
            break
        time.sleep(0.15)
    ui.say("stop.ok")
    return True


def scheduler_kind() -> str | None:
    """Which mechanism runs the periodic reading right now: 'task' | 'systemd' | 'cron' | None."""
    try:
        if IS_WINDOWS:
            for name in (TASK_NAME, OLD_TASK_NAME):
                if subprocess.run(["schtasks", "/Query", "/TN", name], capture_output=True, timeout=20).returncode == 0:
                    return "task"
            return None
        if IS_LINUX:
            for unit in SYSTEMD_UNITS:
                r = subprocess.run(["systemctl", "--user", "is-enabled", unit], capture_output=True, timeout=10)
                if r.returncode == 0:
                    return "systemd"
            r = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=10)
            if r.returncode == 0 and CRON_LINE.search(r.stdout):
                return "cron"
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def status(ui: Ui) -> bool:
    state = load_state()
    label = {"reading": ui.t("status.reading"), "samples": ui.t("status.samples"),
             "server": ui.t("status.server"), "auto": ui.t("status.auto")}
    width = max(len(v) for v in label.values())

    def line(key: str, value: str) -> None:
        print(f"  {label[key]:<{width}} : {value}")

    age = ago(state.get("fetched_at")) if state else None
    if state and age is not None:
        five = (state.get("five_hour") or {}).get("pct")
        seven = (state.get("seven_day") or {}).get("pct")
        line("reading", ui.t("status.reading.value", ago=ui.duration(age), h5=ui.pct(five), d7=ui.pct(seven)))
    else:
        line("reading", ui.t("status.reading.none"))
    if state and state.get("error"):
        print(f"  ! {ui.t('status.error')}: {ui.error_text(state.get('error_code'), state.get('error'))}")
    line("samples", str(state.get("samples", 0)) if state else "0")

    info = ping(DEFAULT_PORT)
    line("server", ui.t("status.server.on", url=f"http://127.0.0.1:{DEFAULT_PORT}/") if info else ui.t("status.server.off"))

    kind = scheduler_kind()
    info = poller.running()
    if kind or info is not None:
        name = ui.t(f"kind.{kind}") if kind else ui.t("kind.manual")
        due = cu.parse_dt((info or {}).get("next_at"))
        if info is None:
            line("auto", ui.t("status.auto.stopped", kind=name))
        elif due:
            line("auto", ui.t("status.auto.next", kind=name, left=ui.duration(max(0.0, (due - cu.now_utc()).total_seconds()))))
        else:
            line("auto", ui.t("status.auto.on", kind=name))
        if age is not None and info is not None and age > 3 * max(poller.LADDER_S) + 120:
            print(f"  ! {ui.t('status.stale', ago=ui.duration(age))}")
    else:
        line("auto", ui.t("status.auto.off"))
    return True


def load_state() -> dict | None:
    try:
        return json.loads((DATA / "latest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def install_task(ui: Ui, with_server: bool) -> bool:
    if IS_WINDOWS:
        cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "windows" / "install_task.ps1"),
               "-PythonW", background_python()]
        if with_server:
            cmd.append("-WithServer")
        env = None
    elif IS_LINUX:
        cmd = ["bash", str(ROOT / "linux" / "install_task.sh")] + (["--with-server"] if with_server else [])
        env = dict(os.environ, PYTHON=sys.executable)
    else:
        ui.say("install.unsupported")
        return False
    ui.say("install.running")
    code = subprocess.run(cmd, cwd=str(ROOT), env=env).returncode
    if code != 0:
        ui.say("install.fail", code=code)
        return False
    cfg = load_config()
    cfg.pop("interval_minutes", None)                 # fixed interval of older versions
    cfg.update(server_at_login=with_server)
    save_config(cfg)
    ui.say("install.ok")
    ui.say("install.first")
    return True


def remove_task(ui: Ui) -> bool:
    if IS_WINDOWS:
        cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "windows" / "uninstall_task.ps1")]
    elif IS_LINUX:
        cmd = ["bash", str(ROOT / "linux" / "uninstall_task.sh")]
    else:
        ui.say("install.unsupported")
        return False
    code = subprocess.run(cmd, cwd=str(ROOT)).returncode
    if code != 0:
        ui.say("remove.fail", code=code)
        return False
    poller.stop()                                     # one started by cron or by hand is not stopped by the scripts
    cfg = load_config()
    cfg.pop("interval_minutes", None)
    cfg.pop("server_at_login", None)
    save_config(cfg)
    ui.say("remove.ok")
    return True


SHORTCUT_NAME = "Claude Usage"                      # the shortcut that opens the widget directly (no menu)
DESKTOP_FILE = "claude-usage-widget.desktop"


def xdg_desktop_dir() -> Path | None:
    """The user's desktop folder on Linux (XDG_DESKTOP_DIR from user-dirs.dirs, else ~/Desktop), if it exists."""
    home = Path.home()
    try:
        for line in (home / ".config" / "user-dirs.dirs").read_text(encoding="utf-8").splitlines():
            if line.startswith("XDG_DESKTOP_DIR="):
                d = Path(line.split("=", 1)[1].strip().strip('"').replace("$HOME", str(home)))
                if d.is_dir():
                    return d
    except OSError:
        pass
    d = home / "Desktop"
    return d if d.is_dir() else None


def shortcut_paths() -> list[Path]:
    """Where the shortcuts go: applications menu (+ desktop) on Linux, Start menu + desktop on Windows."""
    if IS_WINDOWS:
        appdata, profile = os.environ.get("APPDATA"), os.environ.get("USERPROFILE")
        out = []
        if appdata:
            out.append(Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / f"{SHORTCUT_NAME}.lnk")
        if profile and (Path(profile) / "Desktop").is_dir():
            out.append(Path(profile) / "Desktop" / f"{SHORTCUT_NAME}.lnk")
        return out
    out = [Path.home() / ".local" / "share" / "applications" / DESKTOP_FILE]
    desk = xdg_desktop_dir()
    if desk:
        out.append(desk / DESKTOP_FILE)
    return out


def desktop_entry(python: str) -> str:
    def q(x: str) -> str:                                # Exec quoting of the Desktop Entry spec
        return '"' + x.replace("\\", "\\\\").replace('"', '\\"').replace("`", "\\`").replace("$", "\\$") + '"'
    return ("[Desktop Entry]\nType=Application\n"
            f"Name={SHORTCUT_NAME}\nComment=Open the Claude usage widget (5-hour and weekly quota)\n"
            f"Exec={q(python)} {q(str(ROOT / 'run.py'))} open\nPath={ROOT}\n"
            f"Icon={ROOT / 'assets' / 'icon-256.png'}\nTerminal=false\nCategories=Utility;\n")


def make_shortcut(ui: Ui, remove: bool = False) -> bool:
    """A double-click that starts the server if needed and opens the widget, without the menu (ACC-1)."""
    if not (IS_WINDOWS or IS_LINUX):
        ui.say("shortcut.unsupported")
        return False
    paths = shortcut_paths()
    if remove:
        for path in paths:
            try:
                path.unlink()
            except OSError:
                pass
        ui.say("shortcut.removed")
        return True
    try:
        if IS_WINDOWS:
            # paths go through environment variables, never into the PowerShell source
            script = ("$s = New-Object -ComObject WScript.Shell; foreach ($p in $env:CU_LINKS.Split('|')) { "
                      "$l = $s.CreateShortcut($p); $l.TargetPath = $env:CU_TARGET; $l.Arguments = $env:CU_ARGS; "
                      "$l.WorkingDirectory = $env:CU_DIR; $l.IconLocation = $env:CU_ICON; $l.Description = 'Claude usage widget'; $l.Save() }")
            env = dict(os.environ, CU_LINKS="|".join(str(p) for p in paths), CU_TARGET=background_python(),
                       CU_ARGS=f'"{ROOT / "run.py"}" open', CU_DIR=str(ROOT), CU_ICON=str(ROOT / "assets" / "icon.ico"))
            r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                               env=env, capture_output=True, text=True, timeout=60)
            if r.returncode != 0:
                print(ui.t("shortcut.fail", msg=(r.stderr or r.stdout).strip()[:300]))
                return False
        else:
            text = desktop_entry(sys.executable)
            for path in paths:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
                path.chmod(0o755)                         # desktops only launch executable .desktop files
    except (OSError, subprocess.SubprocessError) as e:
        print(ui.t("shortcut.fail", msg=str(e)))
        return False
    print(ui.t("shortcut.ok", where=", ".join(str(p) for p in paths)))
    return True


def hub_setup(ui: Ui, url: str | None, token: str | None, off: bool) -> bool:
    """HUB-1 on the PC: push every reading to a hub (an always-on machine running server.py --token-file)."""
    cfg = load_config()
    if off:
        cfg.pop("hub", None)
        save_config(cfg)
        try:
            (DATA / "hub_token").unlink()
        except OSError:
            pass
        ui.say("hub.off")
        return True
    if not url:
        hub_cfg = cfg.get("hub") or {}
        print(ui.t("hub.state.on", url=hub_cfg["url"]) if hub_cfg.get("url") else ui.t("hub.state.off"))
        return True
    if not (url.startswith("http://") or url.startswith("https://")) or not token:
        ui.say("hub.usage")
        return False
    DATA.mkdir(parents=True, exist_ok=True)
    path = DATA / "hub_token"
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)      # a secret: rights 0600
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(token.strip() + "\n")
    cfg["hub"] = {"url": url.rstrip("/")}
    save_config(cfg)
    ui.say("hub.on", url=url.rstrip("/"))
    return True


def run_tests(ui: Ui) -> bool:
    ui.say("tests.running")
    code = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", str(ROOT), "-p", "test_*.py"],
                          cwd=str(ROOT)).returncode
    ui.say("tests.ok" if code == 0 else "tests.fail", code=code)
    return code == 0


def update_line(ui: Ui) -> str:
    """One line when a newer version is out, else "" (asks GitHub at most once a day, see launcher/update.py)."""
    from . import update as upd
    widget = load_config().get("widget")
    res = upd.check(DATA, not (isinstance(widget, dict) and widget.get("update_check") is False))
    return ui.t("update.available", latest=res["latest"], current=res["current"]) if res["available"] else ""


def update_code(ui: Ui) -> bool:
    """Update the tracker's code from GitHub (git pull, or the ZIP of the main branch); app/data/ is kept."""
    from . import update as upd
    repo = ROOT.parent
    ui.say("update.git" if upd.is_git_clone(repo) else "update.zip", repo=upd.REPO)
    was_on = bool(ping(DEFAULT_PORT))
    try:
        res = upd.update(repo)
    except upd.UpdateError as e:
        print(ui.t("update.fail." + (e.code if e.code in ("dirty", "git", "download") else "git"), msg=e.detail))
        return False
    if res["changed"] == 0 and not res["skipped"]:
        ui.say("update.uptodate")
        return True
    ui.say("update.done.git" if res["how"] == "git" else "update.done.zip", n=res["changed"])
    for line in res["log"][:10]:
        print("  " + line)
    if res["skipped"]:
        print(ui.t("update.skipped", files=", ".join(res["skipped"])))
    if was_on:
        ui.say("update.restart")
        stop_server(ui)
        open_widget(ui, browser=False)
    if scheduler_kind():
        ui.say("update.poller")
    return True


# --------------------------------------------------------------------------- menus

def pick_language(current: str | None = None) -> str | None:
    options = [(LANG_NAMES[code], STRINGS[code][f"lang.{code}.desc"]) for code in LANGS]
    selected = 1 if current == "fr" else 0
    choice = tui.choose("Language / Langue", options, hint=STRINGS["en"]["menu.hint"],
                        plain_hint=", ".join(f"{i} = {LANG_NAMES[c]}" for i, c in enumerate(LANGS, 1)), selected=selected)
    return None if choice is None else LANGS[choice]


def ask_yes_no(ui: Ui, title: str, yes: tuple[str, str], no: tuple[str, str]) -> bool | None:
    choice = tui.choose(title, [yes, no], hint=ui.t("menu.hint.back"), plain_hint=ui.t("plain.hint"))
    return None if choice is None else choice == 0


def install_flow(ui: Ui) -> None:
    if not (IS_WINDOWS or IS_LINUX):
        ui.say("install.unsupported")
        return
    print()
    print(ui.t("install.intro.windows" if IS_WINDOWS else "install.intro.linux"))
    print(ui.t("install.timing"))
    with_server = ask_yes_no(ui, ui.t("install.server.title"),
                             (ui.t("install.server.yes"), ui.t("install.server.yes.desc")),
                             (ui.t("install.server.no"), ui.t("install.server.no.desc")))
    if with_server is None:
        return
    install_task(ui, with_server)


def auto_menu(ui: Ui) -> None:
    options = [(ui.t("auto.install"), ui.t("auto.install.desc")),
               (ui.t("auto.remove"), ui.t("auto.remove.desc")),
               (ui.t("auto.back"), ui.t("auto.back.desc"))]
    choice = tui.choose(ui.t("auto.title"), options, hint=ui.t("menu.hint.back"), plain_hint=ui.t("plain.hint"))
    if choice == 0:
        install_flow(ui)
        tui.pause(ui.t("press_enter"))
    elif choice == 1:
        confirm = ask_yes_no(ui, ui.t("remove.confirm"), (ui.t("remove.yes"), ""), (ui.t("remove.no"), ""))
        if confirm:
            remove_task(ui)
        if confirm is not None:
            tui.pause(ui.t("press_enter"))


def summary_line(ui: Ui) -> str:
    state = load_state()
    age = ago(state.get("fetched_at")) if state else None
    if state is None or age is None:
        return ui.t("main.summary.none")
    return ui.t("main.summary", ago=ui.duration(age),
                h5=ui.pct((state.get("five_hour") or {}).get("pct")),
                d7=ui.pct((state.get("seven_day") or {}).get("pct")))


def state_line(ui: Ui, server_on: bool) -> str:
    """One line at the top of the menu: automatic readings, server, latest reading."""
    try:
        auto = poller.running() is not None
    except OSError:
        auto = False
    state = load_state()
    age = ago(state.get("fetched_at")) if state else None
    last = ui.t("line.last", ago=ui.duration(age)) if age is not None else ui.t("line.last.none")
    return " · ".join([ui.t("line.auto.on" if auto else "line.auto.off"),
                       ui.t("line.server.on" if server_on else "line.server.off"), last])


# menu entries, by group (see, readings, settings, maintenance)
MENU = [("view", ["open", "server", "status"]), ("readings", ["read", "auto"]),
        ("settings", ["setup", "lang"]), ("maint", ["update", "tests", "quit"])]


def main_menu(ui: Ui) -> Ui:
    banner.show(ui.t("banner.title"), ui.t("banner.tagline"))
    keys, groups = [], {}
    for group, items in MENU:
        groups[len(keys)] = group
        keys += items
    while True:
        # the server entry follows the real state: offers "start" when it is off, "stop" when it is on
        server_on = bool(ping(DEFAULT_PORT))
        server_key = "main.server.stop" if server_on else "main.server.start"
        options = [(ui.t(server_key if k == "server" else f"main.{k}"),
                    ui.t((server_key if k == "server" else f"main.{k}") + ".desc")) for k in keys]
        intro = [state_line(ui, server_on), summary_line(ui), update_line(ui)]
        choice = tui.choose(ui.t("main.title"), options, hint=ui.t("menu.hint"), plain_hint=ui.t("plain.hint"),
                            intro="\n".join(x for x in intro if x),
                            groups={i: ui.t("group." + g) for i, g in groups.items()})
        if choice is None or keys[choice] == "quit":
            ui.say("bye")
            return ui
        action = keys[choice]
        print()
        if action == "read":
            read_now(ui)
        elif action == "open":
            open_widget(ui)
        elif action == "server":
            if server_key == "main.server.stop":
                stop_server(ui)
            else:
                open_widget(ui, browser=False)
        elif action == "auto":
            auto_menu(ui)
            print()
            continue
        elif action == "status":
            status(ui)
        elif action == "update":
            update_code(ui)
        elif action == "tests":
            run_tests(ui)
        elif action == "setup":
            ui = setup_wizard(ui, ask_language=False)
            print()
            continue
        elif action == "lang":
            lang = pick_language(ui.lang)
            if lang:
                ui = Ui(lang)
                cfg = load_config()
                cfg["lang"] = lang
                save_config(cfg)
            continue
        print()
        tui.pause(ui.t("press_enter"))
        print()


# --------------------------------------------------------------------------- first-run wizard

def token_problem() -> "cu.TrackerError | None":
    """None when a usable Claude Code token is there, otherwise the error that explains what is missing."""
    try:
        cu.read_token()
        return None
    except cu.TrackerError as e:
        return e


class Wizard:
    """Asks yes/no questions with the recommended answer on Enter. With yes=True (--yes) nothing is asked:
    every recommended answer is taken. Nothing is installed without an answer (Enter counts as one)."""

    def __init__(self, ui: Ui, yes: bool = False):
        self.ui, self.yes = ui, yes

    def ask(self, question: str, explain: str, yes_desc: str = "", no_desc: str = "", default: bool = True) -> bool:
        ui = self.ui
        print()
        print(explain)
        if self.yes:
            print(f"  → {question} {ui.t('setup.auto.yes') if default else ui.t('setup.auto.no')}")
            return default
        opts = [(ui.t("setup.yes.rec") if default else ui.t("setup.yes"), yes_desc),
                (ui.t("setup.no") if default else ui.t("setup.no.rec"), no_desc)]
        choice = tui.choose(question, opts, hint=ui.t("menu.hint.back"), plain_hint=ui.t("plain.hint"),
                            selected=0 if default else 1)
        return False if choice is None else choice == 0


def setup_wizard(ui: Ui, yes: bool = False, ask_language: bool = True) -> Ui:
    """Quick setup: language, Claude Code sign-in, first reading, automatic readings, widget at login, open it.
    It can be replayed: what is already in place is said and skipped, never installed twice."""
    cfg = load_config()
    if ask_language and not yes:
        lang = pick_language(cfg.get("lang"))
        if lang:
            ui = Ui(lang)
    cfg["lang"] = ui.lang
    save_config(cfg)
    w = Wizard(ui, yes)
    print()
    tui.heading(ui.t("setup.title"))
    print(ui.t("setup.intro"))
    done: list[str] = []

    # 2. is Claude Code signed in?
    print()
    print(ui.t("setup.step.token"))
    problem = token_problem()
    while problem is not None:
        print("  ! " + ui.error_text(problem.code, str(problem)))
        print("  " + ui.t("setup.token.howto"))
        if yes or not w.ask(ui.t("setup.token.retry"), ui.t("setup.token.retry.explain"),
                            ui.t("setup.token.retry.desc"), ui.t("setup.token.skip.desc")):
            break
        problem = token_problem()
    has_token = problem is None
    print("  " + ui.t("setup.token.ok" if has_token else "setup.token.missing"))

    # 3. first reading
    if has_token and w.ask(ui.t("setup.read.q"), ui.t("setup.read.explain")):
        if read_now(ui):
            done.append(ui.t("setup.done.read"))

    # 4 and 5. automatic readings, widget at login
    if IS_WINDOWS or IS_LINUX:
        kind = scheduler_kind()
        with_server = bool(cfg.get("server_at_login"))
        if kind:
            print()
            print(ui.t("setup.auto.already", kind=ui.t(f"kind.{kind}")))
            done.append(ui.t("setup.done.auto", kind=ui.t(f"kind.{kind}")))
            if not with_server and w.ask(ui.t("setup.login.q"), ui.t("setup.login.explain"), default=True):
                if install_task(ui, True):
                    done.append(ui.t("setup.done.login"))
            elif with_server:
                done.append(ui.t("setup.done.login"))
        elif w.ask(ui.t("setup.auto.q"), ui.t("setup.auto.explain.windows" if IS_WINDOWS else "setup.auto.explain.linux"),
                   ui.t("setup.auto.yes.desc"), ui.t("setup.auto.no.desc")):
            with_server = w.ask(ui.t("setup.login.q"), ui.t("setup.login.explain"))
            if install_task(ui, with_server):
                done.append(ui.t("setup.done.auto", kind=ui.t("kind." + (scheduler_kind() or "manual"))))
                if with_server:
                    done.append(ui.t("setup.done.login"))
    else:
        print()
        ui.say("install.unsupported")

    # 5b. a shortcut that opens the widget in one double-click
    if (IS_WINDOWS or IS_LINUX) and w.ask(ui.t("setup.shortcut.q"), ui.t("setup.shortcut.explain")):
        if any(p.exists() for p in shortcut_paths()):
            print(ui.t("setup.shortcut.already"))
            done.append(ui.t("setup.done.shortcut"))
        elif make_shortcut(ui):
            done.append(ui.t("setup.done.shortcut"))

    # 6. open the widget now
    if w.ask(ui.t("setup.open.q"), ui.t("setup.open.explain"), default=not yes):
        if open_widget(ui):
            done.append(ui.t("setup.done.open", url=f"http://127.0.0.1:{DEFAULT_PORT}/"))

    # summary
    cfg = load_config()
    cfg["setup_done"] = True
    cfg["lang"] = ui.lang
    save_config(cfg)
    print()
    tui.heading(ui.t("setup.summary"))
    for line in done or [ui.t("setup.done.nothing")]:
        print("  ✓ " + line)
    print("  " + ui.t("setup.data", path=cu.display_path(DATA)))
    print("  " + ui.t("setup.undo"))
    print("  " + ui.t("setup.again"))
    if not yes:
        print()
        tui.pause(ui.t("setup.continue"))
    return ui


# --------------------------------------------------------------------------- command line

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="run.py",
        description="Claude Usage launcher. Without a command, an interactive menu opens.")
    p.add_argument("--lang", choices=LANGS, help="menu language (remembered for next time)")
    p.add_argument("--setup", action="store_true", help="run the quick setup (it also runs by itself the first time)")
    p.add_argument("--yes", action="store_true", help="with --setup: take every recommended answer without asking")
    sub = p.add_subparsers(dest="cmd", metavar="command")
    sub.add_parser("read", help="take a reading now")
    sub.add_parser("open", help="start the widget server (if needed) and open the widget in the browser")
    sub.add_parser("start", help="start the widget server in the background (no browser)")
    sub.add_parser("stop", help="stop the widget server")
    sub.add_parser("status", help="show the latest reading and what is set up")
    sub.add_parser("tests", help="run the project's tests")
    sub.add_parser("update", help="update the tracker from GitHub (git pull, or the latest ZIP); your data is kept")
    inst = sub.add_parser("install", help="set up automatic readings in the background (adaptive timing, 30 s to 10 min)")
    inst.add_argument("--with-server", action="store_true", help="also start the widget server at login")
    sub.add_parser("uninstall", help="remove automatic readings (your data is kept)")
    hb = sub.add_parser("hub", help="send every reading to a hub (an always-on machine running the server)")
    hb.add_argument("--url", help="the hub's address, e.g. http://nas.tailnet.ts.net:8765")
    hb.add_argument("--token", help="the hub's API token (its data/api_token file)")
    hb.add_argument("--off", action="store_true", help="stop sending readings to the hub")
    sc = sub.add_parser("shortcut", help="create a desktop / menu shortcut that opens the widget directly")
    sc.add_argument("--remove", action="store_true", help="remove that shortcut")
    return p


def fix_launcher_mode(folder: Path) -> None:
    """A ZIP update run by 1.5.0 writes `claude-usage` without the executable bit (its updater only knew the old name)."""
    if os.name != "posix":
        return
    try:
        launcher = folder / "claude-usage"
        mode = launcher.stat().st_mode
        if not mode & 0o100:
            launcher.chmod(mode | 0o111)
    except OSError:                                       # absent, or not ours to change: nothing to say
        pass


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    args = build_parser().parse_args(argv)
    fix_launcher_mode(ROOT.parent)
    cfg = load_config()
    lang = args.lang or cfg.get("lang")
    if args.lang and cfg.get("lang") != args.lang:
        cfg["lang"] = args.lang
        save_config(cfg)

    try:
        if args.setup or (args.cmd is None and not cfg.get("setup_done")):
            # first run (or --setup): the quick setup, then the menu (not after --yes: that is for scripts)
            ui = setup_wizard(Ui(lang or "en"), yes=args.yes, ask_language=not (args.lang or args.yes))
            if args.yes or args.cmd is not None:
                return 0
            main_menu(ui)
            return 0
        if args.cmd is None:
            if lang not in LANGS:                          # set up by an older version without a language: ask once
                lang = pick_language() or "en"
                cfg["lang"] = lang
                save_config(cfg)
            main_menu(Ui(lang))
            return 0
        ui = Ui(lang or "en")
        if args.cmd == "read":
            return 0 if read_now(ui) else 1
        if args.cmd == "open":
            return 0 if open_widget(ui) else 1
        if args.cmd == "start":
            return 0 if open_widget(ui, browser=False) else 1
        if args.cmd == "stop":
            return 0 if stop_server(ui) else 1
        if args.cmd == "status":
            return 0 if status(ui) else 1
        if args.cmd == "tests":
            return 0 if run_tests(ui) else 1
        if args.cmd == "update":
            return 0 if update_code(ui) else 1
        if args.cmd == "install":
            return 0 if install_task(ui, args.with_server) else 1
        if args.cmd == "uninstall":
            return 0 if remove_task(ui) else 1
        if args.cmd == "hub":
            return 0 if hub_setup(ui, args.url, args.token, args.off) else 1
        if args.cmd == "shortcut":
            return 0 if make_shortcut(ui, remove=args.remove) else 1
    except KeyboardInterrupt:
        print()
        return 130
    return 0
