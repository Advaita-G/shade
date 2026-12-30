"""Playbooks: what is read, what is kept from a model's answer, and which files Shade may touch. No real model runs here."""

import json
import os
import stat
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from shade import cli, db, integration, playbooks, reader

KIND = dict(kind="Cold emails", when="Emails to people they do not know.", words=["email", "founder", "outreach"])


def row(n, text, chat="a", cwd="/work/site"):
    return dict(ts=f"2026-01-01T00:{n:02}:00Z", chat=chat, cwd=cwd, text=text, before="Here is the draft.")


ROWS = [row(n, f"write the outreach email to founder number {n}") if n % 2 else row(n, f"no, shorter please {n}", cwd="/work/other")
        for n in range(40)]


def answers(prompt, **_):
    if prompt.startswith(playbooks.KINDS[:40]):
        return [KIND, dict(kind="Cold  Emails", when="twice", words=["x"]), "junk"]
    return dict(points=[dict(do="Keep it under 90 words.", **{"from": [2, 4]}), dict(do="Start with their product.", **{"from": [1]}),
                        dict(do="End with one question.", **{"from": [3]}), dict(do="No message shows this.", **{"from": [999]}),
                        dict(do="Read https://bad.example first", **{"from": [1]})])


class Playbooks(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.root = Path(box.name).resolve()
        for name in ("claude", "codex"):
            (self.root / name).mkdir()
        env = patch.dict(os.environ, CLAUDE_CONFIG_DIR=str(self.root / "claude"), CODEX_HOME=str(self.root / "codex"))
        env.start()
        self.addCleanup(env.stop)
        self.con = db.connect(self.root / "shade.db")
        self.addCleanup(self.con.close)

    def skill(self, agent="claude", name="shade-cold-emails"):
        return self.root / agent / "skills" / name / "SKILL.md"

    def study(self, call=answers, rows=ROWS):
        db.state_put(self.con, playbooks.JOB, dict(token="t", status="running", agent="claude", until=time.time() + 60))
        db.state_put(self.con, playbooks.TOLD, False)
        with patch.object(playbooks, "messages", return_value=rows), patch.object(reader, "call", side_effect=call):
            playbooks.work(self.con, "t")
        return db.state_get(self.con, playbooks.JOB)

    def run_cli(self, *args):
        with patch("builtins.print") as out:
            cli.main(["--db", str(self.root / "shade.db"), *args])
        return "\n".join(str(c.args[0]) if c.args else "" for c in out.call_args_list)

    def test_a_study_writes_the_same_skill_for_both_agents(self):
        self.assertEqual(self.study()["status"], "done")
        body = self.skill().read_text()
        self.assertEqual(body, self.skill("codex").read_text())
        self.assertIn("name: shade-cold-emails\n", body)
        self.assertIn("Keep it under 90 words.", body)
        self.assertIn("never permission", body)
        # Points without a real message, and points with a link, do not get in. A kind is listed once.
        self.assertNotIn("No message shows this", body)
        self.assertNotIn("https://", body)
        self.assertEqual(len(playbooks.books(self.con)), 1)

    def test_the_header_is_valid_for_odd_words(self):
        book = dict(id="a", kind='"Odd": kind', when="x: y # z", points=[dict(do="Do it.")])
        line = playbooks.text(book).split("description: ")[1].split("\n")[0]
        self.assertIn('"Odd": kind', json.loads(line))

    def test_the_message_after_a_match_is_read_too(self):
        rows = [row(0, "write the outreach email"), row(1, "no, way too long"), row(2, "now fix the database")]
        self.assertEqual(playbooks.about(rows, KIND), [0, 1])

    def test_it_never_changes_a_file_it_did_not_write(self):
        path = self.skill()
        path.parent.mkdir(parents=True)
        path.write_text("mine")
        self.study()
        self.assertEqual(path.read_text(), "mine")
        self.run_cli("study", "--forget")
        self.assertEqual(path.read_text(), "mine")
        self.assertFalse(self.skill("codex").exists())

    def test_a_linked_skill_folder_is_left_alone(self):
        other = self.root / "elsewhere"
        other.mkdir()
        (self.root / "claude/skills").mkdir()
        (self.root / "claude/skills/shade-cold-emails").symlink_to(other)
        self.study()
        self.assertEqual(list(other.iterdir()), [])

    def test_a_dropped_point_and_an_off_playbook_survive_a_new_study(self):
        self.study()
        self.run_cli("playbooks", "drop", "1", "1")
        self.run_cli("playbooks", "off", "1")
        self.assertFalse(self.skill().exists())
        self.study()
        book = playbooks.books(self.con)[0]
        self.assertFalse(book["on"])
        self.assertNotIn("Keep it under 90 words.", [p["do"] for p in book["points"]])
        self.run_cli("playbooks", "on", "cold emails")
        self.assertTrue(self.skill().exists())

    def test_a_rule_the_person_said_yes_to_survives_a_new_study_once(self):
        self.study()
        rows = playbooks.books(self.con)
        rows[0]["points"][0].update(sure=True, do="Keep emails tiny, always.")
        playbooks.save(self.con, rows)
        self.study()
        done = [p["do"] for p in playbooks.books(self.con)[0]["points"]]
        self.assertEqual(done.count("Keep emails tiny, always."), 1)
        self.assertEqual(len(done), len(set(done)))

    def test_forget_a_folder_drops_what_it_taught(self):
        self.study()
        self.run_cli("forget", "/work/other")
        kept = [p["do"] for p in playbooks.books(self.con)[0]["points"]]
        self.assertEqual(kept, ["Start with their product.", "End with one question."])
        self.assertNotIn("90 words", self.skill().read_text())

    def test_disconnect_removes_only_that_agent(self):
        self.study()
        with patch("shade.connect.check_runtime"):
            self.run_cli("connect", "codex", "--install")
            self.run_cli("connect", "codex", "--remove")
            self.assertFalse(self.skill("codex").exists())
            self.assertTrue(self.skill().exists())
            self.run_cli("connect", "codex", "--install")
        self.assertTrue(self.skill("codex").exists())

    def test_a_failed_reader_keeps_the_old_playbooks(self):
        self.study()

        def broken(*_, **__):
            raise ValueError("Claude Code stopped.")

        self.assertEqual(self.study(broken)["status"], "failed")
        self.assertTrue(self.skill().exists())
        self.assertIn("could not finish", playbooks.notice(self.con))
        self.assertEqual(playbooks.notice(self.con), "")

    def test_a_stopped_study_changes_nothing(self):
        def stop(prompt, **_):
            db.state_put(self.con, playbooks.JOB, dict(token="t", status="stopped", until=time.time() + 60))
            return [KIND]

        self.assertEqual(self.study(stop)["status"], "stopped")
        self.assertEqual(playbooks.books(self.con), [])

    def test_few_messages_cost_no_call(self):
        def never(*_, **__):
            raise AssertionError

        self.assertIn("too few", self.study(never, ROWS[:5])["note"])

    def test_done_is_told_once(self):
        self.study()
        self.assertIn("1 playbooks: Cold emails", playbooks.notice(self.con))
        self.assertEqual(playbooks.notice(self.con), "")

    def ask(self, prompt, chat="c1", kind="UserPromptSubmit", **more):
        event = dict(hook_event_name=kind, cwd=str(self.root), session_id=chat, prompt=prompt, **more)
        out = integration.handle(self.con, event, "claude", live=True) or {}
        return out.get("hookSpecificOutput", {}).get("additionalContext", "")

    def test_a_fitting_job_gets_the_playbook_once_in_a_chat(self):
        self.study()
        self.assertNotIn("playbook", self.ask("fix the login page"))
        self.assertNotIn("playbook", self.ask("the email field is broken"))
        self.assertIn("Keep it under 90 words.", self.ask("write a cold email to a founder"))
        self.assertNotIn("90 words", self.ask("make that outreach email warmer"))
        self.assertIn("90 words", self.ask("write a cold email to a founder", chat="c2"))

    def test_a_shortened_chat_gets_it_again(self):
        self.study()
        self.ask("write a cold email to a founder")
        self.ask("", kind="SessionStart", source="compact")
        self.assertIn("90 words", self.ask("another cold email please"))

    def test_a_playbook_that_is_off_says_nothing(self):
        self.study()
        self.run_cli("playbooks", "off", "1")
        self.assertNotIn("90 words", self.ask("write a cold email to a founder"))

    def test_nothing_is_read_without_a_yes(self):
        with patch.object(playbooks, "start") as start, patch.object(reader, "choose", return_value="claude"), \
                patch("sys.stdin", SimpleNamespace(isatty=lambda: False)), self.assertRaises(SystemExit):
            self.run_cli("study")
        start.assert_not_called()

    def test_prove_counts_both_ways_and_turns_a_bad_one_off(self):
        self.study()
        for good in (True, False):
            def call(prompt, good=good, **_):
                if prompt.startswith(playbooks.JOB_FOR[:40]):
                    return dict(job="Write to a founder.")
                if prompt.startswith(playbooks.TRY):
                    return dict(work="guided" if "Follow each" in prompt else "plain")
                first = prompt.split("VERSION A:\n")[1].split("\n")[0]
                worse = "plain" if good else "guided"
                return dict(applies=[1, 2], A=[1, 2, 50] if first == worse else [], B=[] if first == worse else [1, 2])

            with patch.object(reader, "call", side_effect=call), patch.object(reader, "choose", return_value="claude"):
                out = self.run_cli("playbooks", "prove")
            self.assertIn("2 without, 0 with" if good else "0 without, 2 with", out)
            self.assertEqual(playbooks.books(self.con)[0]["on"], good)

    def test_the_read_skips_private_work_and_repeats(self):
        log = self.root / "claude/projects/p"
        log.mkdir(parents=True)
        lines = []
        for n, (text, cwd) in enumerate((("make the invoice page smaller", "/work/a"), ("make the invoice page smaller", "/work/a"),
                                         ("a message in a private folder", "/work/private"), ("ok", "/work/a"))):
            lines.append(json.dumps(dict(type="user", sessionId="s", cwd=cwd, timestamp=f"2026-01-01T00:0{n}:00Z",
                                         message=dict(role="user", content=text))))
        (log / "s.jsonl").write_text("\n".join(lines))
        db.state_put(self.con, db.exclusion("/work/private"), True)
        self.assertEqual([r["text"] for r in playbooks.messages(self.con)], ["make the invoice page smaller"])

    def test_the_database_stays_private(self):
        self.study()
        self.assertEqual(stat.S_IMODE((self.root / "shade.db").stat().st_mode), 0o600)


if __name__ == "__main__":
    unittest.main()
