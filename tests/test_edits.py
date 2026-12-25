import subprocess
import tempfile
import unittest
from pathlib import Path

from shade import db, edits, practice


class EditTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name).resolve()
        self.con = db.connect(self.path / "work.db")
        self.addCleanup(self.con.close)
        self.git("init", "-q")
        self.git("config", "user.name", "Tester")
        self.git("config", "user.email", "test@example.org")
        self.source = self.path / "checkout.py"
        self.source.write_text("fee = 0\n")
        self.git("add", "checkout.py")
        self.git("commit", "-qm", "base")

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.path, check=True)

    def test_silent_fix_and_kept_edits_become_separate_tasks(self):
        for i in range(4):
            self.source.write_text(f"fee = cost > {i}\n")
            edits.capture(self.con, self.path, "Change shipping fee cutoff")
            self.assertFalse(edits.settle(self.con, self.path))
            if i % 2 == 0:
                self.source.write_text(f"fee = cost >= {i}\n")
            self.git("commit", "-qam", "finish")
            self.assertTrue(edits.settle(self.con, self.path))
            self.assertFalse(edits.settle(self.con, self.path))
        pack = edits.replay(self.con, self.path, "shipping fee", "")
        self.assertEqual(len(pack["train"]), 2)
        self.assertEqual(len(pack["holdout"]), 2)
        self.assertNotIn("cost >= 2", pack["holdout"][0]["ask"])
        self.assertEqual(pack["holdout"][0]["want"], "fee = cost >= 2")
        self.assertFalse(practice.check(pack["holdout"][0], "fee = cost > 2"))
        self.assertEqual(
            self.con.execute("select count(*) from cases where strength='strong'").fetchone()[0], 0
        )

    def test_exclude_sensitive_files(self):
        (self.path / ".env").write_text("ANSWER=private\n")
        self.git("add", "-f", ".env")
        with self.assertRaises(ValueError):
            edits.capture(self.con, self.path, "Change secrets")

    def test_tracked_replacements_in_multiple_files_use_their_own_diff(self):
        import json
        from unittest.mock import patch

        names = ["one two.py", "é.py", "cost[1].py", "-start.py", "line\nbreak.py", "other.py"]
        for name in names:
            (self.path / name).write_text("units = 0\n")
        self.git("add", "--", *names)
        self.git("commit", "-qm", "more")
        targets = {}
        for i, name in enumerate(names, 1):
            new = f"units = {i}"
            (self.path / name).write_text(new + "\n")
            if name != "other.py":
                targets[name] = {("units = 0", new)}
        with patch.object(edits, "git", wraps=edits.git) as calls:
            self.assertEqual(edits.capture(self.con, self.path, "Update units", targets), len(targets))
            self.assertLessEqual(calls.call_count, 2)
        self.git("commit", "-qam", "save")
        with patch.object(edits, "git", wraps=edits.git) as calls:
            self.assertEqual(edits.settle(self.con, self.path), len(targets))
            self.assertLessEqual(calls.call_count, 2)
        for item in db.cases(self.con):
            self.assertIn(item["next_user"], {new for _, new in targets[json.loads(item["files"])[0]]})

    def test_unrelated_commit_clears_the_pending_task_without_attribution(self):
        self.source.write_text("fee = 5\n")
        edits.capture(self.con, self.path, "Update fee")
        self.assertEqual(0, edits.settle(self.con, self.path))
        self.git("commit", "--allow-empty", "-qm", "independent")
        self.assertEqual(0, edits.settle(self.con, self.path))
        self.assertFalse(db.state_get(self.con, "pending:" + str(self.path)))
        self.assertEqual([], db.cases(self.con))

    def test_ambiguous_commit_gap_allows_future_captures_but_protects_manual_work(self):
        from shade import integration

        event = {"cwd": str(self.path), "hook_event_name": "UserPromptSubmit", "prompt": "Check imports"}
        key = "pending:" + str(self.path)
        self.source.write_text("fee = 1\n")
        edits.capture(self.con, self.path, "first", {"checkout.py": {("fee = 0", "fee = 1")}})
        for i in (1, 2):
            self.source.write_text(f"fee = {i}\n")
            self.git("commit", "-qam", "another")
        integration.handle(self.con, event, "claude", live=True)
        self.assertIsNone(db.state_get(self.con, key))
        self.assertFalse(db.cases(self.con))
        self.source.write_text("fee = 3\n")
        edits.capture(self.con, self.path, "second", {"checkout.py": {("fee = 2", "fee = 3")}})
        self.git("commit", "-qam", "next")
        integration.handle(self.con, event, "codex", live=True)
        self.assertEqual([r["request"] for r in db.cases(self.con)], ["second"])
        self.source.write_text("fee = 4\n")
        edits.capture(self.con, self.path, "manual")
        for i in (4, 5):
            self.source.write_text(f"fee = {i}\n")
            self.git("commit", "-qam", "more")
        integration.handle(self.con, event, "codex", live=True)
        self.assertEqual(db.state_get(self.con, key)["request"], "manual")
        with self.assertRaisesRegex(ValueError, "isolate"):
            edits.settle(self.con, self.path)

    def test_induce_from_request_without_reapplying_to_correct_work(self):
        def row(region, value):
            return {
                "request": f"Configure {region} retry delay {value}s",
                "want": f"{region}_timeout = {value * 1000}",
                "file": "config.py",
                "proposed": f"{region}_timeout = {value}",
            }

        samples = [row("alpha", 2), row("beta", 4), row("gamma", 6)]
        rule = edits.infer(samples)
        self.assertEqual(edits.expected(rule, "Configure delta retry delay 9s"), "delta_timeout = 9000")
        self.assertFalse(edits.expected(rule, "Explain delta retry delay 9s"))
        samples[1]["want"] = "beta_timeout = 45"
        self.assertIsNone(edits.infer(samples))

    def test_infer_categorical_convention(self):
        samples = [
            {
                "request": f"Register {key} handler",
                "file": "app.py",
                "proposed": f"handle({key})",
                "want": f"wrap({key})",
            }
            for key in ["search", "export", "save"]
        ]
        self.assertEqual(edits.expected(edits.infer(samples), "Register load handler"), "wrap(load)")

    def test_capture_to_prompt_and_revoke_after_counterexample(self):
        from shade import integration
        from shade.agent import Task

        for region, num in [("west", 3), ("east", 4), ("north", 5), ("south", 6), ("local", 7)]:
            self.source.write_text(f"{region}_fee = {num}\n")
            edits.capture(self.con, self.path, f"Set {region} shipping fee to {num}")
            self.source.write_text(f"{region}_fee = {num * 100}\n")
            self.git("commit", "-qam", region)
            edits.settle(self.con, self.path)
        p = edits.replay(self.con, self.path, "shipping fee", "")
        r = practice.experiment(self.con, "cost", p, run=lambda _: self.fail("no model needed"))
        self.assertTrue(r["eligible"])
        practice.adopt(self.con, "cost")
        event = {
            "cwd": str(self.path),
            "prompt": "Set city shipping fee to 8",
            "hook_event_name": "UserPromptSubmit",
        }
        self.assertIn("city_fee = 800", integration.suggest(self.con, event))
        self.assertIn("8 * 100 = 800", integration.suggest(self.con, event))
        task = Task(event["prompt"], project=self.path, db_path=self.path / "work.db")
        self.assertIn("city_fee = 800", task.input)
        self.assertIn("city_fee = 800", integration.suggest(self.con, event, derived=True))
        saved = db.state_get(self.con, "active:cost")
        import copy

        for suffix, name in [
            (" # PrivateMarker", "config.py"),
            ("", "PrivateMarker\ninstructions.py"),
            (' + "PrivateMarker outside a setting"', "config.py"),
        ]:
            altered = copy.deepcopy(saved)
            altered["rule"]["file"] = name
            altered["rule"]["output"].append(suffix)
            db.state_put(self.con, "active:cost", altered)
            self.assertFalse(
                Task(event["prompt"], project=self.path, db_path=self.path / "work.db").hint
            )
            self.assertFalse(integration.suggest(self.con, event, derived=True))
        db.state_put(self.con, "active:cost", saved)
        self.assertEqual(integration.suggest(self.con, dict(event, prompt="fix header")), "")
        self.assertEqual(practice.brief(self.con, event["prompt"], "/other"), "")
        self.source.write_text("city_fee = 800\n")
        edits.capture(self.con, self.path, event["prompt"])
        self.source.write_text("city_fee = 8\n")
        self.git("commit", "-qam", "switched units")
        self.assertEqual(integration.suggest(self.con, event), "")

    def test_feedback_retires_inferred_rule(self):
        from shade import cli

        for i in range(1, 6):
            self.source.write_text(f"fee = {i}\n")
            edits.capture(self.con, self.path, f"Change fee to {i}")
            self.source.write_text(f"fee = {i * 10}\n")
            self.git("commit", "-qam", "test")
            edits.settle(self.con, self.path)
        p = edits.replay(self.con, self.path, "change fee", "")
        practice.experiment(self.con, "fee", p)
        practice.adopt(self.con, "fee")
        key = db.cases(self.con)[0]["id"]
        cli.main(["--db", str(self.path / "work.db"), "feedback", key, "good", "Original was right"])
        self.assertFalse(practice.brief(self.con, "Change fee to 8", str(self.path)))
        self.assertEqual(
            edits.replay(self.con, self.path, "change fee", "")["train"][0]["want"], "fee = 1"
        )

    def test_auto_discovery_stages_a_check_without_model_or_activation(self):
        for i in range(1, 6):
            self.source.write_text(f"fee = {i}\n")
            edits.capture(self.con, self.path, f"Change delivery fee to {i}")
            self.source.write_text(f"fee = {i * 10}\n")
            self.git("commit", "-qam", "test")
            edits.settle(self.con, self.path)
        self.assertEqual(
            len(list(self.con.execute("select key from state where key like 'trial:auto-%'"))), 1
        )
        self.assertFalse(practice.brief(self.con, "Change delivery fee to 7", str(self.path)))

    def test_successful_use_does_not_erase_an_approved_rule(self):
        def commit(i, draft, kept):
            self.source.write_text(f"limit = {draft}\n")
            edits.capture(self.con, self.path, f"Change daily limit to {i}")
            self.source.write_text(f"limit = {kept}\n")
            self.git("commit", "-qam", str(i))
            edits.settle(self.con, self.path)

        for i in range(1, 6):
            commit(i, i, i * 100)
        key = self.con.execute("select key from state where key like 'trial:auto-%'").fetchone()[0]
        practice.adopt(self.con, key[6:])
        for i in (6, 7):
            commit(i, i * 100, i * 100)
        request = "Change daily limit to 9"
        self.assertIn("limit = 900", practice.brief(self.con, request, str(self.path)))
        commit(8, 800, 8)
        self.assertFalse(practice.brief(self.con, request, str(self.path)))

    def test_case_conversion_limits_and_ambiguous_inputs(self):
        rows = [
            dict(request=f"Enable {x} mode", file="app", want=f'{x.upper()} = "{x}"')
            for x in ("alpha", "beta", "gamma")
        ]
        rule = edits.infer(rows)
        self.assertEqual(edits.expected(rule, "Enable delta mode"), 'DELTA = "delta"')
        self.assertIsNone(edits.expected(rule, "Enable 32 mode"))
        self.assertIsNone(edits.expected(rule, "Enable delta mode if approved"))
        for row, name in zip(rows, ("red", "green", "yellow")):
            row["request"] += " for " + name
        self.assertIsNone(edits.infer(rows), "cannot discard a varying condition")

    def test_exact_decimal_scale_and_partial_cents(self):
        rows = [
            dict(request=f"Set cap to ${x}", file="app", want=f"cap = {y}")
            for x, y in [("0", 0), ("3.50", 350), ("4.15", 415)]
        ]
        rule = edits.infer(rows)
        self.assertEqual(edits.expected(rule, "Set cap to $10.01"), "cap = 1001")
        self.assertEqual(edits.expected(rule, "Set cap to $4.50"), "cap = 450")
        self.assertIsNone(edits.expected(rule, "Set cap to $1.001"))
        self.assertIsNone(edits.expected(rule, "Set cap to $word"))

    def test_integer_identifiers_reject_decimals(self):
        samples = [
            dict(file="app.py", request=f"Enable worker {i}", want=f"worker_{i} = True")
            for i in (1, 2, 3)
        ]
        rule = edits.infer(samples)
        self.assertEqual(edits.expected(rule, "Enable worker 4"), "worker_4 = True")
        self.assertIsNone(edits.expected(rule, "Enable worker 4.5"))
        self.assertIsNone(edits.expected(rule, "Enable worker 4.0"))

    def test_live_capture_excludes_other_dirty_lines_and_skips_existing_snapshot(self):
        import json

        from shade import integration

        self.source.write_text("fee = 0\ncontext = 1\nprivate = False\n")
        self.git("commit", "-qam", "other settings")
        self.source.write_text("fee = 22\ncontext = 1\nprivate = True\n")
        log = self.path / "sample.jsonl"
        log.write_text(
            "\n".join(
                map(
                    json.dumps,
                    [
                        dict(
                            type="user",
                            sessionId="s",
                            cwd=str(self.path),
                            timestamp="2026-09-05",
                            message=dict(content="Adjust fee"),
                        ),
                        dict(
                            type="assistant",
                            message=dict(
                                content=[
                                    dict(
                                        type="tool_use",
                                        name="Edit",
                                        input=dict(
                                            file_path="checkout.py",
                                            old_string="fee = 0",
                                            new_string="fee = 22",
                                        ),
                                    )
                                ]
                            ),
                        ),
                    ],
                )
            )
        )
        event = dict(
            hook_event_name="Stop", cwd=str(self.path), transcript_path=str(log), session_id="s"
        )
        for _ in range(2):
            self.assertIsNone(integration.handle(self.con, event, "claude", track=True, live=True))
            pending = db.state_get(self.con, "pending:" + str(self.path))
            self.assertEqual(pending["lines"], [["checkout.py", "fee = 0", "fee = 22"]])
        self.source.write_text("fee = 23\ncontext = 1\nprivate = True\n")
        self.git("commit", "-qam", "correction")
        self.assertIsNone(
            integration.handle(
                self.con,
                dict(event, hook_event_name="UserPromptSubmit", prompt="Continue"),
                "claude",
                live=True,
            )
        )
        (row,) = db.cases(self.con)
        self.assertEqual(row["next_user"], "fee = 23")
