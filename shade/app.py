"""The Shade app: one small page served to this computer only. A Mac shows it in its own window, Linux in the browser.

Every request needs a secret key that only the opened page has. Nothing here is reachable from another computer.
"""

import hashlib
import json
import os
import plistlib
import secrets
import shlex
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from shade import __version__, db, desk, playbooks, reader
from shade.desk import Refused

WEB = Path(__file__).resolve().parent / "web"
EVERYONE = "/Applications/Shade.app"
FILES = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"),
         "/geist.woff2": ("geist.woff2", "font/woff2"), "/icon.png": ("icon.png", "image/png")}
TEST = "play:test"
IDLE = 8 * 3600  # seconds without any request before the server stops
TEST_MINUTES = 17  # four calls of at most 240 seconds
POLICY = ("default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; font-src 'self'; img-src 'self'; "
          "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
OPEN = ("open shade", "open the shade app", "open shade app")
LOCK = threading.Lock()


# What the page can see and do


def state(con):
    job = db.state_get(con, playbooks.JOB) or {}
    if job.get("status") == "running" and job["until"] < time.time():
        job = dict(status="failed", note="The study was interrupted. Start it again.")
    test = db.state_get(con, TEST) or {}
    if test.get("status") == "running" and test["until"] < time.time():
        test = dict(id=test["id"], status="failed", note="The test was interrupted. Try it again.")
    keys = ("status", "agent", "messages", "kinds", "written", "made", "note", "when")
    return dict(
        version=__version__,
        **desk.state(con),
        agents=[a for a in reader.NAMES if reader.choose(a)],
        job={k: job[k] for k in keys if k in job},
        test={k: test[k] for k in ("id", "status", "note") if k in test},
        books=[dict(
            id=b["id"], kind=b["kind"], when=b["when"], on=b["on"], proof=b.get("proof"),
            points=[dict(do=p["do"], sure=bool(p.get("sure")), proof=playbooks.quote(p), times=len(p["seen"]), said=[
                dict(text=s["said"], ts=s["ts"][:10])
                for s in sorted(p["seen"], key=lambda s: s["ts"], reverse=True)[:3]]) for p in b["points"]],
        ) for b in playbooks.books(con)],
    )


def find(rows, body):
    book = next((b for b in rows if b["id"] == body.get("id")), None)
    if not book:
        raise Refused("That playbook is gone. Reload the page.")
    return book


def point(book, body):
    """Find a rule by its words, so an old page never changes another rule."""
    n = next((n for n, p in enumerate(book["points"]) if p["do"] == body.get("was")), None)
    if n is None:
        raise Refused("That rule changed somewhere else. Reload the page.")
    return n


def do(con, body):
    act = body.get("act")
    if act == "allow":  # One yes from the person, for only the parts they left on.
        with LOCK:
            failed = desk.link_all(con, body)["failed"] if body.get("link") else []
            desk.settings(con, dict(hear=body.get("hear")))
        if body.get("read"):
            do(con, dict(act="study", agent=body.get("agent")))
        return dict(failed=failed)
    if act == "study":
        agent = reader.choose(body.get("agent")) if body.get("agent") in reader.NAMES else None
        if not agent:
            raise Refused("Shade cannot find that agent on this computer.")
        try:
            playbooks.start(con, agent, None)
        except SystemExit as error:
            raise Refused(str(error)) from None
        return {}
    if act == "stop":
        playbooks.stop(con)
        return {}
    if act == "match":
        return dict(ids=[b["id"] for b in playbooks.match(playbooks.books(con), str(body.get("text", "")))])
    if act == "test":
        return test(con, body)
    if act in desk.ACTS:
        with LOCK:
            return desk.ACTS[act](con, body) or {}
    with LOCK:
        rows = playbooks.books(con)
        book = find(rows, body)
        if act == "switch":
            book["on"] = bool(body.get("on"))
        elif act == "edit":
            n, text = point(book, body), " ".join(str(body.get("do", "")).split())
            if not 3 <= len(text) <= 180:
                raise Refused("Write 3 to 180 letters.")
            if not playbooks.safe(text):
                raise Refused("A rule cannot hold a link, a password or a key.")
            if any(p["do"] == text for m, p in enumerate(book["points"]) if m != n):
                raise Refused("You already have that rule.")
            playbooks.reword(book["points"][n], text)
        elif act == "sure":
            book["points"][point(book, body)]["sure"] = bool(body.get("on"))
        elif act == "remove":
            n = point(book, body)
            gone = book["points"].pop(n)
            book["dropped"] = book.get("dropped", []) + [gone["do"]]
            db.state_put(con, "play:undo", dict(id=book["id"], n=n, point=gone))
        elif act == "restore":
            kept = db.state_get(con, "play:undo") or {}
            if kept.get("id") != book["id"]:
                raise Refused("There is nothing to bring back.")
            book["points"].insert(kept["n"], kept["point"])
            book["dropped"] = [d for d in book.get("dropped", []) if d != kept["point"]["do"]]
            db.state_put(con, "play:undo", None)
        else:
            raise Refused("Shade does not know that button.")
        playbooks.save(con, rows)
        playbooks.install(con)
    return {}


def test(con, body):
    """One small job, done twice, in the background."""
    now = db.state_get(con, TEST) or {}
    if now.get("status") == "running" and now["until"] > time.time():
        raise Refused("Shade is already doing a test. Wait for it to finish.")
    book = find(playbooks.books(con), body)
    if not book["points"]:
        raise Refused("There are no rules here to test.")
    agent = reader.choose((db.state_get(con, playbooks.JOB) or {}).get("agent")) or reader.choose()
    if not agent:
        raise Refused("Shade needs Claude Code or Codex on this computer.")
    token, path = secrets.token_hex(8), con.execute("pragma database_list").fetchone()[2]
    db.state_put(con, TEST, dict(id=book["id"], status="running", token=token, until=time.time() + TEST_MINUTES * 60))

    def work():
        note = ""
        try:
            with closing(db.connect(path)) as own:
                result = playbooks.prove(own, book, agent)
                with LOCK:
                    rows = playbooks.books(own)
                    playbooks.keep_proof(rows, book["id"], result)
                    playbooks.save(own, rows)
                    playbooks.install(own)
        except (*reader.ERRORS, AttributeError, KeyError, TypeError):
            note = f"{reader.NAMES[agent]} gave no usable answer. Check its sign-in and usage limits, then try again."
        except Exception as error:
            note = f"The test stopped ({type(error).__name__}). Try it again."
        with closing(db.connect(path)) as own:
            if (db.state_get(own, TEST) or {}).get("token") == token:
                db.state_put(own, TEST, dict(id=book["id"], status="failed" if note else "done", note=note))

    threading.Thread(target=work, daemon=True).start()
    return {}


# The server


def server(path, key, port=0):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def send(self, code, data, kind="application/json"):
            self.send_response(code)
            for name, value in (("Content-Type", kind), ("Content-Length", str(len(data))), ("Cache-Control", "no-store"),
                                ("Content-Security-Policy", POLICY), ("X-Content-Type-Options", "nosniff"),
                                ("Referrer-Policy", "no-referrer")):
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(data)

        def json(self, code, data):
            self.send(code, json.dumps(data).encode())

        def allowed(self):
            """The host check stops a website that points its own name at this computer."""
            here = self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"
            good = here and secrets.compare_digest(self.headers.get("X-Shade-Key", "").encode(), key.encode())
            if good:
                self.server.last = time.time()
            return good

        def do_GET(self):
            if self.path in FILES:
                name, kind = FILES[self.path]
                return self.send(200, (WEB / name).read_bytes(), kind)
            if not self.allowed():
                return self.json(403, dict(error="Open Shade again from its icon."))
            if self.path != "/api/state":
                return self.json(404, dict(error="Not found."))
            with closing(db.connect(path)) as con:
                self.json(200, state(con))

        def do_POST(self):
            size = self.headers.get("Content-Length", "")
            if not self.allowed():
                return self.json(403, dict(error="Open Shade again from its icon."))
            if self.path != "/api/do" or not size.isdecimal() or int(size) > 20000:
                return self.json(400, dict(error="Shade could not read that."))
            try:
                body = json.loads(self.rfile.read(int(size)))
                if not isinstance(body, dict):
                    raise ValueError
            except ValueError:
                return self.json(400, dict(error="Shade could not read that."))
            if body.get("act") == "quit":
                self.json(200, {})
                return self.server.over.set()
            try:
                with closing(db.connect(path)) as con:
                    self.json(200, dict(do(con, body), state=state(con)))
            except Refused as error:
                self.json(409, dict(error=str(error)))
            except Exception as error:
                self.json(500, dict(error=f"Shade hit a problem ({type(error).__name__}). Try again."))

    made = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    made.daemon_threads, made.last, made.over = True, time.time(), threading.Event()
    return made


def card(path):
    return Path(path).parent / "app.json"


def serve(path):
    """Run until nobody has used it for some hours."""
    os.umask(0o077)
    key = secrets.token_urlsafe(24)
    made = server(path, key)
    draft = card(path).with_suffix(".tmp")
    draft.write_text(json.dumps(dict(port=made.server_port, key=key, version=__version__)))
    os.replace(draft, card(path))
    threading.Thread(target=made.serve_forever, daemon=True).start()
    while time.time() - made.last < IDLE and not made.over.wait(60):
        pass
    made.shutdown()


def ask(here, route, data=None):
    request = urllib.request.Request(
        f"http://127.0.0.1:{here['port']}{route}", data=data, headers={"X-Shade-Key": here["key"]})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=3) as answer:
        return json.load(answer)


