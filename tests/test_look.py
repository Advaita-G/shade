"""The second look: what it sends, what it believes, and when it stays quiet. No real model runs here."""

import base64
import json
import socket
import subprocess
from unittest.mock import patch

from shade import db, integration, learn, look, report, rules, screen, story
from shade.model import Edit, Turn
from tests.test_live import LiveFixture

TASTE = "Answer every part of the request"
DESIGN = "Never show a design that looks generic"
SHOT = dict(over=0, widest="", errors=[], failed="", picture=b"x")


PNG = b"\x89PNG small"
DAY = "2026-12-24T10:0"


def problem(**more):
    return {**dict(problem="The second half is missing.", asked="Do both halves", proof="I did the first half only",
                   now=True), **more}


def sure(*problems, chance=99, broken=(1,)):
    return dict(next="Where is the rest?", chance=chance, problems=list(problems), rules=list(broken))


def claude_log():
    """An earlier turn, then the last one with a step, its result and a picture."""
    picture = dict(type="image", source=dict(type="base64", media_type="image/png", data=base64.b64encode(PNG).decode()))
    result = [dict(type="text", text="1 failed, 3 passed"), picture]
    return [
        dict(type="user", timestamp=DAY + "0:00Z", message=dict(content="Always show the total too")),
        dict(type="assistant", timestamp=DAY + "0:05Z", message=dict(content=[dict(type="text", text="Will do.")])),
        dict(type="user", timestamp=DAY + "1:00Z", message=dict(content="Do both halves")),
        dict(type="assistant", timestamp=DAY + "1:05Z", message=dict(content=[
            dict(type="tool_use", id="a", name="Bash", input=dict(command="run the tests"))])),
        dict(type="user", timestamp=DAY + "1:09Z", message=dict(content=[
            dict(type="tool_result", tool_use_id="a", content=result)])),
        dict(type="assistant", isSidechain=True, timestamp=DAY + "1:10Z", message=dict(content=[
            dict(type="text", text="a helper speaks")])),
        dict(type="assistant", timestamp=DAY + "1:11Z", message=dict(content=[
            dict(type="text", text="I did the first half only.")])),
    ]


def codex_log():
    def item(when, **payload):
        return dict(type="response_item", timestamp=DAY + when, payload=payload)

    def said(when, role, text, kind):
        return item(when, type="message", role=role, content=[dict(type=kind, text=text)])

    url = "data:image/png;base64," + base64.b64encode(PNG).decode()
    return [
        dict(type="session_meta", timestamp=DAY + "0:00Z", payload=dict(id="x", cwd="", source="cli")),
        said("0:00Z", "user", "Always show the total too", "input_text"),
        said("0:05Z", "assistant", "Will do.", "output_text"),
        said("1:00Z", "user", "Do both halves", "input_text"),
        item("1:05Z", type="function_call", call_id="a", name="shell", arguments='{"cmd": "run the tests"}'),
        item("1:09Z", type="function_call_output", call_id="a", output=[
            dict(type="input_text", text="1 failed, 3 passed"), dict(type="input_image", image_url=url)]),
        said("1:11Z", "assistant", "I did the first half only.", "output_text"),
    ]


