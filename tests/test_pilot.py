import io
import json
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from shade import preferences
from tests.test_live import LiveFixture


class PilotTest(LiveFixture):
    def setUp(self):
        super().setUp()
        self.key = self.learn()
        preferences.approve(self.con, self.key, self.root)

    def start(self, session, guided, *, request=None, agent="claude", kind="opportunity"):
        self.sid = self.event["session_id"] = session
        with (
            patch("sys.stdin", io.StringIO(request or self.ask)),
            patch("secrets.randbelow", return_value=int(guided)),
        ):
            text = self.cli("pilot", "start", agent, kind)
        self.assertNotIn(self.ask, text)
        self.assertNotIn("control", text.lower())
        self.t = datetime.now(timezone.utc)
        return text.split()[1]

    def test_stale_transcripts_do_not_count_even_when_the_text_matches(self):
        key = self.start("stale", True)
        self.ask_host(self.ask)
        self.t -= timedelta(days=1)
        self.assertFalse(self.answer(self.ask, "CSV"))
        with self.assertRaises(SystemExit):
            self.finish(key, "clean")
        self.finish(key, "unknown")

    def test_unknown_origins_and_excluded_nested_directories_cannot_qualify(self):
        for agent in ("codex", "claude"):
            key = self.start(agent, True, agent=agent)
            self.ask_host(self.ask, agent)
            self.answer(self.ask, "JSONL", agent=agent, session_id="other")
            rows = [json.loads(s) for s in self.log.read_text().splitlines()]
            if agent == "codex":
                rows[0]["payload"]["source"] = "unidentified"
            else:
                rows[0].pop("turnOrigin")
                rows[0].pop("promptSource")
            self.log.write_text("\n".join(map(json.dumps, rows)))
            self.assertFalse(self.invoke("Stop", agent, last_assistant_message="JSONL"))
            with self.assertRaises(SystemExit):
                self.finish(key, "clean")
            self.finish(key, "unknown")
        (self.path / ".git").mkdir()
        self.cli("forget", str(self.other))
        with patch("sys.stdin", io.StringIO(self.ask)), self.assertRaises(SystemExit):
            self.cli("pilot", "start", "codex", "opportunity", folder=str(self.other))

    def test_empty_local_report_has_no_participant_or_identity_side_effect(self):
        self.assertIn("0 installation", self.cli("pilot", "report"))
        with self.assertRaisesRegex(SystemExit, "No enrolled"):
            self.cli("pilot", "export")
        self.assertFalse(
            self.con.execute("select 1 from state where key='pilot-participant'").fetchone()
        )

    def test_hidden_host_guidance_is_visible_locally_only_until_closed(self):
        key = self.start("receipt", True)
        cue = self.ask_host(self.ask)
        reason = self.answer(self.ask, "CSV")["reason"]
        self.answer(self.ask, "JSONL", again=True)
        current = self.cli("pilot", "status")
        self.assertIn(cue, current)
        self.assertIn(reason, current)
        self.assertNotIn(self.ask, current)
        self.export()
        self.finish(key, "clean", "--hint", "useful", "--retry", "valid")
        stored = str(list(map(tuple, self.con.execute("select * from pilot_tasks"))))
        self.assertNotIn(cue, stored)
        self.assertNotIn(reason, stored)

    def test_later_work_can_start_while_an_earlier_answer_awaits_review(self):
        one = self.start("first", True)
        self.ask_host(self.ask)
        self.answer(self.ask, "JSONL")
        two = self.start("second", False)
        pending = self.cli("pilot", "status")
        self.assertIn(one, pending)
        self.assertIn(two, pending)
        self.ask_host(self.ask)
        self.answer(self.ask, "CSV")
        self.finish(two, "repeat")
        self.assertIn("1/1 adverse", self.cli("pilot", "report"))
        self.assertNotIn(two, self.cli("pilot", "status"))
        self.finish(one, "clean", "--hint", "useful")
        self.assertIn("2 verified tasks", self.cli("pilot", "report"))
        self.assertIn("No open", self.cli("pilot", "status"))

    def test_work_items_stay_out_of_future_imports_and_unfinished_results_survive(self):
        key = self.start("frozen", True)
        self.log = self.path / ".claude/projects/sample/frozen.jsonl"
        self.log.parent.mkdir(parents=True)
        self.event["transcript_path"] = str(self.log)
        self.ask_host(self.ask)
        self.answer(self.ask, "CSV")
        self.answer(self.ask, "CSV", again=True)
        self.assertIn("unresolved", self.cli("pilot", "status"))
        self.finish(key, "repeat", "--retry", "valid", "--hint", "useful")
        with self.log.open("a") as f:
            f.write(
                "\n"
                + json.dumps(
                    {
                        "type": "user",
                        "sessionId": self.sid,
                        "cwd": self.root,
                        "timestamp": self.t.isoformat(),
                        "message": {"content": "Always use quarterly gross revenue."},
                    }
                )
            )
        with patch.dict("os.environ", HOME=self.root):
            self.assertIn("0 new", self.cli("learn", "--agent", "claude"))
        self.assertIn("1 unresolved", self.cli("pilot", "report"))
        self.assertEqual(len(preferences.matching(self.con, self.root)), 1)

    def test_unjudged_one_in_fifty_and_masked_misses(self):
        from contextlib import redirect_stdout

        from shade.pilot import report

        with redirect_stdout(io.StringIO()) as out:
            report(
                [
                    dict(
                        participant="0" * 32,
                        days=4,
                        cells=[
                            ["claude", 1, 1, "answered", "none", "none", "clean", 49],
                            ["claude", 1, 1, "answered", "unknown", "none", "unknown", 1],
                            ["claude", 0, 1, "answered", "none", "none", "repeat", 2],
                            ["claude", 0, 1, "answered", "none", "none", "clean", 48],
                        ],
                    )
                ]
            )
        self.assertIn("1/50 adverse", out.getvalue())
        self.assertIn("2.00%", out.getvalue())
        self.assertIn("50.0% adverse reduction", out.getvalue())

    def finish(self, key, result, *ratings):
        self.cli("pilot", "close", key, result, *ratings)

    def export(self):
        raw = self.cli("pilot", "export")
        for banned in (self.root, self.ask, self.key, "sales", "JSONL", "CSV", "customer", "thread"):
            self.assertNotIn(banned, raw)
        return json.loads(raw)

    def test_randomized_comparison_counts_real_decisions_and_every_silent_task(self):
        for agent in ("claude", "codex"):
            for guided in (False, True):
                key = self.start(agent + str(guided), guided, agent=agent)
                self.assertEqual(bool(self.ask_host(self.ask, agent)), guided)
                self.assertFalse(self.ask_host(self.ask, agent))
                self.assertEqual(bool(self.answer(self.ask, "CSV", agent=agent)), guided)
                self.assertFalse(self.answer(self.ask, "JSONL", again=True, agent=agent))
                self.assertFalse(self.answer(self.ask, "CSV", agent=agent))
                if guided:
                    self.finish(key, "clean", "--hint", "useful", "--retry", "valid")
                else:
                    with self.assertRaises(SystemExit):
                        self.finish(key, "repeat", "--hint", "useful")
                    self.finish(key, "repeat")
                self.assertFalse(self.ask_host(self.ask, agent))
        key = self.start("quiet", True, request="Describe the menu", kind="other")
        self.assertFalse(self.ask_host("Describe the menu"))
        self.assertFalse(self.answer("Describe the menu", "Well organized."))
        with self.assertRaises(SystemExit):
            self.finish(key, "repeat")
        self.finish(key, "clean")
        self.assertFalse(self.outcomes())
        result = self.cli("pilot", "report")
        for msg in (
            "5 verified tasks",
            "0/3 unnecessary",
            "2/2 valid retries",
            "2/2 control",
            "0/2 guided",
            "100.0% observed reduction",
        ):
            self.assertIn(msg, result)
        self.assertEqual(self.export()["days"], 1)
        self.assertNotIn(self.ask, str(list(map(tuple, self.con.execute("select * from pilot_tasks")))))

    def test_unsubmitted_automated_wrong_session_and_missing_checks_stay_unknown(self):
        key = self.start("one", True)
        with self.assertRaises(SystemExit):
            self.start("other", False)
        with self.assertRaises(SystemExit):
            self.finish(key, "clean")
        self.finish(key, "abandoned")
        key = self.start("two", True)
        self.ask_host(self.ask)
        self.answer(self.ask, "CSV", session_id="different")
        self.log.write_text(self.log.read_text().replace('"human"', '"sdk"').replace('"typed"', '"sdk"'))
        self.assertFalse(self.invoke("Stop", last_assistant_message="CSV"))
        with self.assertRaises(SystemExit):
            self.finish(key, "clean")
        self.finish(key, "unknown")
        key = self.start("retry", True)
        self.ask_host(self.ask)
        self.answer(self.ask, "CSV")
        with self.assertRaises(SystemExit):
            self.finish(key, "clean", "--retry", "valid")
        self.finish(key, "unknown")
        text = self.cli("pilot", "report")
        self.assertIn("0 verified tasks", text)
        self.assertIn("3/3 adverse", text)
        self.assertIn("0/1 valid retries", text)
        self.assertNotIn("0.0% observed reduction", text)

    def test_bad_and_unjudged_interventions_count_once_with_unrated_repeats(self):
        for i, rating in enumerate(("unnecessary", "wrong", "unknown")):
            key = self.start(str(i), True)
            self.ask_host(self.ask)
            self.answer(self.ask, "CSV")
            self.answer(self.ask, "JSONL", again=True)
            self.finish(key, "unknown", "--hint", rating, "--retry", rating)
        text = self.cli("pilot", "report")
        self.assertIn("2/3 unnecessary", text)
        self.assertIn("3/3 adverse", text)
        self.assertIn("0/3 valid retries", text)
        self.assertTrue(self.ask_host(self.ask, session_id="outside"))

    def test_exports_are_pseudonymous_validated_and_deduplicated(self):
        key = self.start("private", False)
        self.ask_host(self.ask)
        self.answer(self.ask, "JSONL")
        self.finish(key, "clean")
        data = self.export()
        self.assertEqual(self.export(), data)
        out = self.path / "result.json"
        out.write_text(json.dumps(data))
        self.assertIn("1 verified tasks", self.cli("pilot", "report", str(out)))
        with self.assertRaises(SystemExit):
            self.cli("pilot", "report", str(out), str(out))
        out.write_text('{"days":0,' + json.dumps(data)[1:])
        with self.assertRaisesRegex(SystemExit, "Duplicate"):
            self.cli("pilot", "report", str(out))
        for bad in (
            dict(data, days=900),
            dict(data, cells=data["cells"] * 2),
            dict(data, extra=self.ask),
            dict(data, participant="../oops"),
            dict(data, days=True),
        ):
            out.write_text(json.dumps(bad))
            with self.assertRaises(SystemExit):
                self.cli("pilot", "report", str(out))
        for index, value in ((0, "untrusted"), (1, True), (4, "useful"), (-1, 0), (-1, False)):
            bad = self.export()
            bad["cells"][0][index] = value
            out.write_text(json.dumps(bad))
            with self.assertRaises(SystemExit):
                self.cli("pilot", "report", str(out))
        self.cli("forget", self.root)
        self.assertFalse(self.export()["cells"])
        with self.assertRaises(SystemExit):
            self.start("excluded", True)

    def test_five_installations_are_reported_without_claiming_five_people(self):
        files = []
        for i in range(5):
            path = self.path / f"export-{i}.json"
            path.write_text(
                json.dumps(
                    dict(
                        format=1,
                        participant=f"{i:032x}",
                        days=3,
                        cells=[
                            ["codex", 0, 1, "answered", "none", "none", "repeat", 5],
                            ["claude", 0, 1, "answered", "none", "none", "clean", 5],
                            ["codex", 1, 1, "rechecked", "none", "valid", "clean", 5],
                            ["claude", 1, 1, "answered", "useful", "none", "clean", 4],
                            ["claude", 1, 1, "answered", "none", "none", "repeat", 1],
                        ],
                    )
                )
            )
            files.append(str(path))
        result = self.cli("pilot", "report", *files)
        for value in (
            "5 installation(s), 100 verified tasks",
            "5 with 20",
            "80.0% observed",
            "80.0% adverse",
            "25/25 valid retries",
            "5 silent repeats",
            "Confirm independent",
            "#5 (3 active UTC days overall) codex: 10/10 reviewed, 5/5 control, 0/5 guided repeats, 5/5 valid retries",
        ):
            self.assertIn(value, result)

    def test_no_switch_when_not_enrolled_and_no_reuse_of_a_known_session(self):
        self.assertTrue(self.ask_host(self.ask))
        key = self.start(self.sid, False)
        self.assertTrue(self.ask_host(self.ask))
        self.answer(self.ask, "JSONL")
        with self.assertRaises(SystemExit):
            self.finish(key, "clean")
        self.finish(key, "unknown")
        self.cli("off")
        with self.assertRaises(SystemExit):
            self.start("paused", True)
