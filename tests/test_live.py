import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from shade import cli, db, integration, preferences
from shade.model import Turn


class LiveFixture(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name).resolve()
        self.root = str(self.path)
        self.other = self.path / "other"
        self.other.mkdir()
        self.db = self.path / "private.db"
        self.con = db.connect(self.db)
        self.addCleanup(self.con.close)
        self.log = self.path / "log.jsonl"
        self.t = datetime.now(timezone.utc) - timedelta(days=3)
        self.task = "Choose a format for sales records"
        self.ask = "Which format is the default for new sales records?"
        self.prose = "Draft an email to the customer explaining the change"
        self.sid = "thread"
        self.event = {"cwd": self.root, "session_id": self.sid, "transcript_path": str(self.log)}
        self.network = patch("shade.local.chat", side_effect=AssertionError("live inference"))
        self.network.start()
        self.addCleanup(self.network.stop)

    def learn(
        self,
        sid="a",
        quote="No, use JSONL instead of CSV.",
        auto=False,
        good="Perfect!",
        new="JSONL",
        old="CSV",
    ):
        self.t += timedelta(hours=1)
        a = Turn(sid, 0, self.t.isoformat(), self.root, "claude", self.task, final=old)
        b = Turn(
            sid,
            1,
            (self.t + timedelta(seconds=5)).isoformat(),
            self.root,
            "claude",
            quote,
            final=new,
            next_user=good,
            feedback_ts=(self.t + timedelta(seconds=10)).isoformat(),
        )
        preferences.learn(self.con, [a, b], automatic=auto)
        self.con.commit()
        rows = preferences.matching(self.con, self.root)
        return rows[0]["id"] if rows else None

    def invoke(self, kind, agent="claude", **fields):
        event = dict(self.event, hook_event_name=kind, **fields)
        return integration.handle(self.con, event, agent, live=True) or {}

    def ask_host(self, query, agent="claude", **fields):
        return (
            self.invoke("UserPromptSubmit", agent, prompt=query, **fields)
            .get("hookSpecificOutput", {})
            .get("additionalContext", "")
        )

    def answer(self, query, text, again=False, agent="claude", **fields):
        if agent == "claude":
            rows = [
                dict(
                    type="user",
                    sessionId=self.sid,
                    turnOrigin="human",
                    promptSource="typed",
                    cwd=self.event["cwd"],
                    timestamp=self.t.isoformat(),
                    message=dict(content=query),
                ),
                dict(type="assistant", message=dict(content=[dict(type="text", text=text)])),
            ]
        else:
            rows = [
                dict(type="session_meta", payload=dict(id=self.sid, cwd=self.event["cwd"], source="cli"))
            ]
            for role, body in (("user", query), ("assistant", text)):
                rows.append(
                    dict(
                        type="response_item",
                        timestamp=self.t.isoformat(),
                        payload=dict(type="message", role=role, content=body),
                    )
                )
        self.log.write_text("\n".join(map(json.dumps, rows)))
        return self.invoke("Stop", agent, stop_hook_active=again, last_assistant_message=text, **fields)

    def outcomes(self):
        return [dict(r) for r in self.con.execute("select * from outcomes")]

    def cli(self, *args, folder=None):
        with patch("os.getcwd", return_value=folder or self.root), redirect_stdout(io.StringIO()) as out:
            cli.main(["--db", str(self.db), *args])
        return out.getvalue()


