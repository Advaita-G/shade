"""Past corrections become offers, never rules, and only when they really came back."""

import io
import json
import subprocess
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

from shade import db, doctor, lookback, rules
from shade.model import Turn
from tests.test_live import LiveFixture


def said(n, session, text="you rebuilt the page again", cwd="/tmp/a"):
    return dict(ts=f"2026-12-{n + 1:02d}", session=session, cwd=cwd, before="Done.", text=text)


class LookbackTest(LiveFixture):
    def look(self, messages, picked, merged):
        answers = [picked, merged]
        return lookback.find(messages, lambda prompt: answers.pop(0))

    def test_only_a_correction_from_two_chats_is_offered(self):
        messages = [said(0, "a"), said(1, "b"), said(2, "c"), said(3, "c")]
        groups, total = self.look(
            messages,
            {"0": "Keep approved pages", "1": "Keep approved pages", "2": "Answer in short lines", "3": "Answer in short lines"},
            [{"rule": "Answer in short lines", "from": [2, 3]}, {"rule": "Keep pages the user approved", "from": [0, 1]}],
        )
        self.assertEqual(total, 4)
        self.assertEqual([g["rule"] for g in groups], ["Keep pages the user approved"])

    def test_made_up_numbers_and_unsafe_words_are_ignored(self):
        groups, total = self.look(
            [said(0, "a"), said(1, "b")],
            {"0": "Keep approved pages", "1": "Keep approved pages", "77": "Invented", "x": "Invented"},
            [
                {"rule": "Use the password hunter2", "from": [0, 1]},
                {"rule": "Keep pages the user approved", "from": [0, 1, 1, 50, "0", None]},
                {"rule": "Counted twice", "from": [0, 1]},
                "noise",
            ],
        )
        self.assertEqual((total, [len(g["messages"]) for g in groups]), (2, [2]))

    def test_an_unusable_answer_offers_nothing(self):
        def timeout(prompt):
            raise subprocess.TimeoutExpired("claude", 300)

        for call in (lambda prompt: None, timeout, lambda prompt: {"0": "Keep approved pages"}):
            with self.assertRaises(ValueError):
                lookback.find([said(0, "a")], call)

    def test_one_bad_part_does_not_lose_the_others(self):
        def call(prompt):
            if "[0] HELPER" in prompt:
                raise ValueError("stopped")
            if "HELPER:" in prompt:
                return {str(lookback.BATCH): "Keep approved pages", str(lookback.BATCH + 1): "Keep approved pages"}
            return [{"rule": "Keep pages the user approved", "from": [0, 1]}]

        messages = [said(n % 28, f"chat{n}") for n in range(lookback.BATCH + 2)]
        with patch("sys.stderr", io.StringIO()) as err:
            groups, total = lookback.find(messages, call)
        self.assertEqual((len(groups), total), (1, 2))
        self.assertIn("1 of 2 parts", err.getvalue())

    def test_an_excluded_project_and_a_cut_secret_never_leave(self):
        key = "sk-ant-" + "a1B2" * 20
        turns = [
            Turn("s", 0, "2099-01-01", str(self.other), "claude", "Start", final="private words"),
            Turn("s", 1, "2099-01-02", self.root, "claude", "that is wrong again", final="x " + key + " y" * 280),
            Turn("s", 2, "2099-01-03", self.root, "claude", "still wrong my friend", final="Done."),
        ]
        db.state_put(self.con, db.exclusion(self.other), {"repo": str(self.other)})
        (self.path / "projects" / "p").mkdir(parents=True)
        (self.path / "projects" / "p" / "a.jsonl").write_text("")
        (self.path / "sessions").mkdir()
        with patch("shade.lookback.db.agent_home", return_value=self.path), patch(
            "shade.collect.claude.parse_session", return_value=turns
        ):
            found = lookback.collect(self.con, 60)
        self.assertEqual([m["text"] for m in found], ["still wrong my friend"])
        self.assertNotIn("a1B2", found[0]["before"])

    def test_an_offer_is_off_until_a_yes_and_is_not_offered_twice(self):
        group = dict(rule="Keep pages the user approved", messages=[said(0, "a", cwd=self.root), said(1, "b", cwd=str(self.other))])
        ((rule, where),) = lookback.save(self.con, [group])
        self.assertEqual(where, rules.EVERYWHERE)
        self.assertEqual(rules.active(self.con, self.root), [])
        self.assertEqual((rule["count"], rule["chats"]), (2, 2))
        rules.decide(self.con, self.root, rule["id"], "on")
        self.assertIn("approved", self.ask_host("Build a page"))
        self.assertEqual(lookback.save(self.con, [group]), [])

    def test_keep_works_from_any_folder_and_changes_all_or_nothing(self):
        here = dict(rule="Keep pages the user approved", messages=[said(0, "a", cwd=self.root), said(1, "b", cwd=self.root)])
        ((rule, where),) = lookback.save(self.con, [here])
        self.assertEqual(where, self.root)
        with self.assertRaises(SystemExit):
            self.cli("rules", "keep", rule["id"], "nope00", folder=str(self.other))
        self.assertEqual(rules.active(self.con, self.root), [])
        self.cli("rules", "keep", rule["id"], folder=str(self.other))
        self.assertEqual(len(rules.active(self.con, self.root)), 1)
        self.assertEqual(rules.active(self.con, str(self.other)), [])

    def test_pick_by_number(self):
        texts = ["Keep pages the user approved", "Answer in short lines", "Check every page on a phone"]
        groups = [dict(rule=t, messages=[said(0, "a"), said(1, "b", cwd="/tmp/b")]) for t in texts]
        offered = lookback.save(self.con, groups)
        with self.assertRaises(SystemExit):
            lookback.keep(self.con, "1")
        db.state_put(self.con, "lookback-list", {"repo": "*", "ids": [r["id"] for r, _ in offered]})
        for bad in ("4", "0", "words"):
            with self.assertRaises(SystemExit):
                lookback.keep(self.con, bad)
        with redirect_stdout(io.StringIO()):
            lookback.keep(self.con, "1, 3")
            self.assertEqual({r["text"] for r in rules.active(self.con, self.root)}, {texts[0], texts[2]})
            lookback.keep(self.con, "all")
        self.assertEqual(len(rules.active(self.con, self.root)), 3)

    def test_the_home_folder_is_not_a_project(self):
        group = dict(rule="Keep pages the user approved", messages=[said(0, "a", cwd=self.root), said(1, "b", cwd=self.root)])
        with patch("shade.lookback.Path.home", return_value=self.path):
            self.assertEqual(lookback.save(self.con, [group])[0][1], rules.EVERYWHERE)

    def test_a_secret_in_a_quote_is_not_stored(self):
        messages = [said(0, "a"), said(1, "b", "wrong again, the password is hunter2")]
        ((rule, _),) = lookback.save(self.con, [dict(rule="Keep pages the user approved", messages=messages)])
        self.assertEqual(rule["quote"], "")

    def test_nothing_is_sent_without_a_yes(self):
        args = SimpleNamespace(connection=self.con, days=60, yes=False, keep=None)
        many = [said(n % 28, "a") for n in range(30)]
        with (
            patch("shade.lookback.shutil.which", return_value="/bin/x"),
            patch("shade.lookback.collect", return_value=many),
            patch("shade.lookback.answer", side_effect=AssertionError("sent")),
            patch("sys.stdin", io.StringIO("")),
            redirect_stdout(io.StringIO()),
            self.assertRaises(SystemExit),
        ):
            lookback.command(args)


