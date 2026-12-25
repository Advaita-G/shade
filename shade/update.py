"""Keep Shade current. Once a day it reads one small file on the website. It installs nothing until the person says yes."""

import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from importlib.util import find_spec
from pathlib import Path

from shade import __version__ as VERSION
from shade import db

SITE = "https://tryshade.vercel.app"
DAY = 86400
OFF, LOOKED, FOUND, TOLD, RESULT = ("update:" + x for x in ("off", "looked", "found", "told", "result"))
ASKED = re.compile(r"(?:please\s+)?update\s+shade(?:\s+(?:now|please))?\s*[.!]*", re.I)
ERRORS = (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError)


def newer(version):
    return tuple(map(int, version.split("."))) > tuple(map(int, VERSION.split(".")))


def fetch(name, to):
    base = os.environ.get("SHADE_BASE", SITE).rstrip("/")
    local = re.fullmatch(r"http://127\.0\.0\.1:\d+", base)
    if not local and not base.startswith("https://"):
        raise ValueError("Updates need an https address.")
    # curl is what installed Shade. Python from python.org often has no certificates.
    done = subprocess.run(
        ["curl", "-fsSL", "--proto", "=http" if local else "=https", "--max-time", "30", "--max-filesize", "5000000",
         f"{base}/{name}", "-o", str(to)], capture_output=True, timeout=40)
    if done.returncode:
        raise ValueError("The website did not answer. Try again later.")


def newest():
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "version.json"
        fetch(path.name, path)
        data = json.loads(path.read_text())
    if not (isinstance(data, dict) and re.fullmatch(r"\d+\.\d+\.\d+", str(data.get("version")))
            and re.fullmatch(r"shade_review-[\d.]+-py3-none-any\.whl", str(data.get("wheel")))
            and re.fullmatch(r"[0-9a-f]{64}", str(data.get("sha256")))):
        raise ValueError("The website gave an answer that Shade does not understand.")
    return data


def look(con):
    db.state_put(con, FOUND, newest()["version"])


def put_in(wheel):
    """Install into the Python environment that runs this Shade, and return the version that starts now."""
    if not {"site-packages", "dist-packages"} & set(Path(__file__).resolve().parts):
        raise ValueError("This Shade runs from a source folder. Update it with git pull.")
    places = ":".join((str(Path.home() / ".local/bin"), "/opt/homebrew/bin", "/usr/local/bin"))
    if find_spec("pip"):
        command = [sys.executable, "-I", "-m", "pip", "install", "-q", "--disable-pip-version-check"]
    elif shutil.which("uv") or shutil.which("uv", path=places):
        command = [shutil.which("uv") or shutil.which("uv", path=places), "pip", "install", "-q", "--python", sys.executable]
    else:
        raise ValueError("It found no pip or uv. Run the install line from the website again.")
    done = subprocess.run([*command, "--no-deps", "--force-reinstall", str(wheel)], capture_output=True, timeout=120)
    if done.returncode:
        raise ValueError("The installer stopped. Run the install line from the website again.")
    return subprocess.run([sys.executable, "-I", "-c", "import shade.cli; print(shade.__version__)"],
                          capture_output=True, text=True, timeout=20).stdout.strip()


def reconnect(path):
    """Let the new version renew its own hooks. Returns the agents that must restart."""
    from shade import doctor

    changed = []
    for agent, name in doctor.NAMES.items():
        if not doctor.entries(agent)[0]:
            continue
        file = db.agent_home(agent) / ("settings.json" if agent == "claude" else "hooks.json")
        before = file.read_bytes()
        done = subprocess.run([sys.executable, "-I", "-m", "shade.cli", "--db", str(path), "connect", agent, "--install"],
                              capture_output=True, timeout=20)
        if done.returncode:
            raise ValueError(f"The new version is in, but its {name} hooks need a look. Run shade doctor.")
        if file.read_bytes() != before:
            changed.append(name)
    return changed


def install(con):
    data = newest()
    path = Path(con.execute("pragma database_list").fetchone()[2])
    with tempfile.TemporaryDirectory() as folder:
        wheel = Path(folder) / data["wheel"]
        fetch(wheel.name, wheel)
        if hashlib.sha256(wheel.read_bytes()).hexdigest() != data["sha256"]:
            raise ValueError("The download does not match its checksum, so nothing changed.")
        saved = path.parent / "backups" / "before-update.db"
        saved.parent.mkdir(mode=0o700, exist_ok=True)
        saved.touch(mode=0o600)
        with closing(sqlite3.connect(str(saved))) as copy:
            con.backup(copy)
        if put_in(wheel) != data["version"]:
            raise ValueError("The new version does not start. Run the install line from the website again.")
    restart = reconnect(path)
    db.state_put(con, RESULT, dict(version=data["version"], restart=restart))
    return data["version"], restart


def start(con, action):
    path = con.execute("pragma database_list").fetchone()[2]
    try:
        subprocess.Popen([sys.executable, "-I", "-m", "shade.update", path, action], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass


def daily(con):
    if os.environ.get("SHADE_UPDATES") == "off" or db.state_get(con, OFF) or time.time() - db.state_get(con, LOOKED, 0) < DAY:
        return
    db.state_put(con, LOOKED, time.time())
    start(con, "look")


def background(path, action):
    with closing(db.connect(path)) as con:
        try:
            {"look": look, "install": install}[action](con)
        except ERRORS as error:
            # A failed daily look is not worth a message. A failed update is.
            if action == "install":
                why = str(error) if isinstance(error, ValueError) else type(error).__name__
                db.state_put(con, RESULT, dict(failed=why))


def reply(con, prompt):
    """The person typed "update shade" and there is a newer one. Otherwise the words are for the agent."""
    found = db.state_get(con, FOUND)
    if not found or not newer(found) or not ASKED.fullmatch(prompt):
        return ""
    db.state_put(con, FOUND, None)
    start(con, "install")
    return f"Shade is updating to {found} in the background. Your rules stay. Keep working. It tells you when it is done."


def done(version, restart):
    return f"Shade is now {version}. Your rules are still here." + (
        f" Restart {' and '.join(restart)} and allow the Shade hooks if it asks." if restart else "")


def notice(con):
    result = db.state_get(con, RESULT)
    if result:
        db.state_put(con, RESULT, None)
        if result.get("failed"):
            return f"Shade did not update. {result['failed']} To try again: shade update"
        return done(result["version"], result["restart"])
    found, told = db.state_get(con, FOUND), db.state_get(con, TOLD) or {}
    if not found or not newer(found) or (told.get("version") == found and time.time() - told["when"] < 7 * DAY):
        return ""
    db.state_put(con, TOLD, dict(version=found, when=time.time()))
    return f'Shade {found} is ready. You have {VERSION}. Type "update shade" to install it.'


def command(args):
    con = args.connection
    if args.action:
        db.state_put(con, OFF, args.action == "off")
        return print("Shade does not look for new versions now. To look by hand: shade update" if args.action == "off"
                     else "Shade looks for a new version once a day. It asks before it installs.")
    try:
        data = newest()
        if not newer(data["version"]):
            return print(f"You have the newest Shade, {VERSION}.")
        print(f"Updating Shade from {VERSION} to {data['version']}.", flush=True)
        print(done(*install(con)))
        db.state_put(con, RESULT, None)
    except ERRORS as error:
        sys.exit(f"Shade did not update. {error}")


if __name__ == "__main__":
    background(sys.argv[1], sys.argv[2])
