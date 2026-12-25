"""Open a local page in a hidden browser and measure it. No extra package is needed.

Only files in the project and pages served from this computer are opened, in a new empty browser profile.
"""

import base64
import json
import os
import re
import select
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from shutil import which
from urllib.parse import urlsplit

from shade import db
from shade.records import SENSITIVE_PATH, redact

SIZES = ((1322, 830), (375, 812))
LOCAL = re.compile(r"\bhttps?://(?:localhost|127\.0\.0\.1|\[::1\])(?::\d{2,5})?(?![\w:@-]|\.\w)(?:/[^\s\"'`<>)\]*]*)?", re.I)
MAC = ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/Applications/Chromium.app/Contents/MacOS/Chromium")
# Chrome talks over file numbers 3 and 4, so no port is opened.
START = (
    "import fcntl,os,sys\n"
    "r,w=(fcntl.fcntl(int(n),fcntl.F_DUPFD,10) for n in sys.argv[1:3])\n"
    "os.dup2(r,3);os.dup2(w,4)\n"
    "os.execv(sys.argv[3],sys.argv[3:])\n"
)
MEASURE = """((wide) => {
  const over = Math.max(0, document.documentElement.scrollWidth - wide);
  let far = null;
  if (over > 2) for (const e of document.body.querySelectorAll('*')) {
    const r = e.getBoundingClientRect();
    if (r.width && r.right > wide + 2 && (!far || r.right > far.right)) far = {right: r.right, e};
  }
  const name = far ? '<' + far.e.tagName.toLowerCase() + '> ' + (far.e.innerText || far.e.className || '').toString().trim().slice(0, 40) : '';
  return JSON.stringify({over, viewport: !!document.querySelector('meta[name="viewport" i]'), widest: name, height: document.documentElement.scrollHeight});
})"""


