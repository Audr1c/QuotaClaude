#!/usr/bin/env python3
"""Build the launchers and icons (what `make` calls).   python tools/build.py [help|all|windows|linux|icons|desktop|clean]

Needs `pip install ziglang` (and `pip install pillow` for the icons). Pure Python: works on Windows, Linux, macOS."""
import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BIN = ROOT.parent                       # launchers go next to the README, one level above app/
LAUNCHERS = ("claude-usage.exe", "claude-usage")


def need(module, package, why):
    """Make sure a pip package is installed: offer to install it, or explain how."""
    if importlib.util.find_spec(module):
        return
    print(f"\nMissing Python package '{package}' ({why}).")
    answer = "n"
    if sys.stdin.isatty():
        answer = input(f"Install it now with:  {sys.executable} -m pip install {package}  ? [Y/n] ").strip().lower() or "y"
    if answer.startswith("y"):
        subprocess.check_call([sys.executable, "-m", "pip", "install", package])
    else:
        sys.exit(f"Install it yourself, then run this again:\n  {sys.executable} -m pip install {package}")


def zig(target, out, *sources):
    need("ziglang", "ziglang", "the compiler that builds the launchers for Windows and Linux")
    cmd = [sys.executable, "-m", "ziglang", "cc", "-target", target] + (["-municode"] if "windows" in target else []) \
        + ["-Os", "-s", "-o", str(BIN / out)] + [str(ROOT / s) for s in sources]
    print(" ".join(cmd))
    subprocess.check_call(cmd, cwd=ROOT)


def desktop():
    """Install a Linux applications-menu entry pointing at this folder."""
    home = Path.home()
    apps, icons = home / ".local/share/applications", home / ".local/share/icons"
    apps.mkdir(parents=True, exist_ok=True)
    icons.mkdir(parents=True, exist_ok=True)
    icon = icons / "claude-usage.png"
    shutil.copy(ROOT / "assets" / "icon-256.png", icon)
    text = (ROOT / "linux" / "claude-usage.desktop.in").read_text(encoding="utf-8")
    text = text.replace("@DIR@", str(BIN)).replace("@ICON@", str(icon))
    (apps / "claude-usage.desktop").write_text(text, encoding="utf-8")
    # the entry and icon installed under the old name (up to 1.5.0)
    (apps / "claude-usage-tracker.desktop").unlink(missing_ok=True)
    (icons / "claude-usage-tracker.png").unlink(missing_ok=True)
    print("Menu entry installed: Claude Usage")


HELP = """Claude Usage - build helper

Builds the tiny launchers (they only start run.bat / run.sh) and the icons.
Nothing is built until you pick a target:

  make all        build both launchers next to the README   (Windows .exe with icon + Linux binary)
  make windows    build claude-usage.exe only
  make linux      build claude-usage only
  make desktop    build the Linux binary and add "Claude Usage" to your applications menu
  make icons      regenerate the icons in assets/ and web/ from tools/make_icons.py (needs Pillow)
  make clean      delete the two built launchers

Requirements: Python 3 and `pip install ziglang` (the compiler, cross-compiles for both systems).
Run this from the app/ folder.
No make installed (typical on Windows)? Same targets:  python tools/build.py <target>
"""


def main():
    what = sys.argv[1] if len(sys.argv) > 1 else "help"
    if what in ("help", "-h", "--help"):
        print(HELP)
        return
    if what in ("windows", "all"):
        zig("x86_64-windows-gnu", "claude-usage.exe", "tools/launcher.c", "assets/app.rc")
    if what in ("linux", "all"):
        zig("x86_64-linux-musl", "claude-usage", "tools/launcher.c")
    if what == "icons":
        need("PIL", "pillow", "draws the icons")
        subprocess.check_call([sys.executable, str(ROOT / "tools" / "make_icons.py")])
    if what == "desktop":
        zig("x86_64-linux-musl", "claude-usage", "tools/launcher.c")
        desktop()
    if what == "clean":
        for name in LAUNCHERS:
            (BIN / name).unlink(missing_ok=True)
    if what not in ("help", "all", "windows", "linux", "icons", "desktop", "clean"):
        sys.exit(f"unknown target: {what}")


if __name__ == "__main__":
    main()
