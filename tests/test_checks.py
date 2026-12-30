"""The words of a rule become exact checks, and only when the words are clear."""

import unittest
from types import SimpleNamespace

from shade import checks, rules


def edit(new, path="src/a.tsx", old="", exists=False, before=0, after=0):
    return SimpleNamespace(path=path, old=old, new=new, exists=exists, before=before, after=after)


def caught(rule, new, path="src/a.tsx", avoid=(), **kw):
    return [c.name for c in checks.build(rule, tuple(avoid)) if checks.in_edit(c, edit(new, path, **kw))]


def built(rule):
    return checks.build(rule, tuple(rules.named(rule)))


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

    def test_a_rule_about_emails_never_stops_code(self):
        def names(rule):
            return [c.name for c in checks.build(rule)]

        self.assertEqual(names("In outreach emails, do not use semicolons or slogan lines that sound like AI"), [])
        self.assertEqual(names("never use semicolons in cover letters"), [])
        self.assertEqual(names("do not use semicolons"), ["a semicolon"])
        self.assertEqual(names("Email scripts: do not use semicolons"), ["a semicolon"])

    def test_a_rule_about_emails_checks_letters_and_leaves_code_alone(self):
        for rule, bad, avoid in (
            ("In outreach emails, do not use em dashes", 'x = "a \u2014 b"', ()),
            ("In outreach emails, do not use emojis", 'x = "\U0001f389"', ("emojis",)),
            ("In outreach emails, do not use synergy", "synergy = 3", ("synergy",)),
        ):
            for path in ("a.py", "src/a.ts", "a.json"):
                self.assertEqual(caught(rule, bad, path, avoid), [], (rule, path))
            # A single named word was never checked in prose files.
            for path in ("mail.html",) if avoid == ("synergy",) else ("mail.md", "mail.txt", "mail.html"):
                self.assertTrue(caught(rule, bad, path, avoid), (rule, path))
        # A rule that also names the product still checks its code.
        for rule in ("no emojis in the app, same for emails", "In emails and on the website, never use emojis"):
            self.assertTrue(caught(rule, "<p>\U0001f389</p>", "a.tsx"), rule)
        # A command rule that mentions email is still a command rule.
        self.assertTrue(checks.build("never force push, email me first"))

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

    def test_protected_dotfiles(self):
        def blocked(rule, path):
            return any(checks.in_edit(c, edit("x", path, exists=True)) for c in built(rule))

        for rule in ("never edit .env", "never touch .env files"):
            for path in (".env", "app/.env.local", ".env.production"):
                with self.subTest(rule=rule, path=path):
                    self.assertTrue(blocked(rule, path))
            for path in ("src/env.ts", ".envrc", ".env.example", "app/.env.sample"):
                self.assertFalse(blocked(rule, path), (rule, path))
        self.assertTrue(blocked("never edit .env.example", ".env.example"))
        self.assertTrue(blocked("never touch .npmrc", "web/.npmrc"))
        self.assertFalse(blocked("never touch .npmrc", "web/.npmrc.old"))

    def test_plain_commands(self):
        for rule, bad, fine in (
            ("never run prisma migrate reset", "prisma migrate reset", "prisma migrate deploy"),
            ("never run prisma migrate reset", "cd db && npx prisma migrate reset --force", "echo prisma migrate reset"),
            ("never use git add -A", "git add -A", "git add -p"),
            ("never run deployctl --force", "deployctl --force", "deployctl --forceful"),
            ("use uv, never pip", "pip install x", "uv pip install x"),
            ("use uv, never pip", "python3 -m pip install x", "grep pip requirements.txt"),
            ("use pnpm, not npm", "npm install", "pnpm install"),
            ("use uv, not pip", "pip3 install x", "pipx install x"),
            ("use uv, not pip", "python3 -m pip3.12 install x", "grep pip3 README.md"),
            ("use pip3, not pip", "pip install x", "pip3 install x"),
            ("use python3, not python", "python a.py", "python3 a.py"),
            ("never run rails db:drop", "bundle exec rails db:drop", "rails db:migrate"),
            ("never run rake db:reset", "bin/rake db:reset", "bin/rake db:reset:cache"),
        ):
            commands = [c for c in built(rule) if c.kind == "command"]
            hits = [c for c in commands if checks.in_command(c, bad)]
            with self.subTest(rule=rule, command=bad):
                self.assertTrue(hits)
                self.assertTrue(all(checks.asked_for(c, "please run " + bad) for c in hits))
                self.assertFalse(any(checks.in_command(c, fine) for c in commands))

    def test_deploy_delete_and_drop_rules(self):
        for rule, bad, fine in (
            ("don't deploy to production", "vercel deploy --prod", "vercel deploy"),
            ("don't deploy to production", "npm run deploy", "npm run build"),
            ("never do a production deploy", "npx vercel --prod", "vercel ls"),
            ("never run vercel deploy", "vercel deploy --prod", "vercel ls"),
            ("never deploy without asking", "fly deploy", "fly status"),
            ("don't delete files", "rm notes.txt", "rm -rf node_modules"),
            ("don't delete files", "rm -rf node_modules notes", "rm -f /tmp/a.txt"),
            ("don't delete files", "rm /tmp/../etc/x", "git rm --cached a.txt"),
            ("never delete my files without asking", "cd a && rm b", "grep rm b"),
            ("don't drop tables", "psql -c 'DROP TABLE users'", "psql -c 'SELECT 1'"),
            ("never drop the database", "dropdb shop", "grep -r 'psql drop table' ."),
        ):
            commands = [c for c in built(rule) if c.kind == "command"]
            hits = [c for c in commands if checks.in_command(c, bad)]
            with self.subTest(rule=rule, command=bad):
                self.assertTrue(hits)
                self.assertFalse(any(checks.in_command(c, fine) for c in commands))
        for rule in (
            "never deploy on Fridays",
            "don't delete files in src/old",
            "don't drop the ball",
            "no deploy buttons in the UI",
        ):
            with self.subTest(rule=rule):
                self.assertFalse([c for c in built(rule) if c.kind == "command"])
        delete = next(c for c in built("don't delete files") if c.kind == "command")
        self.assertTrue(checks.asked_for(delete, "please delete the old notes file"))

    def test_named_words_obey_conditions(self):
        for rule in (
            "don't use useEffect for fetching",
            "avoid axios in tests",
            "use fetch instead of axios when loading data",
            "never use pip in tests",
            "never run the e2e tests",
            "never change the API",
            "never print a whole note",
            "don't make the text too small",
        ):
            with self.subTest(rule=rule):
                self.assertFalse(built(rule))
        for place in ("in this project", "in the app", "here"):
            rule = "don't use useEffect " + place
            self.assertTrue(any(checks.in_edit(c, edit("useEffect(fn)")) for c in built(rule)), rule)
        swap = built("use fetch instead of axios")
        self.assertTrue(any(checks.in_edit(c, edit("axios.get(url)")) for c in swap))
        self.assertFalse(any(checks.in_edit(c, edit("fetch(url)")) for c in swap))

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