def browser():
    for path in MAC:
        if os.access(path, os.X_OK):
            return path
    return next(filter(None, map(which, ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"))), None)


def target(con, turn):
    """The page this turn made: the last local address in the reply, or the last HTML file it changed."""
    links = LOCAL.findall(turn.final)
    if links:
        link = links[-1].rstrip(".,;:!")
        return link if redact(link) == link and not SENSITIVE_PATH.search(link) else None
    root = Path(turn.cwd).resolve()
    for edit in reversed(turn.edits):
        path = (root / edit.path).resolve()
        if path.suffix.lower() in (".html", ".htm") and path.is_file() and path.is_relative_to(root):
            if not SENSITIVE_PATH.search(str(path)) and not db.excluded(con, path):
                return path.as_uri()
    return None


NOT_READY = re.compile(
    r"\b(?:start\w*|run|runs|launch\w*|once|after|when|if|until|before|will|would|stop\w*|shut|clos\w*|kill\w*|offline|down|"
    r"was|were|old|dead|refus\w*|unreachable|example|e\.g|not|no longer|isn.t|doesn.t|can.t|cannot|couldn.t|won.t)\b", re.I,
)


def dead(turn):
    """Local links the reply hands over as ready although no server is listening. Only a refused connection counts."""
    text = re.sub(r"(?:```|~~~)[\s\S]*?(?:```|~~~|\Z)", "", turn.final)
    tried, found = set(), []
    lines = [line for line in text.splitlines() if line.strip()]
    for n, line in enumerate(lines):
        for link in LOCAL.findall(line):
            link = link.rstrip(".,;:!*_")
            # The line before often says how to start the server.
            if link in tried or NOT_READY.search(LOCAL.sub("", " ".join(lines[max(0, n - 1):n + 1]))):
                continue
            tried.add(link)
            if len(tried) > 3:
                return found
            try:
                parts = urlsplit(link)
                port = parts.port or (443 if parts.scheme.lower() == "https" else 80)
                socket.create_connection((parts.hostname, port), timeout=1).close()
            except ConnectionRefusedError:
                found.append(
                    f"Your reply gives the link {redact(link)}, but nothing answers there now. Start the server, check that "
                    "the page opens, then give the link again. If it is off on purpose, say so."
                )
            except (OSError, ValueError):
                continue
    return found


class Page:
    def __init__(self, exe, home):
        self.deadline = time.monotonic() + 40
        ours, theirs = os.pipe(), os.pipe()
        self.out, self.back = ours[1], theirs[0]
        flags = ["--headless=new", "--remote-debugging-pipe", "--user-data-dir=" + home, "--no-first-run", "--mute-audio",
                 "--no-default-browser-check", "--disable-extensions", "--disable-background-networking", "--hide-scrollbars", "about:blank"]
        if os.environ.get("CODEX_SANDBOX") == "seatbelt":
            flags.insert(0, "--single-process")
        self.process = subprocess.Popen(
            [sys.executable, "-I", "-c", START, str(ours[0]), str(theirs[1]), exe, *flags],
            pass_fds=(ours[0], theirs[1]), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        os.close(ours[0])
        os.close(theirs[1])
        self.buffer, self.events, self.count, self.session = b"", [], 0, None

    def next(self, until):
        until = min(until, self.deadline)
        if time.monotonic() >= self.deadline:
            raise OSError("Page capture timed out.")
        while b"\0" not in self.buffer:
            left = until - time.monotonic()
            if left <= 0 or not select.select([self.back], [], [], left)[0]:
                return None
            data = os.read(self.back, 1 << 20)
            if not data:
                raise OSError("The browser closed.")
            self.buffer += data
        raw, self.buffer = self.buffer.split(b"\0", 1)
        return json.loads(raw)

    def ask(self, method, wait=10, **params):
        self.count += 1
        message = {"id": self.count, "method": method, "params": params}
        if self.session:
            message["sessionId"] = self.session
        os.write(self.out, json.dumps(message).encode() + b"\0")
        until = time.monotonic() + wait
        while (got := self.next(until)) is not None:
            if got.get("id") == self.count:
                if "error" in got:
                    raise OSError(str(got["error"].get("message")))
                return got.get("result", {})
            self.events.append(got)
        raise OSError("The browser did not answer.")

    def listen(self, seconds, name=None):
        until = time.monotonic() + seconds
        while (got := self.next(until)) is not None:
            self.events.append(got)
            if name and got.get("method") == name:
                return

    def close(self):
        for fd in (self.out, self.back):
            os.close(fd)
        self.process.terminate()
        try:
            self.process.wait(5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()


def shoot(address):
    """The page at desktop and phone size, or None when no browser can open it."""
    exe = browser()
    if not exe:
        return None
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) if sys.version_info >= (3, 10) else tempfile.TemporaryDirectory() as home:
        page = None
        try:
            page = Page(exe, home)
            tab = page.ask("Target.createTarget", url="about:blank")["targetId"]
            page.session = page.ask("Target.attachToTarget", targetId=tab, flatten=True)["sessionId"]
            page.ask("Page.enable")
            page.ask("Runtime.enable")
            shots = []
            for width, height in SIZES:
                page.events = []
                page.ask("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=width < 600)
                failed = page.ask("Page.navigate", url=address).get("errorText", "")
                if not any(e.get("method") == "Page.loadEventFired" for e in page.events):
                    page.listen(8, "Page.loadEventFired")
                page.listen(1.5)  # Fonts and the first motion.
                value = page.ask("Runtime.evaluate", expression=f"{MEASURE}({width})").get("result", {}).get("value")
                size = json.loads(value) if value else {"over": 0, "widest": ""}
                errors = [
                    " ".join(redact(str((e["params"]["exceptionDetails"].get("exception") or {}).get("description")
                                         or e["params"]["exceptionDetails"].get("text"))).split())[:160]
                    for e in page.events if e.get("method") == "Runtime.exceptionThrown"
                ]
                picture = page.ask("Page.captureScreenshot", format="jpeg", quality=80).get("data", "")
                shots.append(dict(over=int(size["over"]), widest=size["widest"], viewport=size.get("viewport", True), errors=errors, failed=failed,
                                  picture=base64.b64decode(picture)))
                if width == SIZES[0][0] and size.get("height", 0) > height * 1.5 and not failed:
                    page.ask("Runtime.evaluate", expression=f"window.scrollTo(0, {height})")
                    page.listen(0.5)
                    lower = page.ask("Page.captureScreenshot", format="jpeg", quality=80)
                    shots[-1]["lower"] = base64.b64decode(lower.get("data", ""))
            return shots
        except (OSError, ValueError, KeyError):
            return None
        finally:
            if page:
                page.close()
