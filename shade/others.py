"""Every agent besides Claude Code and Codex. They have no shared way to run Shade, but each one reads a rules file of its own.

Shade keeps the kept rules in that file, and changes only its own part of it.
"""

import json
import os
import re
import shlex
import shutil
import tempfile
from pathlib import Path

from shade import db

ON, MINE = "others:on", "others:mine"
BEGIN, END = "<!-- shade:begin -->", "<!-- shade:end -->"
MOST = 60  # rules
PART = re.compile(r"\n*" + re.escape(BEGIN) + ".*?" + re.escape(END) + r"\n?", re.S)
# id: name, the command, a folder or app that only this agent makes, the rules file, and if the whole file is Shade's.
AGENTS = {
    "cursor": ("Cursor", ("cursor", "cursor-agent"), ("/Applications/Cursor.app",), ".cursor/hooks.json", False),
    "gemini": ("Gemini CLI", ("gemini",), (), ".gemini/GEMINI.md", False),
    "opencode": ("OpenCode", ("opencode",), (), ".config/opencode/AGENTS.md", False),
    "copilot": ("Copilot CLI", ("copilot",), (), ".copilot/copilot-instructions.md", False),
    "amp": ("Amp", ("amp",), ("~/.config/amp",), ".config/amp/AGENTS.md", False),
    "droid": ("Factory Droid", ("droid",), (), ".factory/AGENTS.md", False),
    "pi": ("Pi", (), ("~/.pi/agent",), ".pi/agent/AGENTS.md", False),
    "goose": ("Goose", (), ("~/.config/goose",), ".config/goose/.goosehints", False),
    "qwen": ("Qwen Code", ("qwen",), (), ".qwen/QWEN.md", False),
    "hermes": ("Hermes", ("hermes",), (), ".hermes/SOUL.md", False),
    "windsurf": ("Windsurf", ("windsurf", "devin"), ("/Applications/Windsurf.app", "~/.codeium/windsurf"), ".devin/rules/shade.md", True),
    "kiro": ("Kiro", ("kiro", "kiro-cli"), ("/Applications/Kiro.app",), ".kiro/steering/shade.md", True),
    "cline": ("Cline", ("cline",), ("~/.cline",), ".cline/rules/shade.md", True),
    "roo": ("Roo Code", (), ("~/.roo",), ".roo/rules/shade.md", True),
}


def file(agent):
    return Path.home() / AGENTS[agent][3]


def here(agent):
    _, commands, places, _, _ = AGENTS[agent]
    return any(shutil.which(c) for c in commands) or any(Path(p).expanduser().exists() for p in places)


def connected(con):
    return [a for a in db.state_get(con, ON, []) if a in AGENTS]


def mine(con):
    return db.state_get(con, MINE, [])


def folder(con):
    return Path(con.execute("pragma database_list").fetchone()[2]).resolve().parent


def plain(con):
    """The one file that any agent can be told to read."""
    return folder(con) / "rules.md"


def line(con):
    path, home = str(plain(con)), str(Path.home())
    return f"Before any work, read {path.replace(home, '~', 1) if path.startswith(home + '/') else path} and follow it."


def text(con):
    """What the agent reads. Only rules for every project, because this file is not tied to one."""
    from shade import playbooks, rules

    if not db.state_get(con, "gate_on", True):
        return ""
    kept = [r["text"] for r in rules.load(con, rules.EVERYWHERE) if r["status"] == "on"][-MOST:]
    books = [b for b in playbooks.books(con) if b["on"] and b["points"]]
    out = []
    if kept:
        out += ["The user confirmed these rules. Follow them unless the request says otherwise.", "", *("- " + t for t in kept)]
    if books:
        shared = playbooks.shared()
        out += [""] * bool(out) + ["Before work of one of these kinds, read its file. It holds what the user already asked for.", ""]
        out += [f"- {b['kind']}: {shared / ('shade-' + b['id']) / 'SKILL.md'}" for b in books]
    return "\n".join(["# Shade: how this user likes work done", "", *out]) if out else ""


# Writing


def write(path, body):
    """Replace a file in one step and keep its permissions."""
    if path.is_symlink():
        path = path.resolve()  # Many people keep these files in a dotfiles folder.
    if path.exists() and not path.is_file():
        raise ValueError(f"{path} is not a regular file.")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        draft = Path(tmp.name)
    try:
        draft.write_text(body, encoding="utf-8")
        draft.chmod(path.stat().st_mode & 0o777 if path.exists() else 0o600)
        os.replace(draft, path)
    finally:
        draft.unlink(missing_ok=True)


def read(path):
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


