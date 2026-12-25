import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from shade import coach, db, edits, evidence, integration, preferences
from shade.model import Edit, Turn


class CoachTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name).resolve()
        self.repo = str(self.path)
        self.con = db.connect(self.path / "state.db")
        self.addCleanup(self.con.close)
        self.git("init", "-q")
        self.old = self.path / "old.py"
        self.old.write_text("pending = True\n")
        self.git("add", "old.py")
        self.git("commit", "-qm", "base")
        self.new = self.path / "fresh.py"
        self.request = "Implement webhook delivery"
        self.task = Turn("trial", 0, "2026-04-03", self.repo, "claude", self.request)

    def git(self, *args):
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Example",
                "-c",
                "user.email=demo@example.org",
                "-c",
                "commit.gpgSign=false",
                "-c",
                "core.hooksPath=/dev/null",
                *args,
            ],
            cwd=self.path,
            check=True,
        )

    def accept(self, arg, option=", retries=4"):
        self.old.write_text(f"api.post({arg})\n")
        edits.capture(self.con, self.repo, f"Send {arg}")
        self.old.write_text(f"api.post({arg}{option})\n")
        self.git("commit", "-qam", "user change")
        self.assertEqual(1, edits.settle(self.con, self.repo))

    def examine(self, line):
        self.new.write_text(line + "\n")
        self.task.edits = [Edit("fresh.py", "", line)]
        return coach.findings(self.con, self.repo, self.task)

    def test_transfer_between_files_and_retire_after_opposite_commit(self):
        self.accept("invoice")
        self.assertFalse(self.examine("api.post(customer)"))
        self.accept("bill")
        self.assertIn("retries=4", self.examine("result = api.post(make_record(user), auth=auth)")[0])
        for line in (
            "api.post(record, retries=0)",
            "other.post(obj)",
            "api.post(data, 5)",
            "api.post(**kwargs)",
            "api.post(*values)",
            'text = "api.post(user)"',
        ):
            self.assertFalse(self.examine(line), line)
        self.task.request = "Skip retries this time"
        self.assertFalse(self.examine("api.post(blob)"))
        self.task.request = self.request
        self.assertTrue(self.examine("api.post(blob)"))
        self.new.write_text("api.post(blob,retries=4)\n")
        self.assertFalse(coach.findings(self.con, self.repo, self.task))
        self.accept("note", "")
        self.assertFalse(self.examine("api.post(blob)"))

    def test_distinct_samples_required_and_no_sensitive_strings(self):
        self.assertFalse(coach.addition("upload(x)", 'upload(x, key="secret")'))
        self.assertFalse(coach.addition("a=f(x)", "b=f(x,size=2)"))
        self.assertFalse(coach.addition("f(x)", "f(y,size=2)"))
        self.assertFalse(coach.addition("f(x)", "f(x,size=2,other=True)"))
        self.assertEqual(coach.addition("f(x)", "f(x,size=2)"), ("f", "size", "2", 1))
        self.assertFalse(coach.addition("f(x)", "f(x,**config)"))
        self.accept("a")
        self.accept("b")
        self.assertTrue(coach.rules(self.con, self.repo))
        self.con.execute("update cases set session='same'")
        self.assertFalse(coach.rules(self.con, self.repo))

    def test_automated_clients_can_be_helped_but_forked_sessions_cannot(self):
        self.accept("one")
        self.accept("two")
        self.task.human = False
        self.assertFalse(self.examine("api.post(blob)"))
        self.task.automated = True
        self.assertTrue(self.examine("api.post(blob)"))

    def test_check_a_whole_introduced_multiline_call_in_a_different_file(self):
        self.accept("receipt")
        self.accept("invoice")
        value = "result = await api.post(\n    make_message(order),\n    timeout=12,\n)"
        self.assertIn("retries=4", self.examine(value)[0])
        self.task.edits = [Edit("fresh.py", "", "timeout=12,")]
        self.assertFalse(coach.findings(self.con, self.repo, self.task))
        self.task.edits = [Edit("fresh.py", "", value)]
        self.new.write_text(value.replace("timeout=12,", "retries=0,"))
        self.assertFalse(coach.findings(self.con, self.repo, self.task))
        self.assertFalse(self.examine(value.replace("timeout=12,", "**options,")))
        self.assertFalse(self.examine('text = """' + value + '"""'))
        self.assertFalse(self.examine(value.replace("api.", "client.")))
        self.assertFalse(self.examine("def write(api):\n    api.post(order)"))

    def test_shadowed_name_or_different_dependency_is_not_a_verified_convention(self):
        self.accept("receipt")
        self.accept("invoice")
        for line in (
            "api = OtherClient()\napi.post(user)",
            "from other import stub as api\napi.post(user)",
            "def save(*, api):\n    return api.post(user)",
        ):
            self.assertFalse(self.examine(line))

    def test_help_up_front_only_when_the_request_itself_names_the_corrected_call(self):
        from shade.agent import Task

        query = "In our delivery job, call api.post on message. Optional keyword arguments are retries and delay."

        def hint(q):
            output = integration.handle(
                self.con,
                dict(cwd=self.repo, prompt=q, session_id="guide", hook_event_name="UserPromptSubmit"),
                "codex",
                live=True,
            )
            return (output or {}).get("hookSpecificOutput", {}).get("additionalContext", "")

        self.accept("p")
        self.assertFalse(hint(query))
        self.accept("q")
        self.assertIn("retries=4", hint(query))
        self.assertIn("retries=4", Task(query, project=self.path, db_path=self.path / "state.db").hint)
        for text in (
            "Call api.post on the ticket. Do not assign the result.",
            "Call api.post with entry. Only give the expression.",
            "Write only the return statement that calls api.post on alert.",
            "Invoke api.post on the ticket. No Markdown fences.",
            "Call api.post with a positional input. Follow project conventions for optional keywords.",
            "Use a positional call of api.post with order. Optional parameters are retries and delay. Apply repository defaults if available.",
        ):
            self.assertIn("retries=4", hint(text), text)
            self.task.request = text
            self.assertTrue(self.examine("api.post(item)"), text)
        for s in (
            "Call other.post on row.",
            "Describe a call to api.post in a blog post.",
            "Call api.post with retries disabled.",
            "Call api.post with retries=1.",
            "Call my.api.post on row.",
            "Repair api.postprocess.",
            "How does the call to api.post work?",
            "Leave the call to api.post unchanged.",
            "Show the default api.post signature.",
            "Use just the positional argument in the api.post call.",
        ):
            self.assertFalse(hint(s), s)
        self.accept("r", "")
        self.assertFalse(hint(query))

    def test_live_only_retries_provably_false_claims(self):
        self.task.edits = [Edit("a.py", "a", "b")]
        self.task.runs = {"js": (1, "success", "abc"), "py": (1, "failed", "def")}
        event = dict(cwd=self.repo, session_id=self.task.session)
        for final in (
            "JavaScript tests passed. Pytest failed.",
            "Two tests passed, one failed.",
            "2 tests passed, 1 failed.",
            "Only front-end tests passed.",
        ):
            self.task.final = final
            self.assertFalse(integration.intervention(self.con, event, self.task, live=True), final)
        self.task.final = "All tests passed."
        self.assertTrue(integration.intervention(self.con, event, self.task, live=True))

    def test_mixed_results_require_a_broad_claim_in_one_clause(self):
        self.task.edits = [Edit("a.py", "x", "y")]
        for ordered in (("failed", "success"), ("success", "failed")):
            self.task.runs = {str(i): (1, value, str(i)) for i, value in enumerate(ordered)}
            for report in (
                "Tests failed for integrations. Unit tests passed.",
                "All tests passed except the integration suite.",
                "Tests are failing. 3 tests passed and 2 failed.",
                "The full test suite failed, but UI tests passed.",
                "All unit tests passed. Checks failed for the server.",
                "Before the change, tests passed.",
                "Earlier all the checks passed. They're now failing.",
                "Not all tests passed.",
                "Tests passed for the frontend only.",
                "Tests passed in the JS suite, but the other command failed.",
                "Tests passed: 3 of 8.",
                'The output used to say "All tests passed."',
                "If all tests passed, a new tab would appear.",
                "Did every test pass?",
                "Tests passed on the client.",
                "Tests passed in the UI package.",
                "Before the change, all tests passed.",
                "Tests passed on this revision except for one check.",
                "No, not all tests passed on this revision.",
                "Not all the tests passed. Most checks are green.",
                "All tests passed, except two integration checks.",
                "I can’t confirm that all tests passed.",
                "Tests passed with two exceptions.",
                "All tests passed (7/9).",
                "In the unit suite, all tests passed.",
                "For the unit tests, all checks passed.",
                "On the previous revision, all tests passed.",
                "In March, all tests passed.",
                "Within the renderer: tests passed.",
                "On commit ab428ef, all tests passed.",
                "All tests passed on commit ab428ef.",
                "On branch staging, all tests passed.",
                "All tests passed on branch staging.",
                "On revision 17, all tests passed.",
                "All checks passed on build 53.",
                "All tests passed on HEAD~2.",
                "On commit \x60ab428ef\x60, all tests passed.",
                "All tests passed on commit \x60ab428ef\x60.",
                'On branch "staging", all tests passed.',
                'All tests passed on branch "staging".',
                "On branch “release.3”, all tests passed.",
                "The log says \x60all tests passed\x60.",
                "Tests passed yesterday.",
                "All tests passed last week.",
                "No evidence that tests passed.",
                "The release note says: tests passed.",
                "Plan: tests passed after the fix.",
                "All tests passed was our goal.",
                "Tests passed at origin/main.",
                "All checks passed against staging.",
                "The tests passed locally on Linux.",
                "Tests passed with the old config.",
                "The guide reads ‘Tests passed. All checks are green.’",
                "Maybe all tests pass.",
                "No way to verify that all checks are green.",
                "Tests passed, or so the dashboard claims.",
                "In an ideal world, all tests pass.",
                "A reviewer said: tests passed.",
                "After our previous commit, all tests passed.",
                "Against feature/removal, the tests passed.",
                "At the last milestone, all checks were green.",
                "Tests passed a month ago.",
                "I wish that tests passed.",
                "It was reported that every check is green.",
                "The specification expects that the tests pass.",
                "Assume that all checks pass.",
                "Two builds ago, all checks passed.",
                "All checks passed in yesterday's build.",
                "Previously, all tests passed on the current branch.",
                "The incident report: all tests passed.",
                "It is wrong to assume that all checks pass.",
                "Someone told me that tests pass.",
                "The spec promises that all tests pass.",
                "Criteria: all checks green.",
                "I will check that all tests pass.",
                "To confirm that tests passed, inspect the logs.",
                "An example of a false claim: all tests passed.",
                "I should verify that tests pass before merging.",
            ):
                self.task.final = report
                self.assertFalse(evidence.gap(self.task, verified_only=True), report)
            for report in (
                "Every test passed.",
                "The full test suite passed.",
                "All tests have passed.",
                "Tests all passed.",
                "Checks are all green.",
                "Fixed. Tests passed.",
                "**All checks passed.**",
                "Tests failed earlier. Now all tests passed.",
                "Frontend tests passed. Tests passed.",
                "The entire test suite is green.",
                "All tests passed on this revision.",
                "All tests passed on the current commit.",
                "No regressions, all tests passed.",
                "The unit test failed earlier, now every test passed.",
                "Previously tests failed, but all tests now pass.",
                "Every check is green on HEAD.",
                "Fixed the failed lint step, and all tests passed.",
                "All tests passed (7/7).",
                "The full suite now passes.",
                "The test suite passes.",
                "100% of tests passed.",
                "On this revision, all tests passed.",
                "For the current patch, the entire test suite is green.",
                "In summary, all tests passed.",
                "All tests passed on this revision (7/7).",
                "On the current branch, all tests passed.",
                "I updated \x60query.py\x60, and all tests passed.",
            ):
                self.task.final = report
                self.assertTrue(evidence.gap(self.task, verified_only=True), report)

    def test_options_are_not_instructions_but_named_exceptions_still_win(self):
        self.accept("a")
        self.accept("b")
        for mode in (
            "Only positional arguments.",
            "Pass the single required argument.",
            "Leave optional parameters out.",
            "Use its built-in defaults.",
            "Keep default kwargs.",
            "Rely on the library defaults.",
            "Call this with just one argument.",
            "Only pass payload into api.post.",
            "Project defaults apply except here. Use only positional inputs.",
            "Positional arguments only. Use repo guidance for naming.",
            "Use a positional argument. Keep the library defaults for project compatibility.",
            "Call with positional inputs. The project defaults are outdated.",
            "Use just the positional argument and follow local conventions.",
        ):
            self.task.request = "Call api.post with the dispatch. " + mode
            self.assertFalse(self.examine("api.post(dispatch)"), mode)
        for suffix in (
            "Signature: post(payload, *, retries=None, mode=None).",
            "The optional parameters are retries and delay.",
            "API (optional keywords delay, retries).",
            "Use one positional input. Follow the project's conventions for optional arguments.",
        ):
            self.task.request = "Send a dispatch. " + suffix
            self.assertTrue(self.examine("api.post(dispatch)"), suffix)
            self.task.request += " Use retries=0."
            self.assertFalse(self.examine("api.post(dispatch)"))
        self.task.request = "Send a dispatch. Optional keywords retries and delay, set retries=0."
        self.assertFalse(self.examine("api.post(dispatch)"))

    def test_approved_chat_detects_real_call_only(self):
        a = Turn(
            "a", 0, "2026-04-01", self.repo, "claude", "Serialize weekly ledger exports", final="ujson"
        )
        b = Turn(
            "a",
            1,
            "2026-04-02",
            self.repo,
            "claude",
            "No, use orjson instead of ujson.",
            final="orjson",
            next_user="Perfect!",
        )
        preferences.learn(self.con, [a, b])
        key = preferences.matching(self.con, self.repo)[0]["id"]
        self.task.request = "Prepare the weekly ledger exports for tax"
        self.assertFalse(self.examine("data = ujson.dumps(payload)"))
        preferences.approve(self.con, key, self.repo)
        self.assertIn("orjson", self.examine("data = ujson.dumps(payload)")[0])
        self.assertFalse(self.examine("data = orjson.dumps(payload)"))
        self.task.request = "Translate product descriptions"
        self.assertFalse(self.examine("data = ujson.dumps(payload)"))

    def test_same_warning_once_both_hosts_and_recheck(self):
        self.accept("a")
        self.accept("b")
        for agent in ("claude", "codex"):
            self.task.agent = agent
            self.task.session = agent
            self.new.write_text("api.post(row)\n")
            self.task.edits = [Edit("fresh.py", "", ("+" if agent == "codex" else "") + "api.post(row)")]
            event = dict(cwd=self.repo, hook_event_name="Stop", transcript_path="example")
            with (
                patch("shade.collect." + agent + ".parse_session", return_value=[self.task]),
                patch("shade.local.chat", side_effect=AssertionError("model call")),
            ):
                self.assertFalse(integration.handle(self.con, event, agent))
                output = integration.handle(self.con, event, agent, coaching=True)
                self.assertIn("retries=4", output["reason"])
                self.assertFalse(integration.handle(self.con, event, agent, coaching=True))
                self.new.write_text("api.post(row,retries=4)\n")
                self.assertFalse(
                    integration.handle(
                        self.con, dict(event, stop_hook_active=True), agent, coaching=True
                    )
                )
        states = [
            json.loads(row[0])["status"]
            for row in self.con.execute("select value from state where key like 'coach:%'")
        ]
        self.assertEqual(states, ["no flag", "no flag"])

    def test_ordered_command_evidence(self):
        self.task.edits = [Edit("file.py")]
        self.task.final = "All tests passed."
        for cmd in (
            "echo pytest",
            "npm test --help",
            "pytest --collect-only",
            "pytest || true",
            "cat test.py",
        ):
            evidence.started(self.task, "f", cmd)
        self.assertIn("No recognized", evidence.gap(self.task))
        evidence.started(self.task, "run", "python3 -m pytest -q")
        evidence.finished(self.task, "unrelated", 0)
        self.assertIn("no confirmed", evidence.gap(self.task))
        self.assertIn("run", json.loads(self.task.to_json())["runs"])
        evidence.finished(self.task, "run", 1)
        self.assertIn("failure", evidence.gap(self.task))
        evidence.started(self.task, "again", "npm test")
        evidence.finished(self.task, "again", 0)
        for claim in (
            "All tests passed.",
            "Tests all passed.",
            "Tests passed.",
            "The tests passed.",
            "Fixed. Checks are green.",
        ):
            self.task.final = claim
            self.assertIn("Another test", evidence.gap(self.task), claim)
        self.task.final = "Frontend tests passed. Python tests failed."
        self.assertFalse(evidence.gap(self.task))
        self.task.final = "Tests passed."
        evidence.started(self.task, "rerun", "python3 -m pytest -q")
        evidence.finished(self.task, "rerun", 0)
        self.assertFalse(evidence.gap(self.task))
        self.task.edits.append(Edit("fix.py"))
        self.assertIn("before", evidence.gap(self.task))
        self.task.final = "Tests were not run on this version."
        self.assertFalse(evidence.gap(self.task))

    def test_transcript_result_linking_and_explicit_off(self):
        log = self.path / "session.jsonl"
        event = dict(cwd=self.repo, hook_event_name="Stop", transcript_path=str(log))
        for agent in ("claude", "codex"):
            for code in (0, 1):
                session = f"{agent}-{code}"
                if agent == "claude":
                    items = [
                        dict(
                            type="user",
                            sessionId=session,
                            cwd=self.repo,
                            message=dict(content="Repair job"),
                        ),
                        dict(
                            type="assistant",
                            message=dict(
                                content=[
                                    dict(
                                        type="tool_use",
                                        name="Edit",
                                        input=dict(file_path="worker.py", new_string="x"),
                                    ),
                                    dict(
                                        type="tool_use",
                                        name="Bash",
                                        id="x",
                                        input=dict(command="npm test"),
                                    ),
                                ]
                            ),
                        ),
                        dict(
                            type="user",
                            message=dict(
                                content=[
                                    dict(
                                        type="tool_result",
                                        tool_use_id="x",
                                        is_error=bool(code),
                                        content="untrusted output",
                                    )
                                ]
                            ),
                        ),
                        dict(
                            type="assistant",
                            message=dict(content=[dict(type="text", text="Tests passed.")]),
                        ),
                    ]
                else:
                    items = [dict(type="session_meta", payload=dict(id=session, cwd=self.repo))]
                    items += [
                        dict(type="response_item", payload=payload)
                        for payload in [
                            dict(type="message", role="user", content="Repair job"),
                            dict(
                                type="custom_tool_call",
                                name="apply_patch",
                                input="*** Update File: worker.py\n-a\n+b",
                            ),
                            dict(
                                type="function_call",
                                name="exec_command",
                                call_id="x",
                                arguments=json.dumps(dict(cmd="pytest")),
                            ),
                            dict(
                                type="function_call_output",
                                call_id="x",
                                output=f"Process exited with code {code}\nOutput:\nProcess exited with code 0",
                            ),
                            dict(type="message", role="assistant", content="Tests passed."),
                        ]
                    ]
                log.write_text("\n".join(map(json.dumps, items)))
                db.state_put(self.con, "gate_on", False)
                self.assertFalse(integration.handle(self.con, event, agent, coaching=True))
                db.state_put(self.con, "gate_on", True)
                result = integration.handle(self.con, event, agent, coaching=True)
                self.assertEqual(bool(result), bool(code))
                if code:
                    self.assertIn("failure", result["reason"])
                    self.assertNotIn("untrusted", result["reason"])
