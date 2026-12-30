import hashlib
import io
import json
import os
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from shade import cli, db, integration, news, update

WHEEL = "shade_review-9.1.0-py3-none-any.whl"


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class UpdateTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.site = self.root / "site"
        self.site.mkdir()
        server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(self.site)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        env = patch.dict(os.environ, SHADE_BASE=f"http://127.0.0.1:{server.server_port}", HOME=str(self.root),
                         CODEX_HOME=str(self.root / ".codex"), CLAUDE_CONFIG_DIR=str(self.root / ".claude"))
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("SHADE_INNER", None)
        os.environ.pop("SHADE_UPDATES", None)
        self.path = self.root / "shade.db"
        self.con = db.connect(self.path)
        self.addCleanup(self.con.close)
        self.publish()

    def publish(self, version="9.1.0", body=b"a wheel", **other):
        (self.site / WHEEL).write_bytes(body)
        data = dict(version=version, wheel=WHEEL, sha256=hashlib.sha256(b"a wheel").hexdigest(), **other)
        (self.site / "version.json").write_text(json.dumps(data))
        (self.site / "github").mkdir(exist_ok=True)
        (self.site / "github" / "version.json").write_text(json.dumps(data))

    def event(self, kind, **more):
        return dict(session_id="s", cwd=str(self.root), hook_event_name=kind, **more)

    def say(self, prompt):
        return integration.handle(self.con, self.event("UserPromptSubmit", prompt=prompt), "claude", live=True)

    def shade(self, *args):
        with redirect_stdout(io.StringIO()) as out:
            cli.main(["--db", str(self.path), *args])
        return out.getvalue()

    def test_versions_compare_as_numbers(self):
        with patch.object(update, "VERSION", "0.9.0"):
            self.assertTrue(update.newer("0.10.0"))
            self.assertFalse(update.newer("0.9.0"))
            self.assertFalse(update.newer("0.8.9"))

    def test_a_strange_answer_from_the_site_is_refused(self):
        for bad in (dict(version="9.1.0; rm"), dict(wheel="../x.whl"), dict(sha256="0")):
            data = {**json.loads((self.site / "version.json").read_text()), **bad}
            (self.site / "version.json").write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                update.newest()
            self.publish()
        with patch.dict(os.environ, SHADE_BASE="http://example.com"), self.assertRaises(ValueError):
            update.newest()

    def test_the_daily_look_starts_once_a_day_and_never_when_off(self):
        with patch.object(update.subprocess, "Popen") as start:
            self.say("make a page")
            self.say("and a footer")
            self.assertEqual(start.call_count, 1)
            db.state_put(self.con, update.LOOKED, 0)
            self.shade("update", "off")
            self.say("and a header")
            self.assertEqual(start.call_count, 1)

    def test_the_person_is_told_once_and_answers_in_the_chat(self):
        update.look(self.con)
        told = update.notice(self.con)
        self.assertIn("Shade 9.1.0 is ready", told)
        self.assertIn("update shade", told)
        self.assertEqual(update.notice(self.con), "")
        with patch.object(update.subprocess, "Popen") as start:
            answer = self.say("Update Shade.")
        self.assertEqual(answer["decision"], "block")
        self.assertIn("9.1.0", answer["reason"])
        self.assertEqual(start.call_count, 1)
        self.assertEqual(start.call_args[0][0][-1], "install")

    def test_update_shade_goes_to_the_agent_when_nothing_is_new(self):
        with patch.object(update.subprocess, "Popen"):
            self.assertNotEqual((self.say("update shade") or {}).get("decision"), "block")

    def test_the_notice_comes_at_the_end_of_a_turn(self):
        update.look(self.con)
        log = self.root / "chat.jsonl"
        base = dict(sessionId="s", cwd=str(self.root), entrypoint="cli", userType="external", isSidechain=False)
        log.write_text("\n".join(json.dumps(x) for x in (
            dict(base, type="user", uuid="1", timestamp="2026-12-24T10:00:00.000Z", turnOrigin="human", promptSource="typed",
                 message=dict(role="user", content="What is a wheel?")),
            dict(base, type="assistant", uuid="2", timestamp="2026-12-24T10:00:05.000Z",
                 message=dict(role="assistant", content=[dict(type="text", text="A Python package file.")])),
        )) + "\n")
        got = integration.handle(self.con, self.event("Stop", transcript_path=str(log), stop_hook_active=False,
                                                      last_assistant_message="A Python package file."), "claude", live=True)
        self.assertIn("Shade 9.1.0 is ready", got["systemMessage"])

    def test_a_damaged_download_is_never_installed(self):
        self.publish(body=b"something else")
        with patch.object(update, "put_in") as put_in:
            with self.assertRaisesRegex(ValueError, "checksum"):
                update.install(self.con)
        put_in.assert_not_called()

    def test_an_older_or_equal_version_is_never_installed(self):
        for version in ("0.1.0", update.VERSION):
            with patch.object(update, "newest", return_value=dict(version=version)), patch.object(update, "confirm") as confirm:
                with self.assertRaises(ValueError):
                    update.install(self.con)
                confirm.assert_not_called()

    def test_install_backs_up_the_rules_first_and_reports_in_the_next_chat(self):
        db.state_put(self.con, "mine", "kept")
        with patch.object(update, "put_in", return_value="9.1.0") as put_in, patch.object(update, "reconnect", return_value=[]), \
                patch.object(update, "starts", return_value="9.1.0"):
            update.install(self.con)
        self.assertEqual(put_in.call_args[0][0].name, WHEEL)
        saved = db.connect(self.root / "backups" / "before-update.db")
        self.addCleanup(saved.close)
        self.assertEqual(db.state_get(saved, "mine"), "kept")
        with patch.object(update, "VERSION", "9.1.0"):
            told = update.notice(self.con)
            self.assertIn("Shade is now 9.1.0", told)
            self.assertIn("What is new:\n- ", told)
            self.assertEqual(update.notice(self.con), "")

    def test_a_failed_background_update_is_not_silent(self):
        self.publish(body=b"something else")
        update.background(self.path, "install")
        self.assertIn("did not update", update.notice(self.con))

    def test_it_updates_itself_after_the_turn_unless_told_to_ask(self):
        for action, runs in (("on", 1), ("ask", 0), ("off", 0)):
            update.look(self.con)
            with self.subTest(action), patch.object(update, "packaged", return_value=True), \
                    patch.object(update.subprocess, "Popen") as start:
                self.shade("update", action)
                db.state_put(self.con, update.TOLD, None)
                told = update.notice(self.con)
                self.assertEqual(start.call_count, runs)
                self.assertEqual("is ready" in told, not runs)
                self.assertEqual(update.notice(self.con), "")

    def test_the_website_alone_cannot_install_anything(self):
        (self.site / "github" / "version.json").write_text(json.dumps(dict(version="9.1.0", wheel=WHEEL, sha256="0" * 64)))
        with patch.object(update, "put_in") as put_in, self.assertRaisesRegex(ValueError, "GitHub"):
            update.install(self.con)
        put_in.assert_not_called()

    def test_a_version_that_does_not_start_replaces_nothing(self):
        with patch.object(update, "put_in") as put_in, self.assertRaisesRegex(ValueError, "does not start"):
            update.install(self.con)  # the test wheel is not a real one
        put_in.assert_not_called()

    def test_the_news_has_this_version_first_and_covers_skipped_ones(self):
        self.assertEqual(news.NEWS[0][0], update.VERSION)
        self.assertEqual(news.since(), list(news.NEWS[0][1]))
        self.assertGreater(len(news.since("0.11.0")), len(news.since()))
        self.assertLessEqual(len(news.since("0.1.0")), 6)
        self.assertIn(news.NEWS[0][1][0], self.shade("update", "news"))

    def test_the_old_version_leaves_the_news_for_the_new_one(self):
        db.state_put(self.con, update.RESULT, dict(version="9.1.0", restart=[], old="0.11.0"))
        self.assertEqual(update.notice(self.con), "")
        self.assertTrue(db.state_get(self.con, update.RESULT))

    def test_a_source_folder_is_not_overwritten(self):
        with self.assertRaisesRegex(ValueError, "git pull"):
            update.put_in(self.site / WHEEL)

    def test_the_command_says_when_it_is_current(self):
        with patch.object(update, "VERSION", "9.1.0"):
            self.assertIn("newest", self.shade("update"))


if __name__ == "__main__":
    unittest.main()