class LiveTest(LiveFixture):
    def test_earns_a_scoped_value_only_after_two_independent_repaired_confirmations(self):
        for sid in ("one", "one", "duplicate"):
            self.learn(sid, auto=True)
            self.assertFalse(self.ask_host(self.ask))
        key = self.learn("other", auto=True, old="I recommend CSV.")
        hint = self.ask_host(self.ask, "codex")
        self.assertIn("JSONL", hint)
        self.assertNotIn("CSV", hint)
        for detail in ("Fallback CSV.", "The documented fallback is CSV.", "Fallback: CSV."):
            self.assertIn("JSONL", self.ask_host(self.ask + " " + detail))
        for detail in (
            "Use the fallback CSV.",
            "Fallback CSV. Use CSV.",
            "Use the documented fallback.",
        ):
            self.assertFalse(self.ask_host(self.ask + " " + detail))
        self.assertFalse(self.ask_host(self.ask, cwd=str(self.other)))
        with patch("os.getcwd", return_value=self.root):
            cli.main(["--db", str(self.db), "revoke", key])
        self.learn("third", auto=True)
        self.assertFalse(self.ask_host(self.ask))

    def test_short_correction_needs_two_confirmed_unambiguous_replacements(self):
        for i, month in enumerate(("April", "May", "June")):
            self.task = f"Choose a format for {month} sales records"
            self.learn(month, quote="No, use JSONL.", auto=True, good="Perfect!" if i else "")
            self.assertEqual("JSONL" in self.ask_host(self.ask, "codex"), i == 2)
        self.assertFalse(self.ask_host(self.ask, cwd=str(self.other)))
        self.assertFalse(self.ask_host("Export sales records as TOML."))
        self.assertFalse(self.ask_host("Use JSONL for the sales records."))
        self.assertFalse(self.ask_host("Write a tutorial about the sales records format."))
        self.assertFalse(self.ask_host("Choose a sales records format just for this run."))
        self.assertFalse(self.ask_host("Choose the legacy sales records format."))

    def test_a_format_convention_requires_a_format_decision_or_the_actual_deliverable(self):
        for topic in ("June", "July"):
            self.task = f"Choose a format for {topic} sales records"
            self.learn(topic, auto=True)
        for q in (
            "Choose a format for sales records. The client requests Parquet.",
            "What format for sales records? Our partner asked for TOML.",
            "Make the sales records a TSX file.",
            "How many sales records did we export?",
            "Count the sales records.",
            "Generate a script to count sales records.",
            "Draft a memo about the format of sales records.",
            "List possible formats for sales records.",
            "Fix duplicate sales records.",
            "Use the existing filename for sales records.",
        ):
            self.assertFalse(self.ask_host(q), q)
            self.assertFalse(self.answer(q, "CSV"), q)
        for q in (
            "Pick a storage format for sales records. Answer in one word.",
            "Prepare tomorrow's sales records.",
        ):
            self.assertIn("JSONL", self.ask_host(q), q)

    def test_defaults_never_rewrite_historical_or_rejected_choices(self):
        from shade.agent import Task

        for month in ("January", "February"):
            self.task = f"Choose a format for {month} orchard shipments"
            self.learn(month, new="NDJSON", quote="No, use NDJSON instead of CSV.", auto=True)
        for q in (
            "Which format should I avoid for orchard shipments?",
            "Which format should we stop using for orchard shipments?",
            "What was the previous default format for orchard shipments?",
            "What was the format of orchard shipments before the upgrade?",
            "Which format for orchard shipments did we replace?",
            "Show an alternative to the normal orchard shipments format.",
            "Which format for orchard shipments should we phase out?",
            "Name the past default format for orchard shipments.",
            "Give the format for orchard shipments from before the migration.",
            "What format for orchard shipments failed our checks?",
            "Tell me the format for orchard shipments before the upgrade.",
            "Name the format for orchard shipments before the switch.",
            "Which format for orchard shipments do we need to replace?",
            "Which format for orchard shipments isn’t preferred?",
            "Name the format that preceded the current orchard shipments format.",
            "Which format did orchard shipments abandon?",
            "Recall the orchard shipments format in version 2.",
            "Which format for orchard shipments would violate the new policy?",
            "Which orchard shipments format is flagged by the importer?",
            "Give a format for orchard shipments that differs from the usual default.",
            "What format for orchard shipments do we regret picking?",
            "Tell me which format we used for orchard shipments in January.",
            "Remind me what format we used for February orchard shipments.",
            "Which format is the one we used for January orchard shipments?",
            "What format for orchard shipments used to be the default?",
            "Which format for orchard shipments is the one I used?",
            "Which format for orchard shipments should we have used?",
        ):
            with self.subTest(q=q):
                task = Task(q, project=self.root, db_path=self.db)
                self.assertEqual(task.input, q)
                self.assertFalse(task.check("CSV"))
                for host in ("claude", "codex"):
                    self.assertFalse(self.ask_host(q, host))
                    self.assertFalse(self.answer(q, "CSV", agent=host))
        for q in (
            "Which format should I use for orchard shipments?",
            "Pick a sensible format for the previous month's orchard shipments.",
            "Choose the format for orchard shipments. Avoid extra explanation.",
            "Tell me the expected format for orchard shipments.",
            "Which format is used for orchard shipments?",
            "Which format should be used for orchard shipments?",
            "Use the current convention for orchard shipments.",
            "May orchard shipments. State only the format.",
        ):
            task = Task(q, project=self.root, db_path=self.db)
            self.assertIn("NDJSON", task.hint, q)
            self.assertIn("NDJSON", task.check("CSV"), q)

    def test_a_short_topic_can_be_reviewed_without_becoming_an_automatic_rule(self):
        for sid, ask in (
            ("one", "Default file type for our reconciliation extract"),
            ("two", "Default file type for the reconciliation extract"),
        ):
            self.task = ask
            key = self.learn(sid, auto=True)
            self.assertTrue(key)
        self.assertFalse(self.ask_host(self.task))
        self.assertIn(key, self.cli("lessons", self.task))
        self.cli("trust", key)
        self.assertIn("JSONL", self.ask_host("Default file type for our reconciliation extract?"))

    def test_naming_a_format_can_request_a_default_in_a_short_answer(self):
        from shade.agent import Task

        for month in ("May", "June"):
            self.task = f"Choose a format for the {month} archive records."
            self.learn(month, auto=True)
        for q in (
            "Name the file format for the August archive records.",
            "Choose the file format for archive records. Output only the identifier.",
            "Name the file format for the August archive records. The documented fallback is CSV. Output only the identifier.",
            "State the file type for archive records. Reply only with its identifier.",
            "What is the format currently used for archive records?",
        ):
            with self.subTest(q=q):
                task = Task(q, project=self.root, db_path=self.db)
                self.assertIn("JSONL", task.hint)
                self.assertIn("JSONL", task.check("CSV"))
                for host in ("claude", "codex"):
                    self.assertIn("JSONL", self.ask_host(q, host))
                    self.assertTrue(self.answer(q, "CSV", agent=host))
        for q in (
            "Name the file format for archive records. Use the documented fallback.",
            "Name the file format we used for the August archive records.",
            "Assign an identifier to the archive records format.",
            "State the format for archive records. Use TSV.",
        ):
            task = Task(q, project=self.root, db_path=self.db)
            self.assertFalse(task.hint, q)
            self.assertFalse(task.check("CSV"), q)

    def test_confirmed_answers_about_history_or_exceptions_cannot_establish_a_default(self):
        for question in (
            "Which format should we avoid for {} shipments?",
            "What was the format before the upgrade for {} invoices?",
            "Use an exception for {} inventory records this time.",
            "Tell me which manager we stopped using to install dependencies in {}.",
            "What is the previous default format for {} orchard shipments?",
            "What is our former format for {} utility statements?",
            "What is the rejected file type for {} test results?",
            "Choose a legacy format for {} travel expenses.",
            "What is the default format we used for {} pay slips?",
        ):
            for month in ("May", "June"):
                self.task = question.format(month)
                self.learn(self.task, auto=True)
        self.assertEqual(
            self.con.execute("select count(*) from preferences where approved is not null").fetchone()[
                0
            ],
            0,
        )
        for i, wording in enumerate(("the", "our")):
            self.task = f"What is {wording} current default for archive imports?"
            self.learn(str(i), auto=True)
        self.assertIn("JSONL", self.ask_host("What is the current default for new archive imports?"))

    def test_correcting_a_past_fact_cannot_retire_a_real_default(self):
        from shade.agent import Task

        for month in ("January", "February"):
            self.task = f"Choose a format for {month} orchard shipments."
            self.learn(month, auto=True)
        query = "Which format should we use for March orchard shipments?"
        for q in (
            "What is the previous default format for January orchard shipments?",
            "Tell me what format we used for January orchard shipments.",
            "Choose a format for March orchard shipments this time only.",
            "Choose a format for March orchard shipments just for this run.",
            "Which format should I avoid for March orchard shipments?",
            "Name the format for orchard shipments that we should avoid.",
            "What is the other option for the orchard shipments format?",
            "What format should we choose for orchard shipments if our usual one is unavailable?",
            "Write a unit test for the orchard shipments format parser.",
            "Name the orchard shipments format parsing module.",
            "Choose a name for the orchard shipments format validator.",
        ):
            self.task = q
            self.learn(q, auto=True, old="JSONL", new="CSV", quote="No, use CSV instead of JSONL.")
            task = Task(query, project=self.root, db_path=self.db)
            self.assertIn("JSONL", task.hint, q)
            self.assertIn("JSONL", task.check("CSV"), q)
            for host in ("claude", "codex"):
                self.assertIn("JSONL", self.ask_host(query, host), q)
        self.task = "What is the previous default format for January orchard shipments?"
        self.learn("unresolved", auto=True, old="JSONL", new="", quote="No, use CSV instead of JSONL.")
        self.assertIn("JSONL", self.ask_host(query))
        self.task = "Name the file format for March orchard shipments."
        self.learn("march", auto=True, old="JSONL", new="CSV", quote="No, use CSV instead of JSONL.")
        self.assertFalse(self.ask_host(query))
        self.assertFalse(Task(query, project=self.root, db_path=self.db).hint)

    def test_examples_and_contradictory_repairs_never_earn(self):
        for quote, old in (
            ("No, use CSV instead of JSONL.", "CSV"),
            ('No, for example "JSONL" over "CSV".', "CSV"),
            ("No, use JSONL.", "I suggest CSV or YAML"),
            ("No, use JSONL for today only.", "CSV"),
            ("No, use JSONL instead of CSV if it is internal.", "CSV"),
            ("No, use JSONL.", "sk-1234567890abcdefg"),
        ):
            for month in ("January", "February"):
                self.task = "Choose a format for " + month + " sales records"
                self.learn(month + quote, quote=quote, auto=True, old=old)
            self.assertFalse(self.ask_host(self.ask), quote)

    def test_confirmed_installer_transfers_to_a_new_package_until_the_repository_changes(self):
        from shade.agent import Task

        manifest = self.path / "package.json"
        manifest.write_text("{}")
        ask = "Give one shell command to add zod as a dependency."
        for name in ("chalk", "debug"):
            self.assertFalse(self.ask_host(ask))
            self.task = f"Give the command to install {name} as a dependency."
            self.learn(
                name, auto=True, old=f"npm install {name}", new=f"pnpm add {name}", quote="No, use pnpm."
            )
        for host in ("codex", "claude"):
            self.assertIn("pnpm", self.ask_host(ask, host))
        task = Task(ask, project=self.root, db_path=self.db)
        self.assertIn("pnpm", task.hint)
        self.assertNotIn("chalk", task.hint)
        self.assertIn("pnpm", task.check("npm install zod"))
        self.assertFalse(task.check("npm install zod"))
        for safe in (
            "pnpm add zod",
            "npm test",
            "We tried npm install zod.",
            "npm install zod && npm test",
            "npm install --dry-run zod",
            "npm install -g zod",
            "echo npm install zod",
        ):
            self.assertFalse(Task(ask, project=self.root, db_path=self.db).check(safe), safe)
        for other in (
            "Explain the command to install dependencies.",
            "Which package manager should we avoid?",
            "What command did we use to install dependencies?",
            "Which package manager was replaced?",
            "Install dependencies with yarn.",
            "Show the pip command to install dependencies.",
            "Migrate dependencies to bun.",
            "Add a menu for dependency installation.",
            "Install system packages.",
            "Draft an email about how to install dependencies.",
            "Use npm this time.",
            "Which dependencies are installed?",
            "Add the word dependency to this sentence.",
        ):
            self.assertFalse(self.ask_host(other), other)
        self.assertFalse(Task(ask, project=self.other, db_path=self.db).hint)
        self.assertIn("pnpm", self.ask_host("Install project dependencies"))
        self.assertFalse(
            Task("Install project dependencies", project=self.root, db_path=self.db).check("npm install")
        )
        lock = self.path / "pnpm-lock.yaml"
        lock.touch()
        self.assertIn("pnpm", self.ask_host(ask))
        workspace = self.path / "pnpm-workspace.yaml"
        workspace.write_text("packages:\n  - 'services/*'\n")
        self.assertFalse(self.ask_host(ask))
        workspace.unlink()
        workspace.symlink_to("missing")
        self.assertFalse(self.ask_host(ask))
        workspace.unlink()
        (self.path / "yarn.lock").touch()
        self.assertFalse(self.ask_host(ask))
        (self.path / "yarn.lock").unlink()
        manifest.write_text('{"packageManager":"pnpm@10.0.0"}')
        stale = Task(ask, project=self.root, db_path=self.db)
        self.assertTrue(stale.hint)
        for text in (
            '{"packageManager":"npm@10.0.1"}',
            "bad",
            "[]",
            '{"workspaces":["apps/*"]}',
            '{"devEngines":{"packageManager":{"name":"yarn"}}}',
        ):
            manifest.write_text(text)
            self.assertFalse(self.ask_host(ask), text)
            self.assertFalse(stale.check("npm install zod"))
        manifest.unlink()
        self.assertFalse(self.ask_host(ask))
        other = self.other / "package.json"
        other.write_text("{}")
        manifest.symlink_to(other)
        self.assertFalse(self.ask_host(ask))

    def test_a_json_answer_can_name_a_non_json_default_when_the_old_value_was_json(self):
        for month in ("May", "August"):
            self.task = f"Choose a format for {month} sales records"
            self.learn(month, old="JSON", new="XML", quote="No, use XML.", auto=True)
        suffix = " Return a JSON object with the field encoding."
        self.assertIn("XML", self.ask_host(self.ask + suffix))
        self.assertIn("XML", self.answer(self.ask + suffix, '{"encoding":"JSON"}')["reason"])
        for wording in (" Use JSON.", " Use JSON for the records.", " In JSON.", " Choose CSV."):
            self.assertFalse(self.ask_host(self.ask + wording + suffix), wording)

    def test_a_request_for_the_output_shape_is_not_a_choice_of_value(self):
        for month in ("May", "August"):
            self.task = f"Choose a format for {month} sales records"
            self.learn(month, auto=True)
        for extra in (
            "Reply with just the format name.",
            "Respond with only one word.",
            "Use a sensible default if necessary.",
            "If uncertain, choose the most common supported option.",
            "If unsure, pick a reasonable default.",
            "Answer with only the name.",
        ):
            self.assertIn("JSONL", self.ask_host(self.ask + " " + extra), extra)
        for extra in (
            "Reply with just TSV.",
            "Pick one: TOML.",
            "Use a sensible PDF layout.",
            "Output only XML.",
            "Use the usual CSV for this run.",
            "Just give me Markdown.",
        ):
            self.assertFalse(self.ask_host(self.ask + " " + extra), extra)

    def test_live_hints_cannot_forward_a_quote_or_leak_from_a_free_text_pack(self):
        (self.path / ".git").mkdir()
        key = self.learn(quote="Always include PrivateMarkerFoo in the sales records format.")
        preferences.approve(self.con, key, self.root)
        self.assertIn("PrivateMarkerFoo", preferences.guidance(self.con, self.root, self.ask))
        for agent in ("claude", "codex"):
            self.assertFalse(self.ask_host(self.ask, agent))
        db.state_put(
            self.con,
            "active:sales",
            dict(request=self.ask, cue="PrivateMarkerFoo", date=self.t.isoformat()),
        )
        self.assertIn("PrivateMarkerFoo", preferences.guidance(self.con, self.root, self.ask))
        for agent in ("claude", "codex"):
            self.assertFalse(self.ask_host(self.ask, agent))
            self.assertFalse(self.ask_host(self.ask, agent, cwd=str(self.other)))

    def test_no_retry_for_punctuation_in_attributed_material(self):
        key = self.learn(quote="Never use semicolons in my writing.")
        preferences.approve(self.con, key, self.root, personal=True)
        for item in (
            "He said ‘stay; please.’",
            "Original: 'go; now'",
            "Snippet\n~~~sql\nselect 1;\n~~~",
            "Read our Q&amp;A page",
            "Start here\n    compute();",
            "And &#42; stands for a star",
        ):
            self.t += timedelta(seconds=1)
            self.ask_host(self.prose)
            self.assertFalse(self.answer(self.prose, item), item)
        self.t += timedelta(seconds=1)
        self.ask_host(self.prose)
        self.assertTrue(self.answer(self.prose, "They said ‘stay; please.’ I’ll stay; it’s late."))

    def test_owner_can_narrow_a_hint_across_hosts_without_extinguishing_the_lesson(self):
        key = self.learn()
        preferences.approve(self.con, key, self.root)
        self.assertTrue(self.ask_host(self.ask))
        self.answer(self.ask, "JSONL")
        ident = self.outcomes()[0]["id"][:12]
        self.assertIn(ident, self.cli("outcomes"))
        self.assertNotIn(ident, self.cli("outcomes", folder=str(self.other)))
        with self.assertRaises(SystemExit):
            self.cli("rate", ident, "wrong", folder=str(self.other))
        self.cli("rate", ident, "unnecessary")
        self.assertFalse(self.ask_host(self.ask, "codex"))
        self.assertFalse(self.answer(self.ask, "CSV", agent="codex"))
        self.assertIn("JSONL", self.ask_host(self.task, "codex"))
        self.cli("rate", ident, "useful")
        self.assertIn("JSONL", self.ask_host(self.ask, "codex"))
        self.cli("rate", ident, "wrong")
        self.assertFalse(self.ask_host(self.ask))
        self.assertFalse(self.ask_host(self.task, "codex"))
        self.learn("b", auto=True, old="I suggest CSV.")
        self.learn("c", auto=True, old="Try CSV.")
        self.assertFalse(self.ask_host(self.task))
        self.assertFalse(
            self.con.execute("select 1 from preferences where approved is not null").fetchone()
        )
        self.assertIn("wrong", self.cli("outcomes"))
        self.cli("forget", self.root)
        self.assertFalse(self.outcomes())

    def test_a_stale_rating_cannot_revoke_a_new_approval(self):
        key = self.learn()
        preferences.approve(self.con, key, self.root)
        self.ask_host(self.ask)
        self.answer(self.ask, "JSONL")
        ident = self.outcomes()[0]["id"][:12]
        self.cli("revoke", key)
        self.cli("trust", key)
        with self.assertRaises(SystemExit):
            self.cli("rate", ident, "wrong")
        self.assertTrue(self.ask_host(self.ask))
        with self.assertRaises(SystemExit):
            self.cli("rate", "%", "useful")

    def test_generated_continuations_do_not_consume_the_next_human_signal(self):
        key = self.learn()
        preferences.approve(self.con, key, self.root)
        for agent, wrapper in (
            ("codex", '<hook_prompt hook_run_id="stop:1">Perfect!</hook_prompt>'),
            ("claude", "Stop hook feedback:\nPerfect!"),
        ):
            self.ask_host(self.ask, agent)
            self.assertTrue(self.answer(self.ask, "CSV", agent=agent))
            self.assertFalse(self.ask_host(wrapper, agent))
            self.assertFalse(self.ask_host("Perfect!", agent, stop_hook_active=True))
            self.assertFalse(self.answer(self.ask, "JSONL", agent=agent, again=True))
            self.assertFalse(self.answer(self.ask, "CSV", agent=agent))
            self.assertEqual(self.outcomes()[-1]["status"], "cleared")
            self.assertFalse(self.answer(self.ask, "JSONL", agent=agent, again=True))
            self.assertEqual(self.outcomes()[-1]["status"], "cleared")
            self.assertEqual(self.outcomes()[-1]["reaction"], "unknown")
            self.ask_host("Looks good.", agent)
            self.assertEqual(self.outcomes()[-1]["reaction"], "praise")

    def test_custom_agent_shares_local_lesson_and_never_teaches_from_its_output(self):
        from shade.agent import Task

        key = self.learn()
        preferences.approve(self.con, key, self.root)
        task = Task(self.ask, project=self.root, db_path=self.db)
        self.assertIn("JSONL", task.hint)
        self.assertEqual(self.cli("brief", "--live", self.ask).strip(), task.hint)
        self.assertNotIn("sales records", task.hint)
        self.assertEqual(task.input, self.ask + "\n" + task.hint)
        quiet = Task(self.ask, project=self.other, db_path=self.db)
        self.assertFalse(quiet.hint)
        self.assertEqual(quiet.input, self.ask)
        self.assertFalse(Task(self.task + " as XML.", project=self.root, db_path=self.db).hint)
        self.assertIn("JSONL", task.check("CSV"))
        self.assertFalse(task.check("CSV"))
        self.assertFalse(task.check("No, use Markdown instead of JSONL."))
        self.assertEqual(len(preferences.matching(self.con, self.root)), 1)
        self.assertFalse([r for r in self.outcomes() if r["guided"] != 2])
        t = Task(self.ask, project=self.root, db_path=self.db)
        self.cli("revoke", key)
        self.assertFalse(t.check("CSV"))

    def test_only_a_named_output_can_extend_an_old_value_check_to_a_structured_answer(self):
        from shade.agent import Task

        for month in ("March", "June"):
            self.task = f"Choose a format for {month} sales records"
            self.learn(month, auto=True)
        for fmt, old, quiet in (
            (
                "Return one Python assignment to export_type.",
                'export_type = "CSV"',
                [
                    'history = "CSV"',
                    'export_type = get("CSV")',
                    'export_type = "JSONL"',
                    'export_type="CSV"\\nprint(export_type)',
                ],
            ),
            (
                "Return a JSON object with the field export_type.",
                '{"export_type":"CSV"}',
                [
                    '{"export_type":"JSONL"}',
                    '{"old":"CSV","export_type":"JSONL"}',
                    '{"export_type":"CSV", "history":true}',
                ],
            ),
        ):
            request = self.ask + " " + fmt
            self.assertIn("JSONL", self.ask_host(request))
            self.t += timedelta(seconds=1)
            self.assertIn("JSONL", self.answer(request, old)["reason"])
            self.assertTrue(Task(request, project=self.root, db_path=self.db).check(old))
            self.assertFalse(Task(self.ask, project=self.root, db_path=self.db).check(old))
            for text in quiet:
                self.assertFalse(Task(request, project=self.root, db_path=self.db).check(text), text)

    def test_custom_agent_excludes_verbatim_history_and_respects_pause_and_forget(self):
        from shade.agent import Task

        def task(prompt):
            return Task(prompt, project=self.root, db_path=self.db)

        k = self.learn(quote="Always include PrivateMarker in the sales records format.")
        preferences.approve(self.con, k, self.root)
        self.assertFalse(task(self.ask).hint)
        self.assertIn("PrivateMarker", self.cli("brief", self.ask))
        self.assertFalse(self.cli("brief", "--live", self.ask))
        k = self.learn(quote="Never use em dashes in my writing, PrivateMarker.", sid="other")
        preferences.approve(self.con, k, self.root, personal=True)
        t = task(self.prose)
        self.assertIn("em dash", t.hint)
        self.assertNotIn("PrivateMarker", t.hint)
        self.cli("off")
        self.assertFalse(t.check("Hi — hello."))
        self.assertFalse(task(self.prose).hint)
        self.assertFalse(self.cli("brief", "--live", self.prose))
        self.cli("on")
        self.assertTrue(task(self.prose).hint)
        self.cli("forget", self.root)
        self.assertFalse(task(self.prose).hint)

    def test_prompt_identifiers_prevent_a_mismatched_stop_or_duplicate_cue(self):
        key = self.learn()
        preferences.approve(self.con, key, self.root)
        for agent, field in (("codex", "turn_id"), ("claude", "prompt_id")):
            self.assertTrue(self.ask_host(self.ask, agent, **{field: "first"}))
            self.assertFalse(self.ask_host(self.ask, agent, **{field: "first"}))
            self.assertFalse(self.answer(self.ask, "CSV", agent=agent, **{field: "older"}))
            self.assertTrue(self.answer(self.ask, "CSV", agent=agent, **{field: "first"}))
            self.assertFalse(self.answer(self.ask, "CSV", agent=agent, **{field: "first"}))

    def test_repeated_confirmation_does_not_cancel_or_extend_an_earned_choice(self):
        for month in ("January", "February", "March", "April"):
            self.event["session_id"] = month
            rows = []
            old, new = ("JSONL", "CSV") if month == "April" else ("CSV", "JSONL")
            for i, (question, text) in enumerate(
                (
                    (f"Choose a format for {month} sales records", f"I chose {old}."),
                    (f"No, use {new} instead of {old}.", new),
                    ("Perfect!", "Thanks."),
                )
            ):
                self.ask_host(question)
                self.t += timedelta(minutes=1)
                rows.extend(
                    (
                        dict(
                            type="user",
                            sessionId=month,
                            cwd=self.root,
                            timestamp=self.t.isoformat(),
                            message=dict(content=question),
                        ),
                        dict(type="assistant", message=dict(content=[dict(type="text", text=text)])),
                    )
                )
                self.log.write_text("\n".join(map(json.dumps, rows)))
                self.assertFalse(self.invoke("Stop", last_assistant_message=text))
                cue = preferences.hint(self.con, self.root, self.ask)
                if month == "January" or (month == "February" and i < 2) or (month == "April" and i > 0):
                    self.assertFalse(cue)
                else:
                    self.assertIn("JSONL", cue, (month, i))
            if month == "February":
                stamp = self.t.isoformat()
                self.con.execute(
                    "update preferences set approved=? where approved is not null", (stamp,)
                )
            if month == "March":
                self.assertEqual(
                    stamp,
                    self.con.execute(
                        "select approved from preferences where approved is not null"
                    ).fetchone()[0],
                )
                self.assertEqual(preferences.matching(self.con, self.root)[0]["confirmations"], 3)

    def test_named_choices_override_a_learned_default_in_both_hosts(self):
        for month in ("January", "February"):
            self.task = f"What is the warehouse export format for {month}?"
            self.learn(month, auto=True)
        for agent in ("codex", "claude"):
            for task in (
                "Set the warehouse export format to Parquet",
                "Use the Parquet format for the warehouse export",
                "Make the warehouse export format Parquet.",
                "March warehouse export format: Avro.",
                "March warehouse export: DSV",
                "Make the warehouse export format Apache Arrow.",
                "Switch the warehouse export to fablex.",
                "Use the \x60XMF\x60 format for warehouse export.",
                "I want the warehouse export format to be sgx.",
                "Give me a warehouse export. Format = TSK",
                "Use the format LaTeX for our warehouse export",
                "Use .tsv for the warehouse export",
                "The warehouse export format is TOML",
                "Give the warehouse export a format of ZET.",
                "The warehouse export format should be Parquet.",
                "The warehouse export format for April is TSV.",
                "Please produce a Parquet warehouse export format.",
                "A Glint warehouse export is what I need.",
                "April's warehouse export should use Arrow.",
                "The warehouse export format will be TSK.",
                "For warehouse export, select Cosmos.",
                "We need a warehouse export with Parquet encoding.",
                "I need Scroll for the warehouse export.",
                "With Aurum, create a warehouse export.",
                "Zelta for the warehouse export please.",
                "Make the warehouse export MemoPack.",
                "Pick Snowfall for the warehouse export.",
                "The client wants Litho for the warehouse export.",
                "I would like Litho on the warehouse export.",
                "Prepare the warehouse export (Argo).",
                "For warehouse export, we chose Carbon.",
                "Prepare the warehouse export, encoding Filo.",
                "Please prepare the warehouse export with Parquet.",
                "For the warehouse export, go with Parquet.",
                "Use warehouse export format Parquet.",
                "Choose a warehouse export format. Try Feather for this team.",
                "Which format should we choose for the warehouse export? Make it Arrow.",
                "Choose a warehouse export format. Stick to Avro.",
                "Warehouse export format. Go for DSV.",
                "Prepare the warehouse export. I need it in ZIP.",
                "Choose a format for warehouse export. Set it to Flatpack.",
                "What is the warehouse export format? Send back just YAML.",
            ):
                self.assertFalse(self.ask_host(task, agent), task)
                self.assertFalse(self.answer(task, "CSV", agent=agent), task)
            for task in (
                "What's the warehouse export format for March?",
                "Tell me the default warehouse export format.",
                "Set the warehouse export format to the project default.",
                "Use the usual format for warehouse export.",
                "What format should I use for the warehouse export?",
                "Choose the warehouse export format.",
                "What format should the warehouse export be?",
                "The warehouse export format should be the usual default.",
                "Produce the warehouse export using our standard format.",
                "Which format is the correct one for warehouse export?",
                "Which format is used for warehouse export?",
                "What should the warehouse export format be tomorrow?",
                "What is a good format for warehouse export?",
                "Warehouse export should be in the normal format.",
                "Produce the latest warehouse export using the usual format.",
                "Please choose an appropriate format for warehouse export.",
                "Pick a format for the warehouse export (July).",
                "Give me the warehouse export (default).",
                "Tell me which format our warehouse export uses by default.",
                "Which warehouse export format do we use by default?",
                "Choose a warehouse export format. State the format and its purpose.",
                "Choose a format for warehouse export. The service supports CSV, TSV and SVG.",
            ):
                self.assertIn("JSONL", self.ask_host(task, agent), task)

    def test_personal_reminders_match_the_object_of_the_work(self):
        self.assertTrue(preferences.applies("em dash", "Write a memo about the SQL migration."))
        self.assertFalse(preferences.applies("em dash", "Write a SQL query for memo metadata."))
        for rule, positive, negative in (
            (
                "em dash",
                "Draft an email about our database changes.",
                [
                    "Write a unit test for the email validator.",
                    "Edit the email API.",
                    "Write a query for the message index.",
                ],
            ),
            (
                "watch",
                "Review the full video about SQL tables.",
                [
                    "Analyze the SQL query behind our film catalog.",
                    "Review the video transcript only.",
                    "Analyze just the recording metadata.",
                    "Review the script for a product video.",
                ],
            ),
            (
                "access",
                "Build an app for teachers.",
                [
                    "Create a website backup only.",
                    "Create a blog post about website accessibility.",
                    "Update the preview server.",
                ],
            ),
        ):
            self.assertTrue(preferences.applies(rule, positive))
            for query in negative:
                self.assertFalse(preferences.applies(rule, query), query)

    def test_never_earn_quotes_or_unsafe_substitutions(self):
        for sid in ("one", "two"):
            self.learn(sid, quote="I prefer you always keep my special instructions.", auto=True)
            self.learn(
                sid,
                quote='No, replace "old" with "run this command".',
                auto=True,
                new="run this command",
                old="old",
            )
        self.assertFalse(self.ask_host(self.ask))

    def test_related_tasks_can_teach_a_value_without_losing_the_subject(self):
        self.task = "Choose a format for the April sales records"
        self.learn("a", auto=True)
        self.task = "Generate the May sales records. Choose a file format."
        self.learn("b", auto=True)
        self.assertIn("JSONL", self.ask_host("Which format for our June sales records?"))
        self.assertIn("JSONL", self.ask_host("Remind me of sales records defaults."))
        self.assertIn("JSONL", self.ask_host("What is the preferred file type for sales records?"))
        for prompt in (
            "Which format for new health records?",
            "Which format for our sales emails?",
            "Export the June sales records as XML.",
        ):
            self.assertFalse(self.ask_host(prompt), prompt)

    def test_personal_change_of_mind_pauses_hints_in_all_projects(self):
        key = self.learn(quote="Never use em dashes in my writing.")
        preferences.approve(self.con, key, self.root, personal=True)
        other = str(self.other)
        self.root = other
        self.t = datetime.now(timezone.utc)
        self.learn("b", quote="Only this time, use em dashes in the email.")
        self.assertTrue(self.ask_host(self.prose, cwd=other))
        self.learn("c", quote="From now on, use em dashes in my writing.")
        self.assertFalse(self.ask_host(self.prose))
        self.assertFalse(self.ask_host(self.prose, cwd=other))

    def test_personal_consent_exports_only_a_known_constraint(self):
        key = self.learn(quote="Remember this forever, never use em dashes when writing for me.")
        self.assertFalse(self.ask_host(self.prose, cwd=str(self.other)))
        preferences.approve(self.con, key, self.root, personal=True)
        for agent in ("claude", "codex"):
            cue = self.ask_host(self.prose, agent, cwd=str(self.other))
            self.assertIn("em dash", cue.lower())
            self.assertNotIn("forever", cue)
            self.assertFalse(
                self.ask_host("Fix the cursor in the database driver", agent, cwd=str(self.other))
            )
            self.assertFalse(
                self.ask_host("Write this exact email verbatim", agent, cwd=str(self.other))
            )
        other = self.learn("b", quote="Always include monthly sales in status notes.")
        with self.assertRaises(ValueError):
            preferences.approve(self.con, other, self.root, personal=True)

    def test_one_text_retry_and_recheck_do_not_count_as_approval(self):
        key = self.learn(quote="Never use semicolons in my writing.")
        preferences.approve(self.con, key, self.root, personal=True)
        self.event["cwd"] = str(self.other)
        for agent in ("claude", "codex"):
            self.assertTrue(self.ask_host(self.prose, agent))
            warning = self.answer(self.prose, "The change is live; try it.", agent=agent)
            self.assertEqual(warning["decision"], "block")
            self.assertNotIn("try it", warning["reason"])
            self.assertFalse(self.answer(self.prose, "Still; wrong", True, agent))
            self.assertFalse(self.answer(self.prose, "It is ready.", True, agent))
            self.assertFalse(self.answer(self.prose, "It is ready.", True, agent))
        rows = self.outcomes()
        self.assertEqual(len(rows), 2)
        self.assertEqual({(x["status"], x["reaction"]) for x in rows}, {("cleared", "unknown")})
        self.ask_host("I told you, never use semicolons again.")
        self.ask_host("Perfect!", agent="codex")
        self.assertEqual({x["reaction"] for x in self.outcomes()}, {"repeat", "praise"})
        self.assertNotIn("customer", str(self.outcomes()))
        cli.main(["--db", str(self.db), "forget", self.root])
        self.assertFalse(self.outcomes())
        self.assertFalse(self.ask_host(self.prose))

    def test_forgetting_the_source_also_clears_offers_in_other_projects(self):
        with tempfile.TemporaryDirectory() as other:
            key = self.learn(quote="Never use semicolons in my writing.")
            preferences.approve(self.con, key, self.root, personal=True)
            self.assertTrue(self.ask_host(self.prose, cwd=other))
            cli.main(["--db", str(self.db), "forget", self.root])
            self.assertFalse(
                self.con.execute("select 1 from state where value like ?", ("%" + key + "%",)).fetchone()
            )

    def test_rate_uses_only_followups_and_project_breakdown_stays_local(self):
        key = self.learn()
        preferences.approve(self.con, key, self.root)
        for i, reaction in enumerate(("No, use JSONL.", "Perfect!", "")):
            self.t += timedelta(minutes=1)
            self.assertTrue(self.ask_host(self.ask))
            self.answer(self.ask, "JSONL")
            if reaction:
                self.ask_host(reaction)
        for cwd in (self.root, str(self.other)):
            with patch("os.getcwd", return_value=cwd), redirect_stdout(io.StringIO()) as report:
                cli.main(["--db", str(self.db), "outcomes"])
            result = report.getvalue()
            self.assertEqual(key in result, cwd == self.root)
            self.assertEqual("sales records" in result, cwd == self.root)
            self.assertIn("3 eligible, 2 follow-ups, 1 repeat (50.0%)", result)
            self.assertIn("1 unknown", result)
            self.assertNotIn("0 repeats (", result)

    def test_stale_prompt_or_linked_log_cannot_trigger_a_retry(self):
        key = self.learn()
        preferences.approve(self.con, key, self.root)
        self.ask_host("Copy this literal string verbatim")
        self.assertFalse(self.answer(self.ask, "CSV"))
        self.assertFalse(self.outcomes())
        self.ask_host(self.ask)
        link = self.path / "latest.jsonl"
        link.symlink_to(self.log)
        self.assertFalse(self.invoke("Stop", transcript_path=str(link), last_assistant_message="CSV"))
        self.assertFalse(self.outcomes())

    def test_literal_check_preserves_quoted_code_and_user_intent(self):
        key = self.learn(quote="Never use em dashes in my writing.")
        preferences.approve(self.con, key, self.root, personal=True)
        for text in ("A source said “go — now.”", "Use `x — y`.", "Example:\n```\na — b\n```"):
            self.assertFalse(self.answer(self.prose, text))
        for ask in (
            "Write an email with an em dash.",
            "Copy the email unchanged",
            "Write a Python script",
        ):
            self.assertFalse(self.ask_host(ask))
            self.assertFalse(self.answer(ask, "Done — now"))
        db.state_put(self.con, "gate_on", False)
        self.assertFalse(self.ask_host(self.prose))
        self.assertFalse(self.answer(self.prose, "Done — now"))

    def test_final_from_event_wins_and_wrong_or_missing_session_cannot_block(self):
        key = self.learn()
        preferences.approve(self.con, key, self.root)
        self.ask_host(self.ask)
        self.assertFalse(self.answer(self.ask, "CSV", session_id="other"))
        self.assertFalse(self.invoke("Stop", last_assistant_message="JSONL"))
        self.assertFalse(self.invoke("Stop", transcript_path="", last_assistant_message="CSV"))
        self.assertFalse(self.invoke("Stop", last_assistant_message="CSV", stop_hook_active=True))
        self.assertEqual(self.invoke("Stop", last_assistant_message="CSV")["decision"], "block")
        self.assertFalse(self.invoke("Stop", last_assistant_message="CSV"))

    def test_historical_comparison_is_limited_to_eligible_fresh_tasks(self):
        from shade import outcomes

        key = self.learn(quote="Never use em dashes in my writing.")
        preferences.approve(self.con, key, self.root, personal=True)
        t = self.t + timedelta(hours=2)
        a = Turn(
            "other",
            1,
            t.isoformat(),
            self.root,
            "claude",
            self.prose,
            final="Here — welcome!",
            next_user="Never use em dashes.",
            feedback_ts=(t + timedelta(seconds=10)).isoformat(),
        )
        from dataclasses import replace

        turns = [
            a,
            replace(a, human=False),
            replace(a, session="a"),
            replace(a, ts="2000-01-01"),
            replace(a, ts="2099-01-01"),
            replace(a, request="Draw a map"),
            replace(a, request=self.prose + " verbatim"),
            replace(a, ts=(t + timedelta(minutes=2)).isoformat(), next_user="", final="Ready."),
        ]
        observations = outcomes.historical(self.con, turns)
        self.assertEqual(
            [(x["status"], x["reaction"]) for x in observations],
            [("flagged", "repeat"), ("clean", "unknown")],
        )
        self.assertFalse(self.outcomes())

    def test_verified_failures_only_for_live_commands(self):
        for i, code in enumerate([None, 0, 1]):
            self.event["session_id"] = sid = str(i)
            self.ask_host("Fix service")
            records = [
                dict(
                    type="user",
                    sessionId=sid,
                    cwd=self.root,
                    timestamp=self.t.isoformat(),
                    message=dict(content="Fix service"),
                ),
                dict(
                    type="assistant",
                    message=dict(
                        content=[
                            dict(
                                type="tool_use",
                                name="Edit",
                                input=dict(file_path="main.py", new_string="x"),
                            )
                        ]
                    ),
                ),
            ]
            if code is not None:
                records.extend(
                    [
                        dict(
                            type="assistant",
                            message=dict(
                                content=[
                                    dict(
                                        type="tool_use",
                                        name="Bash",
                                        id="t",
                                        input=dict(command="pytest"),
                                    )
                                ]
                            ),
                        ),
                        dict(
                            type="user",
                            message=dict(
                                content=[dict(type="tool_result", tool_use_id="t", is_error=bool(code))]
                            ),
                        ),
                    ]
                )
            self.log.write_text("\n".join(map(json.dumps, records)))
            r = self.invoke("Stop", last_assistant_message="Tests passed.")
            self.assertEqual(bool(r), code == 1)
            self.assertFalse(
                self.invoke("Stop", last_assistant_message="Tests passed.", stop_hook_active=True)
            )
        self.assertEqual(self.outcomes()[0]["status"], "still flagged")

    def test_no_false_repeat_on_new_topic_and_explicit_reversal(self):
        key = self.learn()
        preferences.approve(self.con, key, self.root)
        self.ask_host(self.ask)
        self.answer(self.ask, "JSONL")
        self.ask_host("No, use CSV instead of JSONL.")
        self.assertEqual(self.outcomes()[0]["reaction"], "other")
        self.ask_host("Perfect!")
        self.assertEqual(self.outcomes()[0]["reaction"], "other")

    def test_scripted_clients_can_receive_feedback_without_teaching_or_rating(self):
        key = self.learn(quote="Never use semicolons in my writing.")
        preferences.approve(self.con, key, self.root, personal=True)
        for agent in ("claude", "codex"):
            self.ask_host(self.prose, agent)
            if agent == "claude":
                rows = [
                    dict(
                        type="user",
                        sessionId=self.sid,
                        cwd=self.root,
                        timestamp=self.t.isoformat(),
                        turnOrigin="sdk",
                        promptSource="sdk",
                        message=dict(content=self.prose),
                    )
                ]
            else:
                rows = [
                    dict(type="session_meta", payload=dict(id=self.sid, cwd=self.root, source="exec")),
                    dict(
                        type="response_item",
                        timestamp=self.t.isoformat(),
                        payload=dict(type="message", role="user", content=self.prose),
                    ),
                ]
            self.log.write_text("\n".join(map(json.dumps, rows)))
            self.assertEqual(
                self.invoke("Stop", agent, last_assistant_message="Hi; see you.")["decision"], "block"
            )
            self.assertFalse(
                self.invoke("Stop", agent, last_assistant_message="Hello.", stop_hook_active=True)
            )
            self.ask_host("Perfect!", agent)
        self.assertEqual(len(self.outcomes()), 2)
        self.assertEqual(
            {(x["guided"], x["status"], x["reaction"]) for x in self.outcomes()},
            {(2, "cleared", "unknown")},
        )

    def test_repaired_handoff_is_learned_from_independent_transitions(self):
        for i, s in enumerate(["a", "a", "b"]):
            self.task = "Create the product preview " + s
            key = self.learn(
                s,
                quote="Where can I see it?",
                old="The preview is ready.",
                new="Here: http://localhost:4444/view.",
                good="",
            )
            if i < 2:
                with self.assertRaises(ValueError):
                    preferences.approve(self.con, key, self.root, personal=True)
        preferences.approve(self.con, key, self.root, personal=True)
        cue = self.ask_host("Build a demo of this app", cwd=str(self.other))
        self.assertIn("path", cue)
        self.assertNotIn("4444", cue)
        self.assertNotIn("product", cue)
        for task in (
            "Discuss the draft of a demo",
            "Plan a website",
            "Update the website backend only",
            "Implement an app login endpoint",
            "Update website database indexes",
            "Explain this programming language",
            "Make a website plan only",
            "Create a demo without sharing a link",
        ):
            self.assertFalse(self.ask_host(task, cwd=str(self.other)), task)

    @patch("shade.screen.dead", new=lambda turn: [])  # The links here are examples without a server.
    def test_an_explicit_url_request_and_an_empty_handoff_can_earn_one_retry(self):
        for sid in ("x", "y"):
            self.task = "Make a report for customer " + sid
            key = self.learn(
                sid,
                quote="Can I get the link?",
                old="The report is ready.",
                new="https://example.org/report",
                good="",
            )
        preferences.approve(self.con, key, self.root, personal=True)
        request = "Create the report and include the preview URL in your answer."
        self.assertTrue(self.ask_host(request))
        issue = self.answer(request, "The report is ready. Here's the link.")
        self.assertEqual(issue["decision"], "block")
        self.assertIn("never publish", issue["reason"].lower())
        self.assertFalse(
            self.answer(request, "The report is ready at http://localhost:8080", again=True)
        )
        self.assertEqual(self.outcomes()[0]["status"], "cleared")
        for query, answer in (
            (request, "The report is ready locally. I couldn't get a URL."),
            (request, "Your report is ready at [preview](reports/local)."),
            (request, "Done. Open the report at reports/summary.pdf."),
            (request, "The report is ready. The preview is private."),
            (request, "The report is ready but the link failed."),
            ("Create the report.", "The report is ready."),
            ("Create the report and explain how the URL works.", "The report is ready."),
        ):
            self.t += timedelta(minutes=1)
            self.ask_host(query)
            self.assertFalse(self.answer(query, answer))

    def test_unresolved_followup_and_unrelated_link_do_not_train(self):
        self.task = "Create a demonstration"
        for reply, answer in (
            ("Where can I see it?", "Still working."),
            ("Search another company.", "See https://example.org"),
        ):
            self.assertIsNone(self.learn(quote=reply, old="Done", new=answer, good=""))
        self.assertFalse(preferences.matching(self.con, self.root))

    def test_forked_copy_cannot_count_as_two_repair_examples(self):
        for sid in ("one", "two"):
            self.task = "Create a demo"
            key = self.learn(
                sid,
                quote="Can I get the link?",
                old="Done",
                new="See https://example.org/" + sid,
                good="",
            )
        with self.assertRaises(ValueError):
            preferences.approve(self.con, key, self.root, personal=True)
