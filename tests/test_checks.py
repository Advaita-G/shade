"""The words of a rule become exact checks, and only when the words are clear."""

import unittest
from types import SimpleNamespace

from shade import checks


def edit(new, path="src/a.tsx", old="", exists=False, before=0, after=0):
    return SimpleNamespace(path=path, old=old, new=new, exists=exists, before=before, after=after)


def caught(rule, new, path="src/a.tsx", avoid=(), **kw):
    return [c.name for c in checks.build(rule, tuple(avoid)) if checks.in_edit(c, edit(new, path, **kw))]


class ChecksTest(unittest.TestCase):
    def test_a_color_rule_finds_every_way_to_write_the_color(self):
        for rule in ("use blue buttons, not purple", "no purple in the UI", "never use purple", "stop using purple"):
            for bad in (
                'className="bg-purple-600"',
                'className="hover:bg-violet-500"',
                'style={{ background: "#7c3aed" }}',
                "color: #8b5cf6;",
                "color: rgb(168, 85, 247);",
                "color: rgb(168 85 247 / 50%);",
                "color: hsl(271, 91%, 65%);",
                "color: oklch(0.558 0.288 302.321);",
                "background: purple;",
            ):
                self.assertTrue(caught(rule, bad), (rule, bad))
            for fine in (
                'className="bg-blue-600"',
                "color: #2563eb;",
                "color: #4f46e5;",
                "color: #ffffff;",
                "color: #6b7280;",
                "color: oklch(0.546 0.245 262.881);",
                "purplebot()",
                "see issue #123 and #528",
                "// was purple",
                "color: #d9d4ea;",
                "background: #16121f;",
                'const terms = "purple pipe, recycled water"',
            ):
                self.assertEqual(caught(rule, fine), [], (rule, fine))

    def test_other_colors(self):
        self.assertTrue(caught("no pink", 'fill="#ec4899"'))
        self.assertTrue(caught("never use red here", 'fill="#dc2626"'))
        self.assertTrue(caught("no orange", 'fill="#f97316"'))
        self.assertTrue(caught("no green", 'fill="#16a34a"'))
        self.assertTrue(caught("use white cards, not gray", "bg-gray-100 #f3f4f6"))
        self.assertEqual(caught("no green", 'fill="#2563eb"'), [])

    def test_common_code_and_writing_rules(self):
        for rule, bad, fine, path in (
            ("never use em dashes", "Fast \u2014 and simple", "Fast and simple - yes", "content/a.md"),
            ("no emojis in the app", "<p>Done \U0001f389</p>", "<p>Done</p>", "a.tsx"),
            ("use the logger, not console.log", "console.log(x)", "logger.info(x)", "a.ts"),
            ("never use the any type", "function f(x: any) {}", "const many = company", "a.ts"),
            ("don't use any", "const x = y as any", "// use any of these", "a.ts"),
            ("use named exports, not default exports", "export default function A() {}", "export function A() {}", "a.tsx"),
            ("no default exports", "export default A", "export { A }", "a.tsx"),
            ("no gradients", "bg-gradient-to-r from-a", "bg-white", "a.tsx"),
            ("don't use inline styles", "<p style={{ margin: 1 }}>", '<p className="m-1">', "a.tsx"),
            ("use rem, not px", "margin: 12px;", "margin: 1rem;", "a.css"),
            ("never use var, use const", "var x = 1", "const x = 1", "a.js"),
            ("don't add comments", "// add one", "x += 1", "a.js"),
            ("use tabs, not spaces", "    x = 1", "\tx = 1", "a.py"),
            ("no print statements", "    print(x)", "    log.info(x)", "a.py"),
            ("don't leave TODOs", "// TODO finish", "// finish", "a.js"),
        ):
            self.assertTrue(caught(rule, bad, path), rule)
            self.assertEqual(caught(rule, fine, path), [], rule)

    def test_unclear_rules_stay_reminders(self):
        for rule in (
            "money is always integer cents",
            "store all times in UTC",
            "never remove the comments",
            "don't delete the emojis",
            "don't touch the purple theme",
            "never run the e2e tests",
            "keep answers short",
            "no emojis in commit messages",
            "never use gradients on buttons",
            "always use em dashes",
            "use purple buttons",
            "never change the API",
            "don't make the text too small",
            "never print a whole note",
            "keep it short \u2014 do not ask twice",
            "no new classes of bugs",
        ):
            self.assertEqual([c.name for c in checks.build(rule)], [], rule)

    def test_a_framework_page_may_use_a_default_export(self):
        self.assertEqual(caught("no default exports", "export default function Page() {}", "app/page.tsx"), [])
        self.assertEqual(caught("no default exports", "export default {}", "vite.config.ts"), [])

    def test_a_test_may_name_the_thing_that_must_be_absent(self):
        line = 'expect(button.className).not.toContain("purple");'
        self.assertEqual(caught("no purple", line, "src/a.test.tsx"), [])
        self.assertTrue(caught("no purple", 'expect(x.className).toContain("bg-purple-600");', "src/a.test.tsx"))

    def test_only_new_lines_count(self):
        self.assertEqual(caught("no purple", "bg-purple-600\nx", old="bg-purple-600"), [])

    def test_protected_files(self):
        for rule, bad, fine in (
            ("never edit src/generated", "src/generated/api.ts", "src/api.ts"),
            ("never edit files in src/generated/", "src/generated/api.ts", "src/generator.ts"),
            ("don't touch the lockfile", "package-lock.json", "package.json"),
            ("never edit generated files", "lib/api.gen.ts", "lib/api.ts"),
            ("do not modify config.yaml", "app/config.yaml", "app/config.ts"),
            ("never touch the vendor folder", "vendor/x.js", "src/vendors.js"),
            ("never edit *.pb.go", "api/user.pb.go", "api/user.go"),
        ):
            self.assertTrue(caught(rule, "x", bad, exists=True), rule)
            self.assertEqual(caught(rule, "x", fine, exists=True), [], rule)
        old = "never edit old migrations"
        self.assertTrue(caught(old, "x", "db/migrations/1.sql", exists=True))
        self.assertEqual(caught(old, "x", "db/migrations/2.sql", exists=False), [])

    def test_a_size_limit_ignores_files_that_were_already_too_long(self):
        rule = "keep files under 200 lines"
        self.assertTrue(caught(rule, "x", before=190, after=230))
        self.assertEqual(caught(rule, "x", before=250, after=251), [])
        self.assertEqual(caught(rule, "x", before=10, after=200), [])
        self.assertTrue(caught("no files over 300 lines", "x", before=0, after=301))

    def test_commands(self):
        def ran(rule, command, avoid=()):
            return [c.name for c in checks.build(rule, tuple(avoid)) if c.kind == "command" and checks.in_command(c, command)]

        self.assertTrue(ran("never force push", "git push --force origin x"))
        self.assertTrue(ran("never force push", "cd a && git push -f"))
        self.assertEqual(ran("never force push", "git push origin fix-force"), [])
        self.assertTrue(ran("never push without asking me", "git push"))
        self.assertEqual(ran("never push without asking me", 'git log --grep "git push"'), [])
        self.assertTrue(ran("don't push to main", "git push origin main"))
        self.assertEqual(ran("don't push to main", "git push origin feature"), [])
        self.assertTrue(ran("use pnpm, not npm", "CI=1 npm install", ["npm"]))
        self.assertEqual(ran("use pnpm, not npm", "grep npm README.md", ["npm"]), [])
        self.assertTrue(ran("never use rm -rf", "rm -rf build"))

    def test_a_search_for_the_word_is_not_a_command(self):
        check = next(c for c in checks.build("use pnpm, not npm", ("npm",)) if c.kind == "command")
        for search in ('rg "yarn|npm|pnpm" docs', "rg 'yarn|npm' docs", 'grep -E "a|npm install" x', 'echo "one\nnpm install"'):
            self.assertFalse(checks.in_command(check, search), search)
        self.assertTrue(checks.in_command(check, 'cd "my app" && npm install'))

    def test_the_person_can_always_ask_for_it(self):
        check = checks.build("use blue buttons, not purple")[0]
        self.assertTrue(checks.asked_for(check, "Make the sale badge purple"))
        self.assertFalse(checks.asked_for(check, "I said not purple"))
        self.assertFalse(checks.asked_for(check, "remove the purple from this page"))
        self.assertFalse(checks.asked_for(check, "Add a delete button"))
        push = checks.build("never push without asking me")[0]
        self.assertTrue(checks.asked_for(push, "ok push it"))

    def test_a_new_function_needs_a_test(self):
        self.assertEqual([c.kind for c in checks.build("every new function needs a test")], ["add-test"])
        self.assertEqual([c.kind for c in checks.build("always run the tests before you say done")], ["run-tests"])
        self.assertEqual([c.kind for c in checks.build("never say done without running the tests")], ["run-tests"])
        work = [edit("export function total(x) {", "src/a.ts")]
        self.assertTrue(checks.needs_test(work))
        self.assertIsNone(checks.needs_test(work + [edit("test()", "src/a.test.ts")]))
        self.assertIsNone(checks.needs_test([edit("const x = 1", "src/a.ts")]))


if __name__ == "__main__":
    unittest.main()