def running(path):
    """The server that already runs, if it is this version."""
    try:
        here = json.loads(card(path).read_text())
        if ask(here, "/api/state")["version"] == __version__:
            return here
        ask(here, "/api/do", b'{"act": "quit"}')
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def address(path):
    """Start the app if it does not run yet, and return its private address."""
    here = running(path)
    if not here:
        card(path).unlink(missing_ok=True)
        subprocess.Popen([sys.executable, "-m", "shade.app", str(path)], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                         env={**os.environ, "PATH": places()}, cwd=Path(__file__).resolve().parent.parent)
        for _ in range(100):
            time.sleep(0.1)
            here = running(path) if card(path).exists() else None
            if here:
                break
        else:
            raise Refused("The Shade app did not start. To see why: shade doctor")
    return f"http://127.0.0.1:{here['port']}/#{here['key']}"


def places():
    """An icon starts with a short PATH, so add the folders where agents usually are."""
    home = Path.home()
    usual = [home / ".local/bin", home / ".claude/local", home / ".npm-global/bin", home / ".bun/bin",
             home / ".opencode/bin", home / ".volta/bin", home / ".cargo/bin", home / ".amp/bin", home / ".factory/bin",
             *sorted((home / ".nvm/versions/node").glob("*/bin"), reverse=True),
             "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"]
    known = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p]
    return os.pathsep.join(dict.fromkeys([*known, *map(str, usual)]))


