# -*- coding: utf-8 -*-
"""Automatic renewal of the expired token (renew.py). `claude` is always simulated: nothing real is run."""
import json
import os
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import claude_usage as cu
import renew
import settings

PAYLOAD = {"five_hour": {"utilization": 12, "resets_at": None}, "seven_day": {"utilization": 34, "resets_at": None}}


class RenewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home, self.data = Path(tmp.name) / "home", Path(tmp.name) / "data"
        self.home.mkdir()
        self.data.mkdir()
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_USAGE_TOKEN"}
        env.update(CLAUDE_CONFIG_DIR=str(self.home), ANTHROPIC_API_KEY="key", CLAUDE_CODE_OAUTH_TOKEN="other")
        for p in (mock.patch.dict(os.environ, env, clear=True), mock.patch.object(renew, "_failures", 0),
                  mock.patch.object(renew, "_next_try", 0.0), mock.patch.object(renew, "find_claude", lambda: "claude")):
            p.start()
            self.addCleanup(p.stop)
        self.creds("old", -5)

    def creds(self, token, minutes):
        at = cu.now_utc() + timedelta(minutes=minutes)
        (self.home / ".credentials.json").write_text(json.dumps(
            {"claudeAiOauth": {"accessToken": token, "expiresAt": int(at.timestamp() * 1000)}}), encoding="utf-8")

    def claude(self, renews):
        def run(cmd, **kw):
            if renews:
                self.creds("new", 480)
            return SimpleNamespace(returncode=0 if renews else 1)
        return mock.patch("renew.subprocess.run", side_effect=run)

    def test_renewed_then_read_in_the_same_reading(self):
        with self.claude(True) as run, mock.patch.object(cu, "fetch_usage", return_value=PAYLOAD) as fetch:
            row, error, state = cu.run(self.data)
        self.assertIsNone(error)
        self.assertEqual(row["five_hour_pct"], "12")
        fetch.assert_called_once_with("new")
        self.assertGreater(cu.parse_dt(state["token_expires_at"]), cu.now_utc())
        cmd, env = run.call_args.args[0], run.call_args.kwargs["env"]
        self.assertEqual(cmd[-1], "/usage")                     # never a prompt: it would use quota
        self.assertNotIn("ANTHROPIC_API_KEY", env)
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", env)
        self.assertEqual(env["CLAUDE_CONFIG_DIR"], str(self.home))

    def test_failure_keeps_the_error_and_waits_before_trying_again(self):
        with self.claude(False) as run, mock.patch.object(cu, "fetch_usage") as fetch:
            for _ in range(2):
                _, _, state = cu.run(self.data)
                self.assertEqual(state["error_code"], "token_expired")
            self.assertEqual(run.call_count, 1)
            renew._next_try = 0.0
            cu.run(self.data)
            self.assertEqual(run.call_count, 2)
        fetch.assert_not_called()

    def test_valid_token_does_not_run_claude(self):
        self.creds("tok", 60)
        with self.claude(True) as run, mock.patch.object(cu, "fetch_usage", return_value=PAYLOAD):
            cu.run(self.data)
        run.assert_not_called()

    def test_turned_off(self):
        settings.update({"renew_token": False}, self.data)
        with self.claude(True) as run:
            _, _, state = cu.run(self.data)
        run.assert_not_called()
        self.assertEqual(state["error_code"], "token_expired")

    def test_claude_missing_or_stuck(self):
        with mock.patch.object(renew, "find_claude", lambda: None):
            self.assertIn("not found", renew.attempt(self.data, lambda: False))
        renew._next_try = 0.0
        with mock.patch("renew.subprocess.run", side_effect=renew.subprocess.TimeoutExpired("claude", 25)):
            self.assertIn("did not answer", renew.attempt(self.data, lambda: False))


if __name__ == "__main__":
    unittest.main()
