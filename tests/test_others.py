"""Agents besides Claude Code and Codex: found, connected with one yes, kept up to date, and left clean."""

import contextlib
import io
import json
from unittest.mock import patch

from shade import app, cli, others, playbooks
from tests import test_desk

HERE = ("gemini", "opencode", "cursor", "claude", "codex")
CURSOR = json.dumps({"version": 1, "hooks": {"stop": [{"command": "mine"}]}}, indent=2) + "\n"


class Others(test_desk.Desk):
    def setUp(self):
        super().setUp()
        own = self.home / "codex-own"  # So that ~/.agents/skills is not the folder of Codex.
        own.mkdir()
        env = patch.dict("os.environ", CODEX_HOME=str(own))
        found = patch.object(others.shutil, "which", lambda name: "/bin/" + name if name in HERE else None)
        apps = patch.dict(others.AGENTS, {a: (n, c, (), f, o) for a, (n, c, _, f, o) in others.AGENTS.items()})
        for change in (env, found, apps):
            change.start()
            self.addCleanup(change.stop)

    def host(self, name):
        return next(h for h in self.see()["hosts"] if h["id"] == name)

    def book(self):
        point = dict(do="Keep it under 90 words.", seen=[dict(ts="2026-12-01", cwd="/w", chat="c", said="too long")])
        playbooks.save(self.con, [dict(id="cold-emails", kind="Cold emails", when="Emails.", words=["email"], points=[point], on=True)])
        playbooks.install(self.con)

    def test_only_the_agents_on_this_computer_are_found(self):
        self.assertEqual([h["id"] for h in self.see()["hosts"] if h["here"]], ["claude", "codex", "cursor", "gemini", "opencode"])

    def test_an_icon_with_a_short_path_still_finds_an_agent(self):
        tool = self.home / ".opencode" / "bin"
        tool.mkdir(parents=True)
        with patch.dict("os.environ", PATH="/usr/bin:/bin"):
            self.assertIn(str(tool), app.places().split(":"))

    def test_one_yes_connects_all_and_a_broken_file_does_not_stop_the_rest(self):
        bad = self.home / ".cursor" / "hooks.json"
        bad.parent.mkdir()
        bad.write_text("{ broken")
        out = self.do("link-all")
        self.assertEqual(len(out["failed"]), 1)
        self.assertIn("Cursor", out["failed"][0])
        self.assertEqual(bad.read_text(), "{ broken")
        self.assertEqual([h["id"] for h in self.see()["hosts"] if h["on"]], ["claude", "codex", "gemini", "opencode"])

    def test_allow_does_only_the_parts_that_are_on(self):
        with patch.object(playbooks, "start") as study:
            self.assertEqual(self.do("allow", read=False, link=False, hear=False), dict(failed=[]))
            self.assertFalse(study.called or self.see()["settings"]["hear"] or any(h["on"] for h in self.see()["hosts"]))
            self.do("allow", read=True, link=True, hear=False, agent="claude")
            self.assertTrue(study.called)
        self.assertFalse(self.see()["settings"]["hear"])
        self.assertEqual(sum(h["on"] for h in self.see()["hosts"]), 5)

    def test_the_shown_quote_is_the_sentence_that_proves_the_rule(self):
        said = [dict(said="no do not build it again. Please wait."), dict(said="Hi. the button text is too small on phones, fix it")]
        self.assertEqual(playbooks.quote(dict(do="Make button text large on phones", seen=said)), "the button text is too small on phones, fix it")
        self.assertEqual(playbooks.quote(dict(do="Use blue icons", seen=said)), "")

    def test_yes_to_a_learned_rule_is_kept_and_can_be_taken_back(self):
        self.book()
        for on in (True, False):
            self.do("sure", id="cold-emails", was="Keep it under 90 words.", on=on)
            self.assertEqual(self.see()["books"][0]["points"][0]["sure"], on)
        self.refuse("changed somewhere else", "sure", id="cold-emails", was="Other", on=True)

    def test_every_agent_keeps_the_persons_own_text_and_leaves_clean(self):
        self.do("rule-add", text="Keep answers short")
        for name, (_, _, _, _, whole) in others.AGENTS.items():
            path = others.file(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            before = CURSOR if name == "cursor" else "# Mine\n\nUse tabs.\n"
            if not whole:
                path.write_text(before)
            with self.subTest(name):
                self.do("link", agent=name, on=True)
                self.do("link", agent=name, on=True)
                self.assertTrue(self.host(name)["on"])
                self.assertEqual(self.host(name)["problem"], "")
                seen = path.read_text()
                if name == "cursor":
                    self.assertEqual(json.loads(seen)["hooks"]["stop"], [{"command": "mine"}])
                    self.assertEqual(len(json.loads(seen)["hooks"]["sessionStart"]), 1)
                    seen = json.loads((others.folder(self.con) / "cursor.json").read_text())["additional_context"]
                self.assertEqual(seen.count("- Keep answers short"), 1)
                self.do("link", agent=name, on=False)
                self.assertEqual(path.read_text() if path.exists() else None, None if whole else before)

    def test_rules_playbooks_and_pause_reach_a_connected_agent_at_once(self):
        self.do("link", agent="gemini", on=True)
        path = others.file("gemini")
        self.assertFalse(path.exists())
        self.do("rule-add", text="Keep answers short")
        self.note(str(self.root), "only in one project", "on")
        self.book()
        self.assertIn("- Keep answers short", path.read_text())
        self.assertNotIn("only in one project", path.read_text())
        skill = self.home / ".agents" / "skills" / "shade-cold-emails" / "SKILL.md"
        self.assertIn(str(skill), path.read_text())
        self.assertTrue(skill.is_file())
        self.do("set", paused=True)
        self.assertFalse(path.exists())
        self.do("set", paused=False)
        rule = next(r for r in self.see()["rules"] if r["everywhere"])
        self.assertIn(rule["text"], path.read_text())
        self.do("rule", id=rule["id"], to="off")
        self.assertNotIn(rule["text"], path.read_text())
        self.do("link", agent="gemini", on=False)
        self.assertFalse(path.exists())
        self.assertFalse(skill.exists())

    def test_a_folder_that_shade_did_not_fill_is_left_alone(self):
        self.book()
        skill = self.home / ".agents" / "skills" / "shade-other" / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text(playbooks.MARK)
        playbooks.install(self.con)
        self.assertTrue(skill.exists())

    def test_one_command_connects_all_and_leaves_nothing_behind(self):
        self.do("rule-add", text="Keep answers short")
        db_file = str(self.root / "shade.db")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            cli.main(["--db", db_file, "connect", "all", "--install"])
            self.assertIn("- Keep answers short", others.file("gemini").read_text())
            with contextlib.suppress(SystemExit):  # The hooks of this pretend home cannot start.
                cli.main(["--db", db_file, "doctor"])
            self.assertIn("Gemini CLI: connected", out.getvalue())
            cli.main(["--db", db_file, "connect", "all", "--remove"])
        self.assertFalse(any(h["on"] for h in self.see()["hosts"]))
        left = [p for p in self.home.rglob("*") if p.is_file() and "Applications" not in p.parts and "shade" in p.read_text(errors="replace").lower()]
        self.assertEqual(left, [])

    def test_one_agent_can_be_connected_by_name(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            cli.main(["--db", str(self.root / "shade.db"), "connect", "gemini", "--install"])
        self.assertIn("Gemini CLI: connected", out.getvalue())
        self.assertTrue(self.host("gemini")["on"])

    def test_typing_a_name_connects_a_known_agent(self):
        for name, want in (("gemini", "gemini"), ("Claude", "claude"), ("open code", "opencode"), ("Factory", "droid"), ("roo", "roo")):
            with self.subTest(name):
                self.assertEqual(self.do("named", name=name), dict(id=want))
                self.assertTrue(self.host(want)["on"])

    def test_any_other_agent_gets_a_line_to_paste_and_a_file_that_stays_new(self):
        self.assertEqual(self.do("named", name="My  Bot"), dict(id="mine:My Bot"))
        self.do("named", name="my bot")
        self.assertEqual(others.mine(self.con), ["My Bot"])
        path = others.plain(self.con)
        self.assertIn(path.name, self.host("mine:My Bot")["paste"])
        self.do("rule-add", text="Keep answers short")
        self.assertIn("- Keep answers short", path.read_text())
        self.do("link", agent="mine:My Bot", on=False)
        self.assertFalse(path.exists())
        self.refuse("Write the name", "named", name=" ")
        self.refuse("Write the name", "named", name="<b>x</b>")

    def test_opencode_still_reads_the_claude_file_it_used_before(self):
        claude = self.home / ".claude" / "CLAUDE.md"
        claude.write_text("Mine")
        self.do("rule-add", text="Keep answers short")
        self.do("link", agent="opencode", on=True)
        self.assertIn(str(claude), others.file("opencode").read_text())
        self.do("rule-add", text="Never use em dashes")
        self.assertIn(str(claude), others.file("opencode").read_text())

    def test_a_removed_part_is_reported_and_a_linked_file_stays_linked(self):
        real = self.home / "dotfiles.md"
        real.write_text("Mine\n")
        path = others.file("gemini")
        path.parent.mkdir(parents=True)
        path.symlink_to(real)
        self.do("rule-add", text="Keep answers short")
        self.do("link", agent="gemini", on=True)
        self.assertTrue(path.is_symlink())
        self.assertIn("Keep answers short", real.read_text())
        real.write_text("Mine\n")
        self.assertIn("missing", self.host("gemini")["problem"])
