# -*- coding: utf-8 -*-
"""Tests of launcher/update.py: ZIP update keeps app/data/, git update pulls or refuses local changes."""
import io
import os
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import poller
from launcher import update as upd


def make_zip(files: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for rel, text in files.items():
            z.writestr("claude-usage-main/" + rel, text)
    return buf.getvalue()


class ZipUpdate(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / "app" / "data").mkdir(parents=True)
        (self.root / "README.md").write_text("same", encoding="utf-8")
        (self.root / "app" / "run.py").write_text("old", encoding="utf-8")
        (self.root / "app" / "data" / "usage.csv").write_text("mine", encoding="utf-8")
        (self.root / "app" / "local-only.txt").write_text("kept", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_replaces_changed_code_and_keeps_data(self):
        data = make_zip({"README.md": "same", "app/run.py": "new", "app/run.sh": "#!/bin/sh\n",
                         "app/data/usage.csv": "theirs", "app/web/js/new.js": "x"})
        res = upd.update(self.root, fetch=lambda: data)
        self.assertEqual(res["how"], "zip")
        self.assertEqual(res["changed"], 3)                       # run.py, run.sh, new.js; README unchanged
        self.assertEqual((self.root / "app" / "run.py").read_text(encoding="utf-8"), "new")
        self.assertEqual((self.root / "app" / "data" / "usage.csv").read_text(encoding="utf-8"), "mine")
        self.assertTrue((self.root / "app" / "local-only.txt").exists())   # nothing is deleted
        self.assertFalse(list(self.root.rglob("*.update-tmp")))
        if os.name != "nt":
            self.assertTrue(os.access(self.root / "app" / "run.sh", os.X_OK))

    def test_second_run_is_up_to_date(self):
        data = make_zip({"app/run.py": "new"})
        upd.update(self.root, fetch=lambda: data)
        self.assertEqual(upd.update(self.root, fetch=lambda: data)["changed"], 0)

    def test_download_failure_is_an_update_error(self):
        def fail():
            raise OSError("offline")
        with self.assertRaises(upd.UpdateError) as ctx:
            upd.update(self.root, fetch=fail)
        self.assertEqual(ctx.exception.code, "download")

    def test_bad_archive_is_an_update_error(self):
        with self.assertRaises(upd.UpdateError):
            upd.update(self.root, fetch=lambda: b"not a zip")


@unittest.skipUnless(shutil.which("git"), "git not installed")
class GitUpdate(unittest.TestCase):
    def git(self, cwd, *args):
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
               "GIT_COMMITTER_EMAIL": "t@t", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, env=env)

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        origin, work, mine = self.tmp / "origin.git", self.tmp / "work", self.tmp / "mine"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
        subprocess.run(["git", "clone", "-q", str(origin), str(work)], check=True, capture_output=True)
        (work / "a.txt").write_text("1", encoding="utf-8")
        self.git(work, "add", "a.txt")
        self.git(work, "commit", "-q", "-m", "one")
        self.git(work, "push", "-q", "origin", "HEAD:main")
        subprocess.run(["git", "clone", "-q", str(origin), str(mine)], check=True, capture_output=True)
        (work / "a.txt").write_text("2", encoding="utf-8")
        self.git(work, "commit", "-q", "-am", "two")
        self.git(work, "push", "-q", "origin", "HEAD:main")
        self.mine = mine

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_pulls_new_commits(self):
        res = upd.update(self.mine)
        self.assertEqual(res["how"], "git")
        self.assertEqual(res["changed"], 1)
        self.assertEqual((self.mine / "a.txt").read_text(encoding="utf-8"), "2")
        self.assertEqual(upd.update(self.mine)["changed"], 0)

    def test_refuses_local_changes(self):
        (self.mine / "a.txt").write_text("local", encoding="utf-8")
        with self.assertRaises(upd.UpdateError) as ctx:
            upd.update(self.mine)
        self.assertEqual(ctx.exception.code, "dirty")
        self.assertEqual((self.mine / "a.txt").read_text(encoding="utf-8"), "local")

    def test_the_button_takes_the_official_main_whatever_the_remote_is(self):
        self.git(self.mine, "remote", "set-url", "origin", str(self.tmp / "somewhere-else"))
        self.assertEqual(upd.update(self.mine, url=str(self.tmp / "origin.git"))["changed"], 1)
        self.assertEqual((self.mine / "a.txt").read_text(encoding="utf-8"), "2")

    def test_the_button_leaves_another_branch_alone(self):
        self.git(self.mine, "switch", "-q", "-c", "mine")
        with self.assertRaises(upd.UpdateError) as ctx:
            upd.update(self.mine, url=str(self.tmp / "origin.git"))
        self.assertEqual((ctx.exception.code, ctx.exception.detail), ("branch", "mine"))
        self.assertEqual((self.mine / "a.txt").read_text(encoding="utf-8"), "1")


class PollerRestart(unittest.TestCase):
    def run_it(self, now, loads):
        lock = mock.Mock()
        with tempfile.TemporaryDirectory() as d, mock.patch.object(poller, "current_version", return_value=now), \
                mock.patch.object(poller.time, "sleep"), mock.patch.object(poller.restart, "loads", return_value=loads), \
                mock.patch.object(poller.restart, "replace_process") as replace:
            return poller.restart_if_updated(Path(d), "1.0.0", lock), replace.called, lock.close.called

    def test_only_on_a_new_version_that_loads(self):
        self.assertEqual(self.run_it("1.0.0", True), ("1.0.0", False, False))
        self.assertEqual(self.run_it("1.1.0", True), ("1.1.0", True, True))
        self.assertEqual(self.run_it("1.1.0", False), ("1.1.0", False, False))       # broken code: keeps running, and its lock


if __name__ == "__main__":
    unittest.main()
