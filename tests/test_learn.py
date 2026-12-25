"""Synthetic chats and a fake CLI, isolated from both agent accounts."""

import io
import json
import os
import sys
import time
from pathlib import Path
from unittest.mock import patch

from shade import db, learn, look, lookback, reader, rules
from shade.model import Turn
from tests.test_live import LiveFixture

RULE = "Include the requested draft in your reply"


class ReaderTest(LiveFixture):
    def test_codex_only_with_private_stdin_and_multiple_temporary_pictures(self):
        fake = self.path / "codex"
        fake.write_text(f"#!{sys.executable}\n" + """
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
files = [Path(args[i+1]) for i, a in enumerate(args) if a == '--image']
assert [f.read_bytes() for f in files] == [b'left', b'right']
assert os.environ['SHADE_INNER'] == '1'
assert args[args.index('--sandbox')+1] == 'read-only'
assert '--ephemeral' in args and 'shell_tool' in args and '--ignore-user-config' in args
assert sys.stdin.read() == 'private input' and not any('private' in a for a in args if not a.startswith('/'))
print(json.dumps(dict(folder=os.getcwd())))
""")
        fake.chmod(0o700)
        with patch.dict(os.environ, PATH=self.root):
            self.cli("look", "on")
            self.assertEqual(look.selected(self.con), "codex")
            result = reader.call("private input", [b"left", b"right"], agent="codex")
            self.assertFalse(Path(result["folder"]).exists())
            with self.assertRaises(SystemExit):
                self.cli("look", "on", "--with", "claude")


