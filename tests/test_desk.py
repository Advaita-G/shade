"""The app outside of playbooks: agents, rules, page checks, settings and the guided start."""

import json
import re
import unittest
from unittest.mock import patch

from shade import app, connect, db, desk, doctor, look, reader, rules, update
from tests.test_playbooks import Playbooks as Base


class Desk(Base):
    def setUp(self):
        super().setUp()
        self.home = self.root / "home"
        for name in (".claude", ".codex"):
            (self.home / name).mkdir(parents=True)
        env = dict(HOME=str(self.home), CLAUDE_CONFIG_DIR=str(self.home / ".claude"), CODEX_HOME=str(self.home / ".codex"))
        for change in (patch.dict("os.environ", env), patch.object(desk, "TEMP", set()), patch.object(connect, "check_runtime")):
            change.start()
            self.addCleanup(change.stop)

    def do(self, act, **more):
        return app.do(self.con, dict(act=act, **more))

    def see(self):
        return json.loads(json.dumps(app.state(self.con)))

    def refuse(self, words, act, **more):
        with self.assertRaisesRegex(app.Refused, words):
            self.do(act, **more)

    def note(self, where, text, status="new"):
        made = rules.make(where, text, rules._stamp(), status, "")
        rules.save(self.con, where, rules.load(self.con, where) + [made])
        return made["id"]

    def test_a_first_visit_starts_with_the_guided_start_once(self):
        self.assertFalse(self.see()["welcomed"])
        self.do("set", welcomed=True)
        self.assertTrue(self.see()["welcomed"])

    def test_a_typed_rule_works_in_every_project_at_once(self):
        self.do("rule-add", text="  Keep   answers short ")
        [rule] = self.see()["rules"]
        self.assertEqual((rule["text"], rule["status"], rule["everywhere"]), ("Keep answers short", "on", True))
        self.assertIn("Keep answers short", [r["text"] for r in rules.active(self.con, str(self.root))])
        self.refuse("already have", "rule-add", text="Keep answers short")

    def test_a_rule_that_is_too_long_or_holds_a_secret_is_refused(self):
        for text in ("", "ab", "x" * 161):
            self.refuse("3 to 160", "rule-add", text=text)
        self.refuse("cannot hold", "rule-add", text="see https://example.com/x")
        name = self.note("*", "keep it short", "on")
        self.refuse("cannot hold", "rule", id=name, text="write to a@example.com")
        self.assertEqual(self.see()["rules"][0]["text"], "keep it short")

    def test_a_waiting_note_can_be_kept_dropped_changed_and_brought_back(self):
        repo = self.root / "shop"
        repo.mkdir()
        name = self.note(str(repo), "use blue buttons")
        self.assertEqual((self.see()["rules"][0]["status"], self.see()["rules"][0]["where"]), ("new", "shop"))
        for to in ("on", "off", "new"):
            self.do("rule", id=name, to=to)
            self.assertEqual(self.see()["rules"][0]["status"], to)
        self.do("rule", id=name, text="use green buttons")
        self.assertEqual(self.see()["rules"][0]["text"], "use green buttons")
        self.do("rule", id=self.see()["rules"][0]["id"], to="on", everywhere=True)
        self.assertTrue(any(r["everywhere"] and r["status"] == "on" for r in self.see()["rules"]))
        self.refuse("changed somewhere else", "rule", id="nothere", to="on")
        self.refuse("does not know", "rule", id=name, to="boom")

    def test_rules_of_a_missing_project_stay_out_of_the_list(self):
        self.note(str(self.root / "deleted"), "use blue buttons", "on")
        self.assertEqual(self.see()["rules"], [])

    def test_an_agent_can_be_connected_and_disconnected(self):
        path = self.home / ".claude" / "settings.json"
        path.write_text('{"theme": "dark"}')
        self.do("link", agent="claude", on=True)
        self.assertTrue(self.see()["hosts"][0]["on"])
        self.assertEqual(json.loads(path.read_text())["theme"], "dark")
        self.do("link", agent="claude", on=False)
        self.assertFalse(self.see()["hosts"][0]["on"])
        self.assertEqual(json.loads(path.read_text())["theme"], "dark")
        self.refuse("does not know", "link", agent="other", on=True)

    def test_a_settings_file_shade_cannot_read_is_left_alone(self):
        path = self.home / ".claude" / "settings.json"
        path.write_text("{broken")
        self.refuse("did not change", "link", agent="claude", on=True)
        self.assertEqual(path.read_text(), "{broken")

    def test_the_connection_test_says_what_is_wrong(self):
        self.refuse("not fully connected", "check", agent="claude")
        self.do("link", agent="claude", on=True)
        with patch.object(doctor, "runs", return_value=None):
            self.refuse("does not start", "check", agent="claude")
        with patch.object(doctor, "runs", return_value=80):
            self.assertEqual(self.do("check", agent="claude"), dict(ms=80))

    def test_page_checks_turn_on_with_a_reader_and_off_again(self):
        with patch.object(reader, "choose", return_value=None):
            self.refuse("needs Claude Code or Codex", "look", on=True)
        with patch.object(reader, "choose", side_effect=lambda name=None, *_: name or "claude"):
            self.do("look", on=True, agent="codex")
            self.assertTrue(look.on(self.con))
            self.assertEqual(self.see()["look"]["agent"], "codex")
            self.do("look", text=True)
            self.assertTrue(self.see()["look"]["text"])
            self.do("look", on=False)
        self.assertFalse(self.see()["look"]["on"])

    def test_every_setting_is_saved(self):
        self.do("set", hear=True, paused=True)
        self.assertEqual((db.state_get(self.con, "hear_on"), db.state_get(self.con, "gate_on")), (True, False))
        for name in ("off", "ask", "on"):
            self.do("set", updates=name)
            self.assertEqual(self.see()["settings"]["updates"], name)
        self.do("set", paused=False)
        self.assertFalse(self.see()["settings"]["paused"])

    def test_looking_for_an_update_says_what_it_found(self):
        with patch.object(update, "newest", return_value=dict(version="0.0.1")):
            self.assertEqual(self.do("newest"), dict(newest=True))
        with patch.object(update, "newest", return_value=dict(version="99.0.0")), patch.object(update, "start") as start:
            self.assertEqual(self.do("newest"), dict(version="99.0.0"))
            start.assert_called_once()
        with patch.object(update, "newest", side_effect=ValueError("No internet.")):
            self.refuse("No internet", "newest")

    def test_the_days_hold_counts_and_no_words(self):
        rows = self.see()["days"]
        self.assertEqual((len(rows), set(rows[0])), (desk.DAYS, {"day", *desk.COUNTS}))

    def test_every_button_on_the_page_has_an_action(self):
        code = (app.WEB / "app.js").read_text()
        used = set(re.findall(r'data-act="([a-z]+)"', code)) - {"undo"}
        body = code[code.index("const act = {"):]
        self.assertEqual({name for name in used if not re.search(rf"^  {name}: ", body, re.M)}, set())

    def test_a_downloaded_app_is_the_only_icon(self):
        whole = self.root / "Applications" / "Shade.app"
        with patch.object(app.sys, "platform", "darwin"), patch.object(app, "EVERYONE", str(whole)):
            app.bundle(whole, "exit 1\n", "download", [("extra.txt", b"x")])
            self.assertEqual((whole / "Contents/Resources/extra.txt").read_bytes(), b"x")
            before = (whole / "Contents/Resources/start.sh").read_text()
            self.assertEqual(app.icon(), whole)
            self.assertEqual((whole / "Contents/Resources/start.sh").read_text(), before)
            self.assertFalse((self.home / "Applications").exists())


# The shared setup only. Its own tests run in their file.
for name in [n for n in dir(Base) if n.startswith("test_")]:
    setattr(Desk, name, None)
del Base

if __name__ == "__main__":
    unittest.main()
