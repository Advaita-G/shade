"""The app: who may talk to it, what each button changes, and the icon. No browser opens and no real model runs."""

import json
import os
import plistlib
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from unittest import skipUnless
from unittest.mock import patch

from shade import app, db, playbooks, reader
from tests.test_playbooks import KIND, ROWS, Playbooks as Base, answers

KEY = "right-key"


class App(Base):
    def setUp(self):
        super().setUp()
        self.path = str(self.root / "shade.db")
        away = patch.object(app, "EVERYONE", str(self.root / "none.app"))  # Not the real Mac folder.
        away.start()
        self.addCleanup(away.stop)
        self.server = app.server(self.path, KEY)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        find = patch.object(reader.shutil, "which", side_effect=lambda name, **_: "/bin/" + name)
        find.start()
        self.addCleanup(find.stop)

    def ask(self, route="/api/state", body=None, **headers):
        """The status and the answer."""
        headers = {"X-Shade-Key": KEY, **{k.replace("_", "-"): v for k, v in headers.items()}}
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(f"http://127.0.0.1:{self.server.server_port}{route}", data=data, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=5) as answer:
                raw = answer.read()
                return answer.status, json.loads(raw) if "json" in answer.headers["Content-Type"] else raw
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.loads(error.read())

    def do(self, act, **more):
        return self.ask("/api/do", dict(act=act, id="cold-emails", **more))

    def rules(self):
        return [p["do"] for p in playbooks.books(self.con)[0]["points"]]

    # Who may talk to it

    def test_only_the_opened_page_can_read_or_change_anything(self):
        self.study()
        for headers in (dict(X_Shade_Key="wrong"), dict(X_Shade_Key=""), dict(Host="evil.example"), dict(Host="localhost.evil.example:80")):
            self.assertEqual(self.ask(**headers)[0], 403, headers)
            self.assertEqual(self.ask("/api/do", dict(act="switch", id="cold-emails", on=False), **headers)[0], 403, headers)
        self.assertTrue(playbooks.books(self.con)[0]["on"])

    def test_it_listens_on_this_computer_only(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")

    def test_the_page_has_no_private_words_and_no_other_file_is_served(self):
        self.study()
        code, page = self.ask("/", X_Shade_Key="")
        self.assertEqual(code, 200)
        self.assertNotIn(b"Keep it under 90 words", page)
        for route in ("/shade.db", "/../app.py", "/app.json", "/%2e%2e/app.py", "/web/index.html"):
            self.assertIn(self.ask(route)[0], (403, 404), route)

    def test_bad_requests_change_nothing(self):
        self.study()
        for body in ([], "x", dict(act="erase"), dict(act="switch", id="none"), dict(act="edit", id="cold-emails")):
            self.assertIn(self.ask("/api/do", body)[0], (400, 409), body)
        self.assertEqual(self.ask("/api/do", dict(act="match", text="x" * 30000))[0], 400)
        self.assertEqual(len(self.rules()), 3)

    # Buttons

    def test_a_new_person_starts_empty_and_a_study_shows_its_progress(self):
        _, out = self.ask()
        self.assertEqual((out["books"], out["job"], out["agents"]), ([], {}, ["claude", "codex"]))
        seen = []

        def call(prompt, **_):
            seen.append(app.state(self.con)["job"] if threading.current_thread() is threading.main_thread() else {})
            return answers(prompt)

        self.study(call)
        self.assertEqual(seen[0]["messages"], len(ROWS))
        job = self.ask()[1]["job"]
        self.assertEqual((job["status"], job["kinds"], job["written"], job["made"]), ("done", [KIND["kind"]], 1, 1))
        self.assertNotIn("token", job)

    def test_read_my_chats_starts_one_study(self):
        with patch.object(playbooks.subprocess, "Popen") as started, patch("builtins.print"):
            self.assertEqual(self.do("study", agent="codex")[1]["state"]["job"]["status"], "running")
            self.do("study", agent="codex")
        self.assertEqual(started.call_count, 1)
        self.assertEqual(self.do("study", agent="other")[0], 409)
        self.assertEqual(self.do("stop")[1]["state"]["job"]["status"], "stopped")

    def test_the_switch_adds_and_removes_the_skill(self):
        self.study()
        self.do("switch", on=False)
        self.assertFalse(self.skill().exists())
        self.assertTrue(self.do("switch", on=True)[1]["state"]["books"][0]["on"])
        self.assertTrue(self.skill().exists())

    def test_an_edit_reaches_the_agent_and_outlives_a_new_study(self):
        self.study()
        first = self.rules()[0]
        self.assertEqual(self.do("edit", was=first, do="  Keep it  under 50 words. ")[0], 200)
        self.assertIn("Keep it under 50 words.", self.skill().read_text())
        self.study()
        self.assertIn("Keep it under 50 words.", self.rules())
        self.assertNotIn(first, self.rules())
        self.assertEqual(len(self.rules()), 3)

    def test_an_edit_cannot_hold_a_link_or_a_secret_or_hit_another_rule(self):
        self.study()
        first, second = self.rules()[:2]
        for text in ("", "x", "y" * 181, "See https://bad.example now", "Use sk-ant-api03-" + "a" * 40, second):
            self.assertEqual(self.do("edit", was=first, do=text)[0], 409, text)
        self.assertEqual(self.do("edit", was="An old page still shows this", do="New words here")[0], 409)
        self.assertEqual(self.rules()[:2], [first, second])

    def test_remove_and_undo(self):
        self.study()
        before = self.rules()
        self.do("remove", was=before[1])
        self.assertEqual(self.rules(), [before[0], before[2]])
        self.assertNotIn(before[1], self.skill().read_text())
        self.do("restore")
        self.assertEqual(self.rules(), before)
        self.assertEqual(self.do("restore")[0], 409)
        self.do("remove", was=before[1])
        self.study()
        self.assertNotIn(before[1], self.rules())

    def test_typing_a_job_finds_the_playbook(self):
        self.study()
        self.assertEqual(self.do("match", text="write an outreach email to a founder")[1]["ids"], ["cold-emails"])
        self.assertEqual(self.do("match", text="what time is it")[1]["ids"], [])

    # One job, done twice

    def proof(self, show=None, a=(1,), b=()):
        """Version A is the plain one, because the swap is fixed."""
        def call(prompt, **_):
            if prompt.startswith(playbooks.JOB_FOR[:30]):
                return dict(job="Write to a founder")
            if prompt.startswith(playbooks.TRY[:30]):
                return dict(work="I **hope** you are well.\nBuy now." if "Follow each" not in prompt else "I tried your editor. Can we talk?")
            return dict(applies=[1, 2], A=list(a), B=list(b), show=show if show is not None else [
                dict(point=1, A="I hope you are well.", B="I tried your editor.")])

        with patch.object(reader, "call", side_effect=call), patch.object(playbooks.secrets, "randbelow", return_value=0):
            self.assertEqual(self.do("test")[0], 200)
            for _ in range(100):
                out = self.ask()[1]
                if out["test"]["status"] != "running":
                    return out
                time.sleep(0.02)
        self.fail("The test never ended.")

    def test_the_app_keeps_both_versions_and_the_lines_that_changed(self):
        self.study()
        out = self.proof()
        proof = out["books"][0]["proof"]
        self.assertEqual((out["test"]["status"], proof["before"], proof["after"]), ("done", 1, 0))
        self.assertIn("Buy now.", proof["plain"])
        self.assertEqual(proof["fixes"], [dict(do=self.rules()[0], old="I hope you are well.", new="I tried your editor.")])

    def test_a_line_that_is_not_in_the_work_is_never_shown(self):
        self.study()
        for show in ([dict(point=1, A="Made up words", B="I tried your editor.")], [dict(point=2, A="Buy now.", B="Can we talk?")],
                     [dict(point=99, A="Buy now.", B="Can we talk?")], ["junk", None, {}], []):
            self.assertEqual(self.proof(show)["books"][0]["proof"]["fixes"], [], show)

    def test_a_playbook_that_makes_work_worse_is_turned_off(self):
        self.study()
        book = self.proof(a=(), b=(1,))["books"][0]
        self.assertFalse(book["on"])
        self.assertFalse(self.skill().exists())

    def test_an_edit_during_a_test_is_kept_and_a_failed_test_says_why(self):
        self.study()
        first, rest = self.rules()[0], threading.Event()

        def slow(*_, **__):
            rest.wait(5)
            raise ValueError("no answer")

        with patch.object(reader, "call", side_effect=slow):
            self.do("test")
            self.assertEqual(self.do("test")[0], 409)
            self.do("edit", was=first, do="Keep it under 40 words.")
            rest.set()
            for _ in range(100):
                out = self.ask()[1]["test"]
                if out["status"] != "running":
                    break
                time.sleep(0.02)
        self.assertEqual(out["status"], "failed")
        self.assertIn("sign-in", out["note"])
        self.assertIn("Keep it under 40 words.", self.rules())

    def test_an_interrupted_study_or_test_never_hangs(self):
        db.state_put(self.con, playbooks.JOB, dict(token="t", status="running", until=time.time() - 1))
        db.state_put(self.con, app.TEST, dict(id="a", status="running", until=time.time() - 1))
        out = self.ask()[1]
        self.assertEqual((out["job"]["status"], out["test"]["status"]), ("failed", "failed"))

    # Opening it

    def test_the_real_app_starts_once_and_stops(self):
        env = dict(os.environ, SHADE_NO_OPEN="1")
        run = [sys.executable, "-m", "shade.cli", "--db", self.path, "app"]
        self.addCleanup(subprocess.run, ["pkill", "-f", f"shade.app {self.path}"])
        first, second = (subprocess.run(run, env=env, capture_output=True, text=True, timeout=30).stdout for _ in range(2))
        self.assertIn("http://127.0.0.1:", first)
        self.assertEqual(first, second)
        here = app.running(self.path)
        self.assertEqual(app.card(self.path).stat().st_mode & 0o77, 0)
        app.ask(here, "/api/do", b'{"act": "quit"}')
        for _ in range(50):
            if not app.running(self.path):
                return
            time.sleep(0.1)
        self.fail("The app did not stop.")

    def test_open_shade_in_a_chat(self):
        with patch.object(app.subprocess, "Popen") as started:
            self.assertIn("opening", app.reply(self.con, "Open Shade!"))
            for other in ("open shade and fix the bug", "open the file", "shade"):
                self.assertEqual(app.reply(self.con, other), "", other)
        self.assertEqual(started.call_count, 1)

    @skipUnless(sys.platform == "darwin", "Mac only")
    def test_the_mac_icon_is_ours_and_never_replaces_another_app(self):
        with patch.dict(os.environ, HOME=str(self.root)):
            home = app.icon()
            program = home / "Contents" / "MacOS" / "Shade"
            self.assertTrue(os.access(program, os.X_OK))
            chips = subprocess.run(["/usr/bin/lipo", "-archs", str(program)], capture_output=True, text=True).stdout
            self.assertEqual(sorted(chips.split()), ["arm64", "x86_64"])
            self.assertEqual(subprocess.run(["/usr/bin/codesign", "--verify", "--strict", str(home)]).returncode, 0)
            start = home / "Contents" / "Resources" / "start.sh"
            self.assertIn("shade.cli app --link", start.read_text())
            self.assertEqual(subprocess.run(["/bin/sh", "-n", str(start)]).returncode, 0)
            self.assertEqual(app.icon(), home)
            (home / "Contents" / "Info.plist").write_bytes(plistlib.dumps(dict(CFBundleIdentifier="com.other")))
            self.assertIsNone(app.icon())

    @skipUnless(sys.platform == "darwin", "Mac only")
    def test_a_mac_opens_the_window_and_never_the_browser(self):
        with patch.dict(os.environ, HOME=str(self.root)), patch.object(app, "start", return_value=True) as start:
            os.environ.pop("SHADE_NO_OPEN", None)
            with patch.object(app.db, "DEFAULT", Path(self.path)):
                self.assertTrue(app.window(self.path))
            self.assertEqual(start.call_args.args[0].name, "Shade.app")
            self.assertFalse(app.window(self.path + ".other"))

    def test_the_linux_icon(self):
        with patch.object(app.sys, "platform", "linux"), patch.dict(os.environ, XDG_DATA_HOME=str(self.root / "share")):
            entry = app.icon()
        self.assertIn("-I -m shade.cli app", entry.read_text())
        self.assertTrue((self.root / "share/icons/shade.png").is_file())

    def test_an_icon_finds_agents_with_a_short_path(self):
        with patch.dict(os.environ, PATH="/usr/bin:/bin"):
            found = app.places().split(os.pathsep)
        self.assertEqual(found[0], "/usr/bin")
        self.assertIn("/opt/homebrew/bin", found)
        self.assertIn(str(Path.home() / ".local/bin"), found)


# The shared setup is borrowed. Its own tests already run in test_playbooks.
for name in [n for n in dir(Base) if n.startswith("test_")]:
    if name not in App.__dict__:
        setattr(App, name, None)
del Base