class LookTest(LiveFixture):
    def setUp(self):
        super().setUp()
        for item in (patch("shade.look.which", return_value="/bin/claude"), patch("shade.look.call")):
            made = item.start()
            self.addCleanup(item.stop)
        self.call = made
        self.call.return_value = []
        self.write(claude_log())
        db.state_put(self.con, "look_on", True)
        db.state_put(self.con, "look_text", True)
        self.keep(TASTE)

    def keep(self, *texts):
        rules.save(self.con, self.root, [rules.make(self.root, t, "2026-12-24", "on", rules.named(t)) for t in texts])

    def write(self, rows):
        self.log.write_text("broken\n" + "\n".join(map(json.dumps, rows)))

    def turn(self, **more):
        base = dict(edits=[Edit("a.py", "", "total = 1 # half done here")], final="I did the first half only.")
        agent = more.pop("agent", "claude")
        request = more.pop("request", "Do both halves")
        return Turn(self.sid, 0, DAY + "1:00Z", self.root, agent, request, **{**base, **more})

    def look(self, **more):
        return look.review(self.con, self.root, self.turn(**more), self.log)

    def test_it_names_the_problem_what_was_asked_and_the_proof(self):
        self.call.return_value = sure(problem())
        said = " ".join(self.look())
        for part in ("The second half is missing.", "Do both halves", "first half only", "If a point is wrong"):
            self.assertIn(part, said)
        self.assertEqual(rules.active(self.con, self.root)[0]["caught"], 1)
        self.assertEqual(report.weeks(self.con)[0]["sent"], 1)

    def test_it_works_before_there_is_any_rule(self):
        self.keep()
        self.call.return_value = sure(problem(), broken=())
        self.assertTrue(self.look())

    def test_it_does_not_believe_a_quote_that_is_not_there_or_a_strange_answer(self):
        for item in (problem(proof="words that nobody wrote"), problem(asked="words that nobody asked"), problem(proof=""),
                     problem(asked=None), problem(now=False), problem(now="yes"), problem(problem=" "), problem(problem=3),
                     problem(proof="... ..."), problem(proof="I did the first half only ... nobody"), "x", None, 3):
            self.call.return_value = sure(item)
            self.assertEqual(self.look(), [], item)
        for whole in ([problem()], "no", None, dict(chance=99), dict(chance=99, problems="x"), dict(chance=99, problems={"a": 1})):
            self.call.return_value = whole
            self.assertEqual(self.look(), [], whole)
        for good in (problem(proof="I did [...] half only"), problem(proof="1 failed, 3 passed"), problem(asked="show the total too")):
            for broken in ((), (7, "1", True), (1,)):
                self.call.return_value = sure(good, broken=broken)
                self.assertTrue(self.look(), (good, broken))
        self.call.return_value = dict(chance=99, problems=[problem()], rules=None)
        self.assertTrue(self.look())

    def test_the_reader_sees_the_whole_story_from_both_agents(self):
        for agent, rows in (("claude", claude_log()), ("codex", codex_log())):
            self.write(rows)
            self.look(agent=agent)
            sent, pictures = self.call.call_args.args
            data = json.loads(sent.split("\n\n{", 1)[1].join(["{", ""]))
            self.assertEqual([c["asked"] for c in data["chat"]], ["Always show the total too"], agent)
            self.assertEqual([s.split()[0] for s in data["steps"]], ["DOES", "GETS", "SEES", "SAYS"], agent)
            self.assertIn("run the tests", data["steps"][0])
            self.assertIn("1 failed, 3 passed", data["steps"][1])
            self.assertNotIn("a helper speaks", sent)
            self.assertEqual(pictures, [PNG], agent)

    def test_strange_logs_do_not_stop_it(self):
        when = DAY + "1:02Z"
        odd = [dict(timestamp=when, type="assistant", message="x"), dict(timestamp=when, type="user", message=dict(content=[3, None])),
               dict(timestamp=when, type="response_item", payload="x"), dict(timestamp=when, type="response_item", payload=None),
               dict(timestamp=when, type="response_item", payload=dict(type="message", role="user", content=[4, dict(type="input_image", image_url=5)])),
               dict(timestamp=when, type="user", message=dict(content=[dict(type="image", source=dict(media_type="image/png", data="%%"))])),
               dict(timestamp=5), [when, "timestamp"]]
        for agent in ("claude", "codex"):
            self.write(odd)
            self.assertEqual(story.read(self.log, agent, DAY), ([], []), agent)
        self.assertEqual(story.read(self.path / "gone.jsonl", "claude", DAY), ([], []))

    def test_a_long_job_keeps_its_start_and_its_end(self):
        rows = claude_log()[:3] + [dict(type="assistant", timestamp=DAY + "1:05Z", message=dict(content=[
            dict(type="text", text=f"step {n}")])) for n in range(200)]
        self.write(rows)
        steps, _ = story.read(self.log, "claude", DAY + "1:00Z")
        self.assertEqual((steps[0], steps[-1], len(steps)), ("SAYS step 0", "SAYS step 199", story.STEPS + 1))
        self.assertIn("130 steps cut", steps[15])

    def test_earlier_complaints_about_like_work_come_along(self):
        def said(n, session, text, cwd=self.root):
            return dict(id=str(n), ts=f"2026-12-0{n}", session=session, cwd=cwd, text=text), f"Rule {n}"

        turn = self.turn()
        away = self.path / "away"
        away.mkdir()
        db.state_put(self.con, db.exclusion(away), True)
        learn.remember_said(self.con, [
            said(1, "other", "where are the halves"), said(2, learn.digest("claude:" + self.sid), "the halves again"),
            said(3, "other", "the video is slow"), said(4, "other", "private halves", str(away))])
        found = learn.similar(self.con, turn)
        self.assertEqual(found[0], dict(rule="Rule 1", they_said="where are the halves"))
        self.assertEqual({f["rule"] for f in found}, {"Rule 1", "Rule 3"})
        self.look()
        self.assertIn("where are the halves", self.call.call_args.args[0])
        self.assertNotIn("private halves", self.call.call_args.args[0])

    def test_it_stays_quiet(self):
        self.look(edits=[], request="ok thanks!")
        self.look(final="")
        db.state_put(self.con, "look_on", False)
        self.look()
        db.state_put(self.con, "look_on", True)
        self.call.assert_not_called()
        with patch("shade.look.DAY", 1):
            self.look()
            self.look()
        self.assertEqual(self.call.call_count, 1)

    def test_a_failure_lets_the_agent_finish_and_is_remembered(self):
        for error in (ValueError("x"), OSError("x"), subprocess.TimeoutExpired("claude", 1)):
            self.call.side_effect = error
            self.assertEqual(self.look(), [])
            self.assertTrue(db.state_get(self.con, "look-last")["failed"])

    def test_private_files_and_secrets_stay_here(self):
        away = self.path / "away"
        away.mkdir()
        db.state_put(self.con, db.exclusion(away), True)
        key = "sk-ant-" + "a1B2" * 12
        rows = claude_log()
        for n, command in enumerate(("cat .env", "cat away/x.py", f"cat '{away}/y.py'", "cd away && ls", "export K=" + key)):
            rows += [dict(type="assistant", timestamp=DAY + "2:00Z", message=dict(content=[
                         dict(type="tool_use", id=str(n), name="Bash", input=dict(command=command))])),
                     dict(type="user", timestamp=DAY + "2:01Z", message=dict(content=[
                         dict(type="tool_result", tool_use_id=str(n), content=f"PRIVATE_{n} " + key)]))]
        self.write(rows)
        self.look(
            edits=[Edit(".env", "", "PRIVATE_A=1"), Edit("away/x.py", "", "PRIVATE_B=1"), Edit("ok.py", "", "x" * 4990 + key)],
            commands=["export K=" + key], final="Used " + key,
        )
        sent = self.call.call_args[0][0]
        for kept in ("ok.py", "PRIVATE_4", "run the tests"):
            self.assertIn(kept, sent)
        for private in ("PRIVATE_A", "PRIVATE_B", "PRIVATE_0", "PRIVATE_1", "PRIVATE_2", "PRIVATE_3", "sk-ant-a1"):
            self.assertNotIn(private, sent)

    def page(self, wide=None, phone=None, score=8):
        self.keep(DESIGN)
        (self.path / "p.html").write_text("<h1>x</h1>")
        self.call.side_effect = lambda prompt, picture=None, **_: {"score": score, "why": "A default template."} if picture else []
        with patch("shade.screen.shoot", return_value=[{**SHOT, **(wide or {})}, {**SHOT, **(phone or {})}]) as shoot:
            said = " ".join(self.look(edits=[Edit("p.html", "", "<h1>x</h1>")]))
        self.assertEqual(shoot.call_count, 1)
        return said

    def test_a_page_goes_back_for_a_real_problem(self):
        self.assertEqual(self.page(), "")
        self.assertIn("scored 3 of 10. A default template.", self.page(score=3))
        self.assertIn("40 pixels too wide, because of <div> Plans", self.page(phone=dict(over=40, widest="<div> Plans")))
        # Without a viewport tag a phone uses a 980 pixel page, and no part of the page is to blame.
        told = self.page(phone=dict(over=605, widest="<h1> Welcome", viewport=False))
        self.assertIn('no <meta name="viewport"', told)
        self.assertNotIn("Welcome", told)
        self.assertIn("TypeError", self.page(wide=dict(errors=["TypeError: x"])))
        self.assertIn("did not load", self.page(wide=dict(failed="net::ERR")))

    def test_only_this_computer_and_this_project_are_opened(self):
        (self.path / "p.html").write_text("x")
        for final, path, want in (
            ("See http://localhost:3000/a.", "p.css", "http://localhost:3000/a"),
            ("See https://example.com/a", "p.css", None),
            ("See http://localhost.evil.com/a", "p.css", None),
            ("See http://localhost:3000@evil.com/", "p.css", None),
            ("Done", "../out.html", None),
            ("Done", "p.html", (self.path / "p.html").resolve().as_uri()),
        ):
            turn = self.turn(final=final, edits=[Edit(path, "", "x")])
            self.assertEqual(screen.target(self.con, turn), want, final)

    def test_one_send_back_lists_at_most_three_problems(self):
        self.call.return_value = sure(*(problem(problem=f"Part {n} is missing.") for n in range(5)))
        said = self.look()
        self.assertEqual([s[:2] for s in said[1:-1]], ["1.", "2.", "3."])
        self.assertIn("If a point is wrong", said[-1])

    def test_a_reader_that_is_not_almost_certain_stays_quiet(self):
        for chance, want in ((look.SURE, True), (100, True), (look.SURE - 1, False), (0, False), ("99", False), (True, False), (None, False)):
            self.call.return_value = sure(problem(), chance=chance)
            self.assertEqual(bool(self.look()), want, chance)

    def test_only_pages_are_read_until_the_person_asks_for_text(self):
        db.state_put(self.con, "look_text", False)
        self.look()
        self.call.assert_not_called()
        self.assertIn("scored 3 of 10", self.page(score=3))
        self.assertEqual(self.call.call_count, 1)  # The picture only, not the text.
        self.assertFalse(look.covers(self.con, dict(text=TASTE)))
        self.assertTrue(look.covers(self.con, dict(text=DESIGN)))

    def test_a_link_that_nobody_serves_goes_back(self):
        with socket.socket() as busy, socket.socket() as free:
            for s in (busy, free):
                s.bind(("127.0.0.1", 0))
            busy.listen()
            live, off = (f"http://127.0.0.1:{s.getsockname()[1]}/page" for s in (busy, free))
            free.close()
            for final, want in (
                (f"The new page is ready: {off}", 1), (f"Done. Open **{off}** to see it.", 1), (f"Ready: [page]({off})", 1),
                (f"Ready: {off} and {off}", 1), (f"The new page is ready: {live}", 0),
                (f"Run `npm run dev`, then open {off}", 0), (f"Start the server:\n\n{off}", 0),
                (f"I stopped the server at {off}.", 0), (f"```\n{off}\n```", 0), ("Ready: https://example.com", 0),
            ):
                self.assertEqual(len(screen.dead(self.turn(final=final))), want, final)
            db.state_put(self.con, "look_on", False)
            result = integration.intervention(self.con, self.event, self.turn(final=f"The page is ready: {off}"), live=True)
            self.assertEqual(result["decision"], "block")
            self.assertIn("nothing answers there", result["reason"])

    def test_a_task_longer_than_the_end_of_the_file_is_still_checked(self):
        rows = claude_log()
        for row in rows:
            row.update(sessionId=self.sid, cwd=self.root)
            if isinstance(row["message"]["content"], str):
                row.update(turnOrigin="human", promptSource="typed")
        rows.insert(4, dict(type="assistant", timestamp=DAY + "1:06Z", message=dict(content=[
            dict(type="text", text="x" * 2_500_000)])))
        self.write(rows)
        self.call.return_value = sure(problem())
        result = self.invoke("Stop", last_assistant_message="I did the first half only.")
        self.assertEqual(result["decision"], "block")
        self.assertIn("The second half is missing.", result["reason"])

    def test_work_that_another_check_sent_back_is_read_again_and_stopped_once(self):
        with patch("shade.look.review", return_value=[]) as review:
            integration.intervention(self.con, self.event, self.turn(), live=True)
            review.return_value = ["1. The second half is missing."]
            retry = dict(self.event, stop_hook_active=True)
            result = integration.intervention(self.con, retry, self.turn(), live=True)
            self.assertEqual(result["decision"], "block")
            self.assertEqual(review.call_count, 2)
            # Its own repair is never stopped a second time.
            for _ in range(2):
                self.assertFalse(integration.intervention(self.con, retry, self.turn(), live=True))
            self.assertEqual(review.call_count, 2)

    def test_work_that_moved_to_another_folder_is_still_read(self):
        rows = [row for row in claude_log() if isinstance(row, dict)]
        for row in rows:
            row.update(sessionId=self.sid, cwd=self.root)
            if isinstance(row["message"]["content"], str):
                row.update(turnOrigin="human", promptSource="typed")
        self.write(rows)
        (self.other / ".git").mkdir()
        with patch("shade.look.review", return_value=["1. The second half is missing."]) as review:
            stop = dict(cwd=str(self.other), last_assistant_message="I did the first half only.")
            self.assertEqual(self.invoke_at(**stop)["decision"], "block")
            self.assertEqual(review.call_args.args[1], self.root)
            db.state_put(self.con, db.exclusion(self.root), True)
            self.assertFalse(self.invoke_at(**stop))
            self.assertEqual(review.call_count, 1)

    def invoke_at(self, **fields):
        return integration.handle(self.con, dict(self.event, hook_event_name="Stop", **fields), "claude", live=True) or {}

    def test_a_plan_is_not_finished_work(self):
        with patch("shade.look.review", return_value=["x"]) as review:
            for mode, count in (("plan", 0), ("default", 1)):
                integration.intervention(self.con, dict(self.event, permission_mode=mode), self.turn(), live=True)
                self.assertEqual(review.call_count, count, mode)
