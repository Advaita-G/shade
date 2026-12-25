import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from shade import cli, db


class IntegrationTest(unittest.TestCase):
    def test_installed_hook_form_and_full_parser_are_equivalent(self):
        from contextlib import redirect_stderr

        with tempfile.TemporaryDirectory() as root, patch("shade.integration.hook") as hook:
            db_file = str(Path(root) / "sample.db")
            for host in ("claude", "codex"):
                prefix = ["--db", db_file, "hook", host]
                cli.main(prefix + ["--live", "--track"])
                hook.assert_called_once_with(host, db_file, live=True, track=True)
                hook.reset_mock()
                cli.main(prefix + ["--track", "--live"])
                hook.assert_called_once_with(
                    host, db_file, live=True, track=True, learn_chat=False, coaching=False
                )
                hook.reset_mock()
                for bad in (prefix + ["--live", "--unrelated"], ["hook", "unknown", "--live"]):
                    with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                        cli.main(bad)
                    hook.assert_not_called()

    def test_real_entry_points(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "lib.db"
            con = db.connect(path)
            for i in range(30):
                con.execute(
                    "insert into cases(id,session,ts,label,request) values (?,?,?,'bad','prior')",
                    (str(i), str(i), "2025-04-01"),
                )
            db.state_put(con, "gate_on", True)
            con.close()
            for agent in ("claude", "codex"):
                for tested in (False, True):
                    if agent == "claude":
                        blocks = [
                            {
                                "type": "tool_use",
                                "name": "Edit",
                                "input": {"file_path": "test.js", "old_string": "a", "new_string": "b"},
                            }
                        ]
                        if tested:
                            blocks.append(
                                {"type": "tool_use", "name": "Bash", "input": {"command": "npm test"}}
                            )
                        blocks.append({"type": "text", "text": "Tests passed."})
                        records = [
                            {
                                "type": "user",
                                "sessionId": "c",
                                "message": {"content": "Fix header"},
                                "timestamp": "2026-12-01",
                                "cwd": root,
                            },
                            {"type": "assistant", "message": {"content": blocks}},
                        ]
                    else:
                        inputs = [
                            {"type": "message", "role": "user", "content": "Fix header"},
                            {
                                "type": "custom_tool_call",
                                "name": "apply_patch",
                                "input": "*** Update File: test.js\n-a\n+b\n*** End Patch",
                            },
                        ]
                        if tested:
                            inputs.append(
                                {
                                    "type": "function_call",
                                    "name": "exec_command",
                                    "arguments": '{"cmd":"npm test"}',
                                }
                            )
                        inputs.append(
                            {"type": "message", "role": "assistant", "content": "Tests passed."}
                        )
                        records = [
                            {"type": "response_item", "payload": data, "timestamp": "2026-12-01"}
                            for data in inputs
                        ]
                    transcript = Path(root) / (agent + ".jsonl")
                    transcript.write_text("".join(json.dumps(r) + "\n" for r in records))
                    data = json.dumps(
                        {"hook_event_name": "Stop", "cwd": root, "transcript_path": str(transcript)}
                    )
                    with patch("sys.stdin", io.StringIO(data)), redirect_stdout(io.StringIO()) as out:
                        cli.main(["--db", str(path), "hook", agent])
                    if tested:
                        self.assertEqual(out.getvalue(), "")
                    else:
                        self.assertEqual(json.loads(out.getvalue())["decision"], "block")