class LearningTest(LiveFixture):
    def job(self, token="first"):
        db.state_put(self.con, learn.JOB, dict(token=token, status="running", used=0, agent="codex",
                                              days=None, until=time.time() + 200))
        return learn.Run(self.con, token)

    def test_consent_precedes_even_the_local_scan_and_offer_only_appears_once(self):
        with patch("shade.lookback.collect") as collect, patch("shade.learn.start") as start:
            self.assertIn("tokens", self.cli("learn", "--offer"))
            self.assertFalse(self.cli("learn", "--offer"))
            with patch("sys.stdin", io.StringIO()), self.assertRaises(SystemExit):
                self.cli("learn")
            collect.assert_not_called()
            start.assert_not_called()

    def test_checkpoint_survives_failure_without_resending_processed_chats(self):
        source = self.path / "projects" / "example"
        source.mkdir(parents=True)
        for sid in ("red", "gold"):
            seq = [("user", "Write a draft"), ("assistant", "Saved in a file " + sid),
                   ("user", "No, put the draft in the reply"), ("assistant", "Here is the draft " + sid),
                   ("user", "Perfect!")]
            rows = [dict(type=r, sessionId=sid, cwd=self.root, timestamp="2026-01-01",
                         message=dict(content=t if r == "user" else [dict(type="text", text=t)])) for r, t in seq]
            (source / (sid + ".jsonl")).write_text("broken\n" + "\n".join(map(json.dumps, rows)))

        def response(prompt, *args):
            if "HELPER:" in prompt:
                return {"0": RULE, "1": RULE}
            if prompt.startswith(lookback.MERGE):
                return [{"rule": RULE, "from": [0, 1]}]
            self.fail("Learning asks only these two questions.")

        with patch("shade.db.agent_home", return_value=self.path):
            with patch("shade.lookback.answer", side_effect=ValueError("offline")):
                self.job().work()
            self.assertIn("paused", self.cli("learn"))
            with patch("shade.lookback.answer", side_effect=response), patch("shade.look.which", return_value="/bin/codex"):
                for key in ("look_on", "look_text"):
                    db.state_put(self.con, key, True)
                self.job("resume").work()
            self.assertIn(RULE, self.cli("lookback"))
            said = db.state_get(self.con, learn.SAID)
            self.assertEqual([(s["rule"], s["said"]) for s in said], [(RULE, "No, put the draft in the reply")] * 2)
            self.assertFalse(rules.active(self.con, self.root))
            self.cli("learn", "--keep", "1")
            rows = learn.attach(self.con, rules.active(self.con, self.root))
            self.assertFalse(rows[0]["reminder"])
            self.assertTrue(rows[0]["examples"][0]["accepted"])
            with patch("shade.lookback.answer") as answer, patch("shade.collect.claude.iter_session") as parse:
                self.job("later").work()
                parse.assert_not_called()
                answer.assert_not_called()
            self.cli("learn", "--forget")
            self.assertFalse(self.con.execute("select 1 from state where key glob 'learn:*'").fetchone())

    def test_one_failed_answer_is_asked_again_and_two_end_the_run(self):
        worker = self.job()
        with patch("shade.lookback.answer", side_effect=[ValueError("slow"), {"0": RULE}]) as answer:
            self.assertEqual(worker.call("x"), {"0": RULE})
            self.assertEqual(answer.call_count, 2)
        with patch("shade.lookback.answer", side_effect=ValueError("down")) as answer:
            with self.assertRaises(ValueError):
                worker.call("x")
            self.assertEqual(answer.call_count, 2)

    def test_throwaway_chats_teach_nothing(self):
        for cwd, want in (("/private/tmp/claude-501/x/app", False), ("/tmp/claude-501/x", False), ("/tmp/shop", True)):
            turn = Turn("s", 0, "today", cwd, "claude", "No, use blue")
            self.assertEqual(bool(lookback.allowed(self.con, turn)), want, cwd)

    def test_the_newest_chats_are_read_first(self):
        folder = self.path / "projects" / "example"
        folder.mkdir(parents=True)
        for age, name in ((30, "old"), (1, "new"), (10, "middle")):
            path = folder / (name + ".jsonl")
            path.write_text("{}")
            os.utime(path, (time.time() - age * 86400,) * 2)
        with patch("shade.db.agent_home", return_value=self.path):
            self.assertEqual([p.stem for p, _, _ in lookback.sources()], ["new", "middle", "old"])
            self.assertEqual([p.stem for p, _, _ in lookback.sources(5)], ["new"])

    def test_stopped_or_over_budget_worker_does_not_send(self):
        worker = self.job()
        with patch("shade.lookback.answer") as answer:
            with self.assertRaises(learn.Paused):
                worker.call("x" * (learn.LIMIT + 1))
            self.cli("learn", "--stop")
            with self.assertRaises(learn.Paused):
                worker.call("other")
            answer.assert_not_called()

    def test_two_wrong_stops_make_a_reminder(self):
        self.job()
        group = dict(rule=RULE, count=2, projects=[self.root], chats=["x", "y"], last="today",
                     examples=[dict(broken="Read the file")])
        db.state_put(self.con, learn.PROFILE, dict(learn.profile(self.con), rules=[group]))
        self.cli("learn")
        self.cli("learn", "--keep", "1")
        rows = learn.attach(self.con, rules.active(self.con, self.root))
        self.assertFalse(rows[0]["reminder"])
        turn = Turn(self.sid, 1, "today", self.root, "codex", "Draft it", final="Document awaits you")
        reply = Turn(self.sid, 2, "later", self.root, "codex", "Shade was wrong")
        learn.remember(self.con, turn, rows, [])
        missed = Turn(self.sid, 2, "later", self.root, "codex", "That was wrong",
                      final=f'Shade: this broke your rule "{RULE}".')
        self.assertFalse(learn.feedback(self.con, [turn, missed], False))
        self.assertEqual(learn.profile(self.con)["rules"][0]["examples"][0]["broken"], turn.final)
        notices = []
        for i in range(2):
            learn.remember(self.con, turn, rows, [(rows[0], "reason")])
            if i:
                turn.final = "The reader was wrong because the draft was attached."
                learn.feedback(self.con, [turn], True)
                reply.request = "Start a new project"
            notices.append(learn.feedback(self.con, [turn, reply], False))
            self.assertFalse(learn.feedback(self.con, [turn, reply], False))
        self.assertEqual([bool(n) for n in notices], [False, True])
        self.assertTrue(rules.active(self.con, self.root)[0]["reminder"])
        self.assertEqual(learn.profile(self.con)["rules"][0]["examples"][0]["accepted"], "Document awaits you")
