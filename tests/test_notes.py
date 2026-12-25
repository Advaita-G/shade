"""Stop a mistake before it is saved, and keep the rules in a plain note that works both ways."""

import json
import os
import time
from datetime import timedelta
from pathlib import Path

from shade import notes, rules
from shade.model import Edit, Turn
from tests.test_live import LiveFixture

BAD = "export const a = () => console.log(job)\n"


class EnforceFixture(LiveFixture):
    def add(self, text, repo=None):
        self.cli("rules", "add", text, *(["--everywhere"] if repo == "*" else []))
        return next(r for r in rules.load(self.con, repo or self.root) if r["text"] == text)

    def tool(self, name="Write", agent="claude", **data):
        out = self.invoke("PreToolUse", agent, tool_name=name, tool_input=data)
        found = out.get("hookSpecificOutput", {})
        if found:
            self.assertEqual(found["permissionDecision"], "deny")
        return found.get("permissionDecisionReason", "")

    def write(self, text, path="mail.ts", **kw):
        return self.tool(file_path=str(self.path / path), content=text, **kw)


class StopFirstTest(EnforceFixture):
    def test_a_bad_edit_is_refused_and_a_good_one_is_not(self):
        self.add("use the logger, not console.log")
        self.ask_host("Add logging to the mailer")
        reason = self.write(BAD)
        self.assertIn("use the logger, not console.log", reason)
        self.assertIn("mail.ts", reason)
        self.assertEqual(self.write("logger.info(job)\n"), "")
        self.assertFalse((self.path / "mail.ts").exists())

    def test_the_same_edit_again_is_a_choice_and_the_person_hears_about_it(self):
        self.add("use the logger, not console.log")
        self.ask_host("Add a debug page")
        self.assertTrue(self.write(BAD))
        self.assertEqual(self.write(BAD), "")
        (self.path / "mail.ts").write_text(BAD)
        turn = Turn(self.sid, 0, self.t.isoformat(), self.root, "claude", "Add a debug page", [Edit(str(self.path / "mail.ts"), "", BAD)])
        from shade import outcomes

        issues, told = rules.review(self.con, self.root, turn, outcomes.session("claude", self.event))
        self.assertEqual(issues, [])
        self.assertIn("did not follow", told[0])

    def test_a_half_fixed_edit_is_refused_again(self):
        self.add("use the logger, not console.log")
        self.add("no emojis in the app")
        self.ask_host("Add a banner")
        self.assertTrue(self.write("console.log('\U0001f389')\nnext()"))
        self.assertIn("console.log", self.write("console.log('hi')\nnext()"))
        self.assertEqual(self.write("logger.info('hi')\nnext()"), "")

    def test_a_refused_edit_that_was_fixed_is_not_reported(self):
        self.add("use the logger, not console.log")
        self.ask_host("Add a debug page")
        self.assertTrue(self.write(BAD))
        (self.path / "mail.ts").write_text("logger.info(job)\n")
        edits = [Edit(str(self.path / "mail.ts"), "", BAD), Edit(str(self.path / "mail.ts"), "", "logger.info(job)\n")]
        turn = Turn(self.sid, 0, self.t.isoformat(), self.root, "claude", "Add a debug page", edits)
        from shade import outcomes

        self.assertEqual(rules.review(self.con, self.root, turn, outcomes.session("claude", self.event)), ([], []))

    def test_codex_patches_and_shell_writes_are_checked_too(self):
        self.add("use the logger, not console.log")
        self.ask_host("Add logging", "codex")
        patch = "*** Begin Patch\n*** Update File: mail.ts\n@@\n-old()\n+console.log(job)\n*** End Patch"
        self.assertTrue(self.tool("apply_patch", "codex", command=patch))
        self.ask_host("Add logging")
        self.assertTrue(self.tool("Bash", command="cat > a.ts <<'EOF'\nconsole.log(1)\nEOF"))
        self.assertTrue(self.tool("Bash", command="cat <<EOF > b.ts\nconsole.log(1)\nEOF"))
        self.assertEqual(self.tool("Bash", command="grep -rn console.log src"), "")

    def test_commands_are_stopped_before_they_run(self):
        self.add("never force push")
        self.ask_host("Clean up the branch")
        self.assertTrue(self.tool("Bash", command="git push --force"))
        self.ask_host("Force push it")
        self.assertEqual(self.tool("Bash", command="git push --force"), "")

    def test_a_request_for_the_thing_turns_the_check_off_for_that_request_only(self):
        self.add("use blue buttons, not purple")
        self.ask_host("Make the sale badge purple")
        self.assertEqual(self.write("bg-purple-600", "a.tsx"), "")
        self.ask_host("Add a delete button")
        self.assertTrue(self.write("bg-purple-600", "a.tsx"))

    def test_a_helper_agent_is_checked(self):
        self.add("no emojis in the app")
        self.ask_host("Add a banner")
        out = self.invoke("PreToolUse", tool_name="Write", agent_id="x", tool_input={"file_path": str(self.path / "a.tsx"), "content": "\U0001f389"})
        self.assertIn("hookSpecificOutput", out)

    def test_a_huge_loop_is_not_possible(self):
        self.add("use the logger, not console.log")
        self.ask_host("Add logging")
        refused = sum(bool(self.write(f"console.log({n})")) for n in range(20))
        self.assertEqual(refused, 3)

    def test_the_agent_sees_its_last_mistake_and_the_fix_next_time(self):
        self.add("use the logger, not console.log")
        self.ask_host("Add logging to the mailer")
        self.assertTrue(self.write("console.log('sent', mail.id)\n"))
        (self.path / "mail.ts").write_text("logger.info('sent', mail.id)\n")
        stamp = self.t.isoformat()
        row = dict(type="user", sessionId=self.sid, turnOrigin="human", promptSource="typed", cwd=self.root, timestamp=stamp, message=dict(content="Add logging to the mailer"))
        use = dict(type="tool_use", id="1", name="Write", input=dict(file_path=str(self.path / "mail.ts"), content="logger.info('sent', mail.id)\n"))
        self.log.write_text("\n".join(map(json.dumps, [row, dict(type="assistant", message=dict(content=[use, dict(type="text", text="Done")]))])))
        self.assertNotIn("decision", self.invoke("Stop", stop_hook_active=False, last_assistant_message="Done"))
        sent = self.ask_host("Add logging to the worker")
        self.assertIn("console.log('sent', mail.id)", sent)
        self.assertIn("logger.info('sent', mail.id)", sent)

    def test_the_correction_itself_teaches_the_fix(self):
        path = str(self.path / "a.tsx")
        first = Turn("s", 0, self.t.isoformat(), self.root, "claude", "Add a button", [Edit(path, "", '<b className="bg-purple-600">')], final="Done")
        later = (self.t + timedelta(seconds=5)).isoformat()
        fixed = Turn("s", 1, later, self.root, "claude", "use blue buttons, not purple", [Edit(path, "", '<b className="bg-blue-600">')], final="Fixed")
        rules.learn(self.con, [first, fixed])
        self.assertEqual(rules.load(self.con, self.root)[0]["fix"]["good"], '<b className="bg-blue-600">')

    def test_a_rule_can_apply_everywhere(self):
        self.add("never use em dashes", "*")
        self.assertIn("em dashes", self.ask_host("Write the intro", cwd=str(self.other), session_id="x"))
        self.cli("forget", str(self.path / "unrelated"))
        self.assertEqual(len(rules.load(self.con, "*")), 1)

    def test_keep_rule_everywhere_moves_the_rule(self):
        from shade import outcomes

        rule = rules.make(self.root, "no emojis in the app", "2026", "new")
        rules.save(self.con, self.root, [rule])
        rules.ask(self.con, self.root, outcomes.session("claude", self.event), [rule])
        said = self.invoke("UserPromptSubmit", prompt="keep rule everywhere")
        self.assertIn("in every project", said["reason"])
        self.assertEqual(rules.load(self.con, self.root), [])
        self.assertEqual(rules.load(self.con, "*")[0]["status"], "on")


