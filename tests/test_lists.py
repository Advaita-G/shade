import tempfile
import unittest
from pathlib import Path

from shade import checks, db, notes

NOTE = """# Guide

Do:

- Save results with `--output`.

Do not:

- Guess the shape of an object.
- Call `delete --yes` or `jobs cancel --yes` unless the user asked for it.
- Never print API keys.

## Later

- Save completed results to a file.
"""


class DoNotListTest(unittest.TestCase):
    """A real CLAUDE.md often says "Do not:" once, with bare bullets below it."""

    def found(self, text):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "AGENTS.md"
            path.write_text(text)
            con = db.connect(Path(folder) / "s.db")
            try:
                return [r["text"] for r in notes.gather(con, "/r", path)]
            finally:
                con.close()

    def test_bare_bullets_take_the_heading(self):
        found = self.found(NOTE)
        self.assertIn("Do not guess the shape of an object", found)
        self.assertIn("Never print API keys", found)
        self.assertEqual(len(found), 3, found)

    def test_other_headings_work_and_end_at_the_next_text(self):
        for head in ("## Never", "**Don't:**", "### Do not"):
            found = self.found(f"{head}\n\n- Edit old migrations\n\nSome text.\n\n- Write short names\n")
            self.assertEqual(len(found), 1, (head, found))
            self.assertTrue(found[0].endswith("edit old migrations"), found)


class NamedCommandTest(unittest.TestCase):
    def hits(self, rule, command):
        return any(checks.in_command(c, command) for c in checks.build(rule) if c.kind == "command")

    def test_a_command_in_code_marks_is_checked(self):
        rule = "Do not call `delete --yes` or `jobs cancel --yes` unless the user asked for it"
        self.assertTrue(self.hits(rule, "ep surveys delete abc --yes"))
        self.assertTrue(self.hits(rule, "cd x && ep jobs cancel 12 --yes"))
        self.assertFalse(self.hits(rule, "ep surveys delete abc"))
        self.assertFalse(self.hits(rule, "ep jobs list"))
        self.assertFalse(self.hits(rule, "grep -n 'delete --yes' README.md"))
        self.assertFalse(self.hits("never run `terraform apply`", "echo terraform apply"))
        self.assertTrue(self.hits("never run `terraform apply`", "terraform apply -auto-approve"))

    def test_a_request_and_narrow_rules_are_left_alone(self):
        check = next(c for c in checks.build("never run `terraform apply`") if c.kind == "command")
        self.assertTrue(checks.asked_for(check, "please apply the terraform change now"))
        self.assertFalse(self.hits("don't use `any` in types", "ls any"))
        rule = "Do not use `--background --output` without `--wait`"
        self.assertFalse(self.hits(rule, "ep run --background --output x --wait"))
        self.assertFalse(self.hits("don't run `npm test` before `npm install`", "npm test"))


if __name__ == "__main__":
    unittest.main()
