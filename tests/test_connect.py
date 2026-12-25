import io
import json
import os
import shlex
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from shade import cli


class ConnectionTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "Owner's files"
        self.root.mkdir()
        self.path = self.root / "trial data.db"
        env = patch.dict(
            os.environ,
            HOME=str(self.root),
            CODEX_HOME=str(self.root / "profile"),
            CLAUDE_CONFIG_DIR=str(self.root / ".cc"),
        )
        env.start()
        self.addCleanup(env.stop)
        self.paths = {
            "claude": self.root / ".cc/settings.json",
            "codex": self.root / "profile/hooks.json",
        }

    def invoke(self, agent, *args):
        with redirect_stdout(io.StringIO()) as out:
            cli.main(["--db", str(self.path), "connect", agent, *args])
        return out.getvalue()

    @patch("shade.connect.check_runtime", return_value=None)
    def test_status_is_read_only_and_install_remove_preserve_neighboring_hooks(self, check):
        for agent, path in self.paths.items():
            before = self.path.exists()
            self.assertIn("0/5", self.invoke(agent))
            self.assertFalse(path.exists())
            self.assertEqual(self.path.exists(), before)
            path.parent.mkdir()
            cfg = {
                "other": [1, False],
                "hooks": {"Stop": [{"hooks": [{"command": "echo before", "type": "command"}]}]},
            }
            path.write_text(json.dumps(cfg))
            path.chmod(0o600)
            self.invoke(agent, "--install")
            installed = path.read_bytes()
            self.assertIn("5/5", self.invoke(agent))
            self.invoke(agent, "--install")
            self.assertEqual(path.read_bytes(), installed)
            stored = json.loads(installed)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            for kind in ("UserPromptSubmit", "PreToolUse", "Stop", "SessionStart", "SubagentStart"):
                entry = stored["hooks"][kind][-1]["hooks"][0]
                cmd = shlex.split(entry["command"])
                self.assertEqual(
                    cmd[:10],
                    [
                        "/usr/bin/nice",
                        "-n",
                        "12",
                        sys.executable,
                        "-I",
                        "-m",
                        "shade.cli",
                        "--db",
                        str(self.path),
                        "hook",
                    ],
                )
                self.assertEqual(cmd[10:], [agent, "--live"] + (["--track"] if kind == "Stop" else []))
                self.assertEqual(entry["timeout"], 120 if kind == "Stop" else 4)
            stored["fresh"] = "retained"
            path.write_text(json.dumps(stored))
            self.invoke(agent, "--remove")
            self.assertEqual(json.loads(path.read_text()), dict(cfg, fresh="retained"))
            self.assertFalse((path.parent / "config.toml").exists())
        self.assertEqual(check.call_count, 2)

    @patch("shade.connect.check_runtime", return_value=None)
    def test_an_older_stop_entry_gets_the_longer_limit(self, check):
        for agent, path in self.paths.items():
            path.parent.mkdir()
            self.invoke(agent, "--install")
            new = path.read_text()
            path.write_text(new.replace('"timeout": 120', '"timeout": 4'))
            self.assertIn("4/5", self.invoke(agent))
            self.invoke(agent, "--install")
            self.assertEqual(path.read_text(), new)
            path.write_text(new.replace('"timeout": 120', '"timeout": 4'))
            self.invoke(agent, "--remove")
            self.assertEqual(json.loads(path.read_text()), {})

    def test_bad_inputs_shadow_hooks_and_links_remain_untouched(self):
        path = self.paths["codex"]
        path.parent.mkdir()
        for raw in [
            "not json",
            "[]",
            '{"x":1,"x":2}',
            '{"hooks":[]}',
            '{"hooks":{"Stop":true}}',
            '{"hooks":{"Stop":[{"hooks":[{"type":"command","command":"shade hook codex --live"}]}]}}',
        ]:
            path.write_text(raw)
            with self.assertRaises(SystemExit):
                self.invoke("codex", "--install")
            self.assertEqual(path.read_text(), raw)
        path.unlink()
        other = self.root / "original"
        other.write_text("{}")
        path.symlink_to(other)
        with self.assertRaises(SystemExit):
            self.invoke("codex", "--install")
        self.assertTrue(path.is_symlink())
        self.assertEqual(other.read_text(), "{}")

    def test_scan_respects_the_profile_that_the_hooks_were_installed_into(self):
        for agent, branch in (("claude", "projects"), ("codex", "sessions")):
            selected = self.paths[agent].parent / branch / "group" / "current.jsonl"
            unrelated = self.root / ("." + agent) / branch / "group" / "other.jsonl"
            for log in (selected, unrelated):
                log.parent.mkdir(parents=True)
                log.touch()
            with (
                patch("shade.collect." + agent + ".parse_session", return_value=[]) as parser,
                redirect_stdout(io.StringIO()),
            ):
                cli.main(["--db", str(self.path), "learn", "--agent", agent])
                parser.assert_called_once_with(selected)
        with patch.dict(os.environ, CODEX_HOME="."), self.assertRaises(SystemExit):
            cli.main(["--db", str(self.path), "learn", "--agent", "codex"])

    @patch("shade.connect.check_runtime", return_value=None)
    def test_removing_an_incomplete_pair_does_not_add_an_empty_other_event(self, check):
        path = self.paths["claude"]
        self.invoke("claude", "--install")
        settings = json.loads(path.read_text())
        del settings["hooks"]["Stop"]
        path.write_text(json.dumps(settings))
        self.invoke("claude", "--remove")
        self.assertEqual(json.loads(path.read_text()), {})