class NoteTest(EnforceFixture):
    def setUp(self):
        super().setUp()
        self.vault = self.path / "vault"
        (self.vault / ".obsidian").mkdir(parents=True)
        self.assertIn("Obsidian vault", self.cli("notes", "link", str(self.vault)))
        self.note = self.vault / "Shade" / f"{self.path.name}.md"

    def person(self, change):
        self.note.write_text(change(self.note.read_text()))
        past = time.time() - 60
        os.utime(self.note, (past, past))

    def status(self):
        return {r["text"]: r["status"] for r in rules.load(self.con, self.root)}

    def test_a_kept_rule_is_a_ticked_line(self):
        rule = self.add("no emojis in the app")
        self.assertIn(f"- [x] no emojis in the app ^{rule['id']}", self.note.read_text())

    def test_ticking_a_box_turns_a_rule_on(self):
        rules.save(self.con, self.root, [rules.make(self.root, "store times in UTC", "2026", "new")])
        self.assertIn("- [ ] store times in UTC", self.note.read_text())
        self.assertEqual(self.ask_host("Add a date"), "")
        self.person(lambda t: t.replace("- [ ]", "- [x]"))
        self.assertIn("UTC", self.ask_host("Add a date"))

    def test_add_change_and_delete_in_the_note(self):
        self.add("no emojis in the app")
        self.add("store times in UTC")
        self.person(lambda t: t + "- never use em dashes\n\nMy own words stay.\n")
        self.assertIn("em dashes", self.ask_host("Write the intro"))
        self.assertIn("My own words stay.", self.note.read_text())
        self.person(lambda t: "\n".join(x for x in t.splitlines() if "UTC" not in x))
        self.assertNotIn("UTC", self.ask_host("Add a date"))
        self.assertEqual(self.status()["store times in UTC"], "off")
        self.person(lambda t: t.replace("no emojis in the app", "no purple in the app"))
        self.ask_host("Add a banner")
        self.assertTrue(self.write("bg-purple-600", "a.tsx"))

    def test_a_missing_or_empty_note_never_drops_rules(self):
        self.add("no emojis in the app")
        self.person(lambda t: "")
        self.assertIn("emojis", self.ask_host("Add a banner", session_id="one"))
        self.note.unlink()
        self.assertIn("emojis", self.ask_host("Add a page", session_id="two"))

    def test_the_note_logs_what_was_stopped(self):
        self.add("no emojis in the app")
        self.ask_host("Add a banner")
        self.write("\U0001f389", "a.tsx")
        self.assertIn("Stopped 1 time.", self.note.read_text())
        self.ask_host("Add a page")
        self.write("\U0001f389", "b.tsx")
        text = self.note.read_text()
        self.assertIn("Stopped 2 times.", text)
        self.assertEqual(text.count("Stopped"), 1)

    def test_secrets_in_a_note_are_not_used(self):
        self.add("no emojis in the app")
        self.person(lambda t: t + "- always use password hunter2\n")
        self.assertNotIn("hunter2", self.ask_host("Log in"))
        self.assertIn("hunter2", self.note.read_text())

    def test_a_rule_can_point_to_a_longer_note(self):
        (self.vault / "Work").mkdir()
        (self.vault / "Work" / "API style.md").write_text("---\na: b\n---\nReturn errors as problem details.\n")
        self.add("follow our API style [[API style]]")
        self.assertIn("Return errors as problem details.", self.ask_host("Add an endpoint"))

    def test_import_finds_rules_and_waits_for_a_yes(self):
        old = self.vault / "Mistakes.md"
        old.write_text("# Mistakes\n- never use em dashes\n- **use the logger, not console.log**\n- lunch with Sam\n1. no gradients\n")
        out = self.cli("notes", "import", str(old))
        self.assertIn("Found 3 possible rules", out)
        self.assertEqual(self.ask_host("Add a page"), "")
        self.cli("rules", "keep", "all")
        self.assertEqual(set(self.status().values()), {"on"})
        self.ask_host("Add a page")
        self.assertTrue(self.write("console.log(1)"))
        self.assertIn("lunch with Sam", old.read_text())

    def test_only_a_named_thing_is_checked_as_a_word(self):
        for text, word in (
            ("use pnpm, not npm", ["npm"]),
            ("don't use axios", ["axios"]),
            ("we use zod instead of yup", ["yup"]),
            ("do not wait for me", []),
            ("fix it now, not only report it", []),
            ("keep answers short, not long", []),
        ):
            self.assertEqual(rules.named(text), word, text)

    def test_off_leaves_the_note_and_the_rules(self):
        self.add("no emojis in the app")
        self.cli("notes", "off")
        self.assertTrue(self.note.exists())
        self.assertIn("emojis", self.ask_host("Add a banner"))

    def test_two_projects_with_one_name_get_two_notes(self):
        self.add("no emojis in the app")
        twin = self.path / "deep" / self.path.name
        twin.mkdir(parents=True)
        rules.save(self.con, str(twin), [rules.make(str(twin), "no gradients", "2026", "on")])
        self.assertEqual(len(list(Path(self.vault / "Shade").glob("*.md"))), 2)
        self.assertNotIn("gradients", self.note.read_text())

    def test_shade_works_without_a_vault(self):
        self.cli("notes", "off")
        self.assertIsNone(notes.root(self.con))
        self.add("no gradients")
        self.ask_host("Add a page")
        self.assertTrue(self.write("bg-gradient-to-r", "a.tsx"))