def block(path, body):
    """Change only the part between the Shade marks."""
    old = read(path)
    if old.count(BEGIN) != old.count(END) or old.count(BEGIN) > 1:
        raise ValueError(f"The Shade marks in {path} are damaged. Remove that part, then try again.")
    rest = PART.sub(lambda m: "\n" if m.start() and m.end() < len(old) else "", old)
    if not body:
        new = rest if not rest or rest.endswith("\n") or not old.endswith("\n") else rest + "\n"
    else:
        new = (rest.rstrip("\n") + "\n\n" if rest.strip() else "") + f"{BEGIN}\n{body}\n{END}\n"
    if new == old:
        return
    if new.strip():
        write(path, new)
    elif path.is_symlink():
        write(path, "")
    else:
        path.unlink(missing_ok=True)


def cursor(con, on):
    """Cursor has no global rules file. It adds the answer of this command to each new chat."""
    path, answer = file("cursor"), folder(con) / "cursor.json"
    own = {"command": shlex.join(["/bin/cat", str(answer)])}
    raw = read(path)
    data = json.loads(raw) if raw.strip() else {"version": 1}
    hooks = data.setdefault("hooks", {}) if isinstance(data, dict) else None
    rows = hooks.get("sessionStart", []) if isinstance(hooks, dict) else None
    if not isinstance(rows, list):
        raise ValueError(f"Shade cannot read {path}. Look for a mistake in that file.")
    if on:
        body = text(con)
        write(answer, json.dumps({"additional_context": body} if body else {}))
    if on != (own in rows):
        hooks["sessionStart"] = [*rows, own] if on else [r for r in rows if r != own]
        if not hooks["sessionStart"]:
            del hooks["sessionStart"]
        if hooks or set(data) - {"version", "hooks"}:
            write(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        else:
            path.unlink(missing_ok=True)
    if not on:
        answer.unlink(missing_ok=True)


def put(con, agent, on=True):
    if agent == "cursor":
        return cursor(con, on)
    path, body = file(agent), text(con) if on else ""
    if agent == "opencode" and body and not PART.sub("", read(path)).strip():
        # Without a file of its own, OpenCode reads the one of Claude Code. Do not take that away.
        claude = Path.home() / ".claude" / "CLAUDE.md"
        if claude.is_file():
            body += f"\n\nAlso read {claude} and follow it."
    if AGENTS[agent][4]:
        if body:
            if agent == "windsurf":
                body = "---\ntrigger: always_on\n---\n" + body
            if read(path) != body + "\n":
                write(path, body + "\n")
        else:
            path.unlink(missing_ok=True)
    else:
        block(path, body)


def link(con, agent, on):
    put(con, agent, on)
    rows = [a for a in connected(con) if a != agent]
    db.state_put(con, ON, rows + [agent] if on else rows)


def sync(con):
    """After a change to the rules. One bad file must not stop the others, or the chat."""
    for agent in connected(con):
        try:
            put(con, agent)
        except (OSError, ValueError):
            continue
    if mine(con):
        try:
            write(plain(con), (text(con) or "There are no Shade rules now.") + "\n")
        except (OSError, ValueError):
            pass


def problem(con, agent):
    """A file that the person or the agent changed after Shade wrote it."""
    if not text(con) and agent != "cursor":
        return ""
    try:
        found = read(file(agent))
        good = str(folder(con) / "cursor.json") in found if agent == "cursor" else bool(found) if AGENTS[agent][4] else BEGIN in found
    except (OSError, ValueError):
        good = False
    return "" if good else "The Shade part is missing. Turn it off and on again."


def known(name):
    """The agent a person means when they type a name."""
    flat = lambda t: re.sub(r"[^a-z0-9]|cli$|code$|agent$", "", t.lower().strip())  # noqa: E731
    names = {"claude": "Claude Code", "codex": "Codex", **{a: v[0] for a, v in AGENTS.items()}}
    want = flat(name)
    return next((a for a, n in names.items() if want and want in (flat(a), flat(n), *map(flat, n.split()))), None)


def add(con, name):
    rows = mine(con)
    if name.casefold() not in (r.casefold() for r in rows):
        db.state_put(con, MINE, rows + [name])
    sync(con)


def forget(con, name):
    db.state_put(con, MINE, [r for r in mine(con) if r != name])
    if not mine(con):
        plain(con).unlink(missing_ok=True)


def hosts(con):
    on = connected(con)
    rows = [dict(id=a, name=AGENTS[a][0], here=here(a) or a in on, on=a in on, part=False, full=False, seen=None,
                 problem=problem(con, a) if a in on else "") for a in AGENTS]
    return rows + [dict(id="mine:" + n, name=n, here=True, on=True, part=False, full=False, seen=None, problem="", paste=line(con))
                   for n in mine(con)]
