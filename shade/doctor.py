"""Say plainly if Shade is working. A tool that stopped in silence is worse than none."""

import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from shade import db, look, rules, screen
from shade.connect import KINDS, TOOLS, WAIT

NAMES = {"claude": "Claude Code", "codex": "Codex"}


def ago(stamp):
    seconds = (datetime.now(timezone.utc) - datetime.fromisoformat(stamp)).total_seconds()
    for size, name in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if seconds >= size:
            n = int(seconds // size)
            return f"{n} {name}{'s' if n > 1 else ''} ago"
    return "just now"


def entries(agent):
    """The Shade commands in this host's settings, by event, and anything that keeps them from running."""
    try:
        path = db.agent_home(agent) / ("settings.json" if agent == "claude" else "hooks.json")
    except ValueError as error:
        return {}, str(error)
    if not path.exists():
        return {}, ""
    try:
        settings = json.loads(path.read_text())
        hooks = settings.get("hooks", {})
        found = {}
        for kind in KINDS:
            for entry in hooks.get(kind) or []:
                for hook in entry.get("hooks") or [] if isinstance(entry, dict) else []:
                    text = hook.get("command") if isinstance(hook, dict) else None
                    if isinstance(text, str) and "shade" in text and f"hook {agent}" in text:
                        if (kind != "PreToolUse" or entry.get("matcher") == TOOLS[agent]) and (kind != "Stop" or hook.get("timeout") == WAIT):
                            found[kind] = text
    except (OSError, ValueError, AttributeError, TypeError):
        return {}, f"Shade cannot read {path}. Look for a mistake in that file."
    if settings.get("disableAllHooks") is True:
        return found, f"All hooks are turned off in {path}. Remove disableAllHooks to use Shade."
    return found, ""


def runs(command):
    """Start the real hook with an empty event. It must answer without an error."""
    begin = time.monotonic()
    try:
        done = subprocess.run(command, shell=True, input="{}", text=True, capture_output=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return None if done.returncode or done.stderr.strip() else round((time.monotonic() - begin) * 1000)


def command(args):
    con, bad = args.connection, 0
    for agent, name in NAMES.items():
        found, problem = entries(agent)
        if problem:
            bad += 1
            print(f"{name}: not working. {problem}")
            continue
        if not found:
            print(f"{name}: not connected. To connect it: shade connect {agent} --install")
            continue
        if len(found) < len(KINDS):
            bad += 1
            print(f"{name}: {len(KINDS) - len(found)} of {len(KINDS)} parts are missing. To fix it: shade connect {agent} --install")
        speed = runs(found.get("UserPromptSubmit") or next(iter(found.values())))
        if speed is None:
            bad += 1
            print(f"{name}: the Shade program does not start. Install Shade again.")
            continue
        seen = db.state_get(con, "seen:" + agent)
        old = seen and (datetime.now(timezone.utc) - datetime.fromisoformat(seen["when"])).days >= 7
        if seen and old:
            bad += 1
            print(f"{name}: last used {ago(seen['when'])}. If you used {name} since then, restart it and allow the Shade hooks.")
        elif len(found) < len(KINDS):
            continue
        elif seen:
            print(f"{name}: working. Last used {ago(seen['when'])}. Each check takes about {speed} ms.")
        else:
            print(f"{name}: ready, but no chat has used it yet. Restart {name}, allow the Shade hooks and send one message.")
    from shade import others

    for h in others.hosts(con):
        if h["on"]:
            bad += bool(h["problem"])
            print(f"{h['name']}: " + (h["problem"] or ("gets your rules from the line you pasted." if h.get("paste") else "connected. It gets your rules in each new chat.")))
    if db.excluded(con, Path.cwd()):
        bad += 1
        print("You told Shade to leave this folder alone. To use it here: shade include .")
    rows = rules.active(con, ".")
    checked = sum(bool(rules.tests(r)) for r in rows)
    print(f"Rules on here: {len(rows)}. Shade can check {checked} of them by itself.")
    from shade import playbooks

    books = [b for b in playbooks.books(con) if b["on"]]
    if books:
        print(f"Playbooks on: {len(books)}. To read them: shade playbooks")
    else:
        print("No playbooks yet. To make them from your past chats: shade study")
    agent = look.selected(con)
    if db.state_get(con, "look_on", False) and not agent:
        bad += 1
        print("The selected reader is missing. Choose again with shade look on.")
    elif len(rows) > checked and not look.on(con):
        print(f"The other {len(rows) - checked} are reminders only. To have finished pages checked for design: shade look on")
    elif agent and look.on(con):
        last = db.state_get(con, "look-last") or {}
        if last.get("failed"):
            bad += 1
            print(f"The second look failed {ago(last['when'])}. Check {NAMES[agent]} sign-in, version and usage limits.")
        else:
            print(f"The second look is on with {NAMES[agent]}" + (f". Last look {ago(last['when'])}." if last else ", but it has not run yet."))
        if not screen.browser():
            print("It cannot open pages, because it did not find Google Chrome or Chromium.")
    if not db.state_get(con, "gate_on", True):
        bad += 1
        print("Shade is off. To turn it on: shade on")
    if not db.state_get(con, "hear_on", False):
        print("Your agent does not mark your corrections. To turn that on: shade rules hear on")
    if bad:
        sys.exit(1)
