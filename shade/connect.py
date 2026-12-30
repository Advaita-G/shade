"""Merge only Shade's three user hook entries. Host trust stays with the user."""

import json
import os
import shlex
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path

from shade import db
from shade.records import unique_keys

KINDS = ("UserPromptSubmit", "PreToolUse", "Stop", "SessionStart", "SubagentStart")
TOOLS = {"claude": "Edit|Write|MultiEdit|NotebookEdit|Bash", "codex": "apply_patch|Bash"}


WAIT = 120  # seconds for the second look at the end of a turn


def check_runtime():
    result = subprocess.run(
        [sys.executable, "-I", "-c", "import shade.cli; print(shade.cli.__file__)"],
        capture_output=True,
        text=True,
        timeout=5,
    )
    if (
        result.returncode
        or Path(result.stdout.strip()).resolve() != Path(__file__).with_name("cli.py").resolve()
    ):
        raise ValueError("Run the installed shade executable from a persistent environment.")


def update(args):
    agent = args.agent
    root = db.agent_home(agent)
    path = root / ("settings.json" if agent == "claude" else "hooks.json")
    if path.is_symlink() or path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
        raise ValueError("Use an absolute local configuration directory and a regular settings file.")
    original = path.read_bytes() if path.exists() else None
    settings = json.loads(original, object_pairs_hook=unique_keys) if original is not None else {}
    if not isinstance(settings, dict) or not isinstance(settings.get("hooks", {}), dict):
        raise ValueError("Expected a settings object with a hooks object.")
    hooks = settings.setdefault("hooks", {})
    runtime = [
        "/usr/bin/nice",
        "-n",
        "12",
        sys.executable,
        "-I",
        "-m",
        "shade.cli",
        "--db",
        str(Path(args.db or db.DEFAULT).resolve()),
        "hook",
        agent,
        "--live",
    ]
    present, renewed = 0, False
    for kind in KINDS:
        entries = hooks.get(kind, [])
        if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
            raise ValueError("Expected a list of hook entries.")
        command = shlex.join(runtime + (["--track"] if kind == "Stop" else []))
        own = {"hooks": [{"type": "command", "command": command, "timeout": WAIT if kind == "Stop" else 4}]}
        if kind == "PreToolUse":
            own = {"matcher": TOOLS[agent], **own}
        elif kind == "SessionStart":
            own = {"matcher": "compact", **own}
        # Before 0.7 this entry had a shorter time limit.
        short = json.loads(json.dumps(own).replace(f'"timeout": {WAIT}', '"timeout": 4'))
        if kind == "Stop" and short in entries and own not in entries:
            if args.install:
                entries[entries.index(short)] = own
                renewed = True
            elif args.remove:
                entries[entries.index(short)] = own
            else:
                continue
        if entries.count(own) > 1 or any(
            e != own and "shade" in json.dumps(e).lower() and "hook " + agent in json.dumps(e)
            for e in entries
        ):
            raise ValueError(
                "A different Shade hook is present. Resolve the duplicate in the host first."
            )
        if own in entries:
            present += 1
            if args.remove:
                entries.remove(own)
                if not entries:
                    del hooks[kind]
        elif args.install:
            hooks[kind] = entries + [own]
    if args.install and (present < len(KINDS) or renewed) or args.remove and present:
        if args.install:
            check_runtime()
        if not hooks:
            settings.pop("hooks")
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=root, delete=False) as tmp:
            draft = Path(tmp.name)
        try:
            draft.write_text(json.dumps(settings, indent=2, allow_nan=False) + "\n")
            if path.is_symlink() or (path.read_bytes() if path.exists() else None) != original:
                raise ValueError("Settings changed during installation. Retry from the latest file.")
            if original is not None:
                draft.chmod(path.stat().st_mode & 0o777)
            os.replace(draft, path)
        finally:
            draft.unlink(missing_ok=True)
        present = len(KINDS) if args.install else 0
    print(f"{agent} {present}/{len(KINDS)} Shade hooks configured in {path}.")
    if args.install:
        with closing(db.connect(args.db)) as con:
            if db.state_get(con, "hear_on") is None:
                db.state_put(con, "hear_on", True)
    from shade import playbooks

    if args.install or args.remove:
        with closing(db.connect(args.db)) as con:
            db.state_put(con, "play:off:" + agent, bool(args.remove))
            playbooks.install(con)
    if args.install:
        from shade import app

        try:
            made = app.icon()
        except OSError:
            made = None
        print("To see Shade, " + (f"open {made}, or " if made else "") + 'type "open shade" in a chat.')
    if present:
        name = "Claude Code" if agent == "claude" else "Codex"
        print(f"It works in every project. Restart {name}. If it asks about the Shade hooks, allow them.")
        print(f"Shade adds the rules you keep, and short hints, to your {name} chats. It sends nothing else.")
        print(f"{name} ends a reply with one line when you corrected it. Turn that off: shade rules hear off")


def other(args):
    """The agents that only read a rules file."""
    from shade import others, playbooks

    name = others.AGENTS[args.agent][0]
    with closing(db.connect(args.db)) as con:
        if args.install or args.remove:
            others.link(con, args.agent, args.install)
            playbooks.install(con)
        on = args.agent in others.connected(con)
    print(f"{name}: " + (f"connected. It gets your rules in each new chat, from {others.file(args.agent)}." if on else "not connected."))


def everything(args):
    """Every agent on this computer, with one command. One that fails does not stop the rest."""
    from shade import desk, others, playbooks

    failed = []
    with closing(db.connect(args.db)) as con:
        if args.install:
            failed = desk.link_all(con, {})["failed"]
        elif args.remove:
            for h in desk.state(con)["hosts"]:
                if h["on"] or h["part"]:
                    try:
                        desk.link(con, dict(agent=h["id"], on=False))
                    except desk.Refused as error:
                        failed.append(str(error))
            playbooks.install(con)
        rows = [h for h in desk.state(con)["hosts"] if h["here"]]
        pasted = others.mine(con)
    for h in rows:
        print(f"{h['name']}: {'connected' if h['on'] else 'not connected'}.")
    if args.install and not failed:
        print("Restart your agents. If one asks about the Shade hooks, allow them.")
    if pasted and args.remove:
        failed.append("Remove the Shade line you pasted in: " + ", ".join(pasted))
    if failed:
        sys.exit("\n".join(failed))


def command(args):
    from shade import others

    try:
        (everything if args.agent == "all" else other if args.agent in others.AGENTS else update)(args)
    except (OSError, ValueError, subprocess.TimeoutExpired, RecursionError) as error:
        sys.exit(str(error))