def start(what):
    command = ["/usr/bin/open" if sys.platform == "darwin" else "xdg-open", str(what)]
    if os.environ.get("SHADE_NO_OPEN") or not shutil.which(command[0]):
        return False
    try:
        return subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=15).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def window(path):
    """Open the Mac app in its own window. It shows this person's usual Shade, so another database opens in the browser."""
    if sys.platform != "darwin" or os.environ.get("SHADE_NO_OPEN") or Path(path).resolve() != db.DEFAULT.resolve():
        return False
    try:
        made = icon()
    except OSError:
        return False
    return bool(made) and start(made)


def command(args):
    path = args.connection.execute("pragma database_list").fetchone()[2]
    if args.icon:
        made = icon()
        return print(f"The Shade app is here: {made}" if made else "Shade could not make an icon here.")
    if not args.link and window(path):
        return print("Shade is open.")
    try:
        link = address(path)
    except Refused as error:
        sys.exit(str(error))
    if args.link or not start(link):
        return print(f"Open this on this computer. Do not share it: {link}")
    print("Shade is open in your browser.")


def reply(con, prompt):
    """The person typed "open shade" in a chat."""
    if prompt.strip().rstrip(".!").lower() not in OPEN:
        return ""
    path = con.execute("pragma database_list").fetchone()[2]
    subprocess.Popen([sys.executable, "-m", "shade.cli", "--db", path, "app"], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                     cwd=Path(__file__).resolve().parent.parent)
    return "Shade is opening."


