"""One short-lived, noninteractive reader. Never fall back to a different account."""

import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

NAMES = {"claude": "Claude Code", "codex": "Codex"}
ERRORS = (ValueError, OSError, subprocess.TimeoutExpired)
CODEX = [
    "codex", "--no-daemon", "-a", "never", "exec", "--sandbox", "read-only", "--ephemeral",
    "--skip-git-repo-check", "--ignore-user-config", "--ignore-rules", "--no-read-memories",
    "--web-search", "disabled", "--no-subagents", "--color", "never",
]
for feature in ("hooks", "apps", "plugins", "shell_tool", "unified_exec", "browser_use", "computer_use",
                "image_generation", "view_image", "memories", "goals"):
    CODEX.extend(["--disable", feature])
CLAUDE = [
    "claude", "-p", "--model", "sonnet", "--tools", "", "--setting-sources", "",
    "--strict-mcp-config", "--no-session-persistence",
]


def choose(preferred=None, find=None):
    choices = [preferred] if preferred else NAMES
    return next((a for a in choices if a in NAMES and (find or shutil.which)(a)), None)


def parse(raw):
    """Use the same decoder for real calls and saved raw responses."""
    first = re.search(r"[\[{]", raw)
    if not first:
        raise ValueError("The reader gave no JSON.")
    try:
        return json.JSONDecoder().raw_decode(raw[first.start():])[0]
    except RecursionError:
        raise ValueError("Malformed reader response.") from None


def call(prompt, pictures=(), *, agent, timeout=45):
    if isinstance(pictures, bytes):
        pictures = [pictures]
    with tempfile.TemporaryDirectory() as empty:
        if agent == "codex":
            command = CODEX.copy()
            for i, data in enumerate(pictures):
                path = Path(empty) / (str(i) + (".png" if data.startswith(b"\x89PNG") else ".jpg"))
                path.write_bytes(data)
                command.extend(["--image", str(path)])
            command.extend(["--", "-"])
        elif agent == "claude":
            command = CLAUDE.copy()
            if pictures:
                command.extend(["--input-format", "stream-json", "--output-format", "stream-json", "--verbose"])
                content = []
                for data in pictures:
                    mime = "image/png" if data.startswith(b"\x89PNG") else "image/jpeg"
                    source = dict(type="base64", media_type=mime, data=base64.b64encode(data).decode())
                    content.append(dict(type="image", source=source))
                content.append(dict(type="text", text=prompt))
                prompt = json.dumps(dict(type="user", message=dict(role="user", content=content))) + "\n"
        else:
            raise ValueError("Unknown reader.")
        done = subprocess.run(command, input=prompt, encoding="utf-8", capture_output=True, timeout=timeout,
                              cwd=empty, env={**os.environ, "SHADE_INNER": "1"})
    if done.returncode:
        raise ValueError(f"{NAMES[agent]} stopped. Check sign-in, version and usage limits.")
    out = done.stdout
    if agent == "claude" and pictures:
        events = (json.loads(line) for line in out.splitlines() if line.startswith("{"))
        out = next((str(e.get("result")) for e in events if isinstance(e, dict)
                    and e.get("type") == "result" and not e.get("is_error")), "")
    return parse(out)