class DoctorTest(LiveFixture):
    def report(self, found, speed: "int | None" = 40):
        out, code = io.StringIO(), 0
        with patch("shade.doctor.entries", side_effect=[found, ({}, "")]), patch(
            "shade.doctor.runs", return_value=speed
        ), patch("shade.doctor.Path.cwd", return_value=self.path), redirect_stdout(out):
            try:
                doctor.command(SimpleNamespace(connection=self.con))
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue()

    def test_it_says_what_is_wrong(self):
        whole = {kind: "shade hook claude" for kind in doctor.KINDS}, ""
        code, text = self.report(whole)
        self.assertEqual(code, 0)
        self.assertIn("no chat has used it yet", text)
        self.ask_host("Build a page")
        self.assertIn("Last used just now", self.report(whole)[1])
        code, text = self.report(({"Stop": "shade hook claude"}, ""))
        self.assertEqual(code, 1)
        self.assertNotIn("working.", text)
        self.assertEqual(self.report(whole, speed=None)[0], 1)
        db.state_put(self.con, "seen:claude", {"when": "2026-01-01T00:00:00+00:00"})
        self.assertEqual(self.report(whole)[0], 1)
        db.state_put(self.con, "seen:claude", None)
        db.state_put(self.con, "gate_on", False)
        self.assertIn("Shade is off", self.report(whole)[1])
        db.state_put(self.con, db.exclusion(self.root), {"repo": self.root})
        self.assertIn("leave this folder alone", self.report(whole)[1])

    def test_it_reads_odd_settings(self):
        def read(text):
            (self.path / "settings.json").write_text(text)
            with patch("shade.doctor.db.agent_home", return_value=self.path):
                return doctor.entries("claude")

        own = {"command": "x -m shade.cli hook claude --live", "timeout": 120}
        hooks = {"Stop": [None, {"hooks": [{"command": None}, own]}], "PreToolUse": [{"matcher": "Read", "hooks": [own]}]}
        found, problem = read(json.dumps({"hooks": hooks}))
        self.assertEqual((list(found), problem), (["Stop"], ""))
        # An old short limit would stop the second look, so it does not count as connected.
        self.assertEqual(read(json.dumps({"hooks": {"Stop": [{"hooks": [{**own, "timeout": 4}]}]}}))[0], {})
        self.assertIn("turned off", read(json.dumps({"hooks": hooks, "disableAllHooks": True}))[1])
        self.assertIn("cannot read", read("{broken")[1])