# The icon


def icon():
    """The app to click. On a Mac it is a small window that asks this Shade for its page."""
    if sys.platform == "darwin":
        home, whole = Path.home() / "Applications" / "Shade.app", Path(EVERYONE)
        if ours(whole / "Contents" / "Info.plist"):  # The person downloaded the app. One icon is enough.
            return whole
        if home.exists() and not ours(home / "Contents" / "Info.plist"):
            return None
        begin = (f"export PATH={shlex.quote(places())} SHADE_NO_OPEN=1\ncd /\n"
                 f"exec {shlex.quote(sys.executable)} -I -m shade.cli app --link\n")
        return bundle(home, begin, sys.executable)
    if sys.platform.startswith("linux"):
        share = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
        entry, picture = share / "applications" / "shade.desktop", share / "icons" / "shade.png"
        for file in (entry, picture):
            file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(WEB / "icon.png", picture)
        program = sys.executable.replace("\\", "\\\\").replace('"', '\\"')
        entry.write_text("[Desktop Entry]\nType=Application\nName=Shade\nComment=Your agent knows how you like your work\n"
                         f'Exec="{program}" -I -m shade.cli app\nIcon={picture}\nTerminal=false\nCategories=Development;\n')
        return entry
    return None


def bundle(home, begin, build, extra=()):
    """Write the Mac app in this folder. begin is the script that prints the page's address."""
    inside, program, info = home / "Contents", (WEB / "Shade.mac").read_bytes(), home / "Contents" / "Info.plist"
    details = plistlib.dumps(dict(
        CFBundleIdentifier="app.shade.local", CFBundleName="Shade", CFBundleExecutable="Shade",
        CFBundleIconFile="Shade", CFBundlePackageType="APPL", CFBundleShortVersionString=__version__,
        CFBundleVersion=__version__, LSMinimumSystemVersion="12.0", NSHighResolutionCapable=True,
        LSApplicationCategoryType="public.app-category.developer-tools",
        NSAppTransportSecurity=dict(NSAllowsLocalNetworking=True),
        ShadeBuild=hashlib.sha256(program + str(build).encode()).hexdigest()))
    if info.is_file() and info.read_bytes() == details and (inside / "MacOS" / "Shade").is_file():
        return home  # Nothing changed, and the app may be open.
    put(inside / "MacOS" / "Shade", program, 0o755)
    put(inside / "Resources" / "Shade.icns", (WEB / "Shade.icns").read_bytes())
    put(inside / "Resources" / "start.sh", begin.encode())
    for name, data in extra:
        put(inside / "Resources" / name, data)
    put(info, details)
    if Path("/usr/bin/codesign").exists():  # Seal the finished app, so the Mac sees it as whole.
        subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", str(home)], capture_output=True, timeout=30)
    os.utime(home)  # The Mac then reads the app's details again.
    return home


def put(file, data, mode=0o644):
    """Write a file in one step, because the app may be open."""
    file.parent.mkdir(parents=True, exist_ok=True)
    draft = file.with_name("." + file.name)
    draft.write_bytes(data)
    draft.chmod(mode)
    os.replace(draft, file)


def ours(info):
    try:
        return plistlib.loads(info.read_bytes()).get("CFBundleIdentifier") == "app.shade.local"
    except (OSError, ValueError, plistlib.InvalidFileException):
        return False


if __name__ == "__main__":
    serve(sys.argv[1])
