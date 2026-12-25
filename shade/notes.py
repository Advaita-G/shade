"""Keep the rules as a plain note in an Obsidian vault, or in any folder.

The note works both ways. A ticked box is a rule that is on. An empty box waits for a yes.
Shade only changes its own lines, and only inside the Shade folder.
"""

import os
import re
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from shade import checks, db
from shade.records import redact

ITEM = re.compile(r"^[-*] (?:\[([ xX])\] )?(.+?)(?:\s+\^([0-9a-f]{6}))?\s*$")
DETAIL = re.compile(r"^\s+- (?:Stopped \d+ times?|You said it again \d+ times?|Last mistake:|The fix:)")
LINK = re.compile(r"\[\[([^\]|#^]+)[^\]]*\]\]")
INTRO = """# Rules for {name}

A ticked box is on. An empty box waits for your yes.
Add a line to add a rule. Delete a line to drop it.
Shade reads this note before each message to Claude Code or Codex.

"""

# "Do not:" once, then bare bullets. Each bullet needs those words to be a rule.
NOT_LIST = re.compile(r"^\s*(?:#+\s*)?(?:\*\*)?(do not|don['\u2019]?t|never)\s*:?\s*(?:\*\*)?\s*:?\s*$", re.I)
BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")


def root(con):
    folder = db.state_get(con, "notes", {}).get("root")
    return Path(folder) if folder and Path(folder).is_dir() else None


def slot(repo):
    from shade.rules import digest

    return "rules-note:" + digest(repo)


def note(con, repo):
    """The note for this project. Two projects with one name get two notes."""
    base = root(con)
    if not base:
        return None
    folder = base / "Shade"
    known = db.state_get(con, slot(repo), {}).get("file")
    if known and Path(known).parent == folder:
        return Path(known)
    if repo == "*":
        return folder / "Everywhere.md"
    name = re.sub(r'[\\/:*?"<>|#^\[\]]', "-", Path(repo).name) or "project"
    first = folder / f"{name}.md"
    if name != "Everywhere" and (not first.exists() or f"project: {_home(repo)}\n" in _read(first)):
        return first
    return folder / f"{name} ({Path(repo).parent.name}).md"


def _home(path):
    return re.sub(rf"^{re.escape(str(Path.home()))}(?=/|$)", "~", str(path))


def _read(path):
    try:
        if path.is_symlink() or path.stat().st_size > 262144:
            return ""
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def pull(con, repo):
    """Take the person's changes from the note."""
    if not root(con):
        return
    for where in (repo, "*"):
        _pull(con, where)


def _pull(con, repo):
    from shade import rules

    path = note(con, repo)
    text = _read(path)
    state = db.state_get(con, slot(repo), {})
    # An empty or missing file is a sync problem, not an order to drop every rule.
    if not text.strip() or rules.digest(text) == state.get("hash"):
        return
    # Wait until the person has stopped typing.
    if 0 <= time.time() - path.stat().st_mtime < 2:
        return
    rows = rules.load(con, repo)
    known = {r["id"]: r for r in rows}
    now, seen = datetime.now(timezone.utc).isoformat(), set()
    for line in _body(text):
        item = ITEM.match(line)
        if not item or DETAIL.match(line):
            continue
        box, words, rule_id = item[1], item[2].strip(), item[3]
        if not 3 <= len(words) <= 160 or not rules.safe(words):
            seen.add(rule_id)
            continue
        rule = known.get(rule_id) or next((r for r in rows if rules.same(r["text"], words)), None)
        ticked = box is None or box in "xX"
        if not rule:
            rule = rules.make(repo, words, now, avoid=rules.named(words))
            rows.append(rule)
        elif rule["text"] != words:
            rule.update(text=words, avoid=rules.named(words))
            rule.pop("fix", None)
        rule["status"] = "on" if ticked else "new"
        seen.add(rule["id"])
    for rule_id in state.get("ids", []):
        if rule_id not in seen and rule_id in known:
            known[rule_id]["status"] = "off"
    rules.save(con, repo, rows)


def _body(text):
    """The lines of the note without its properties and code blocks."""
    lines, inside = text.splitlines(), False
    if lines[:1] == ["---"] and "---" in lines[1:]:
        lines = lines[lines.index("---", 1) + 1 :]
    for line in lines:
        if line.lstrip().startswith("```"):
            inside = not inside
        elif not inside:
            yield line


def _lines(rule):
    out = [f"- [{'x' if rule['status'] == 'on' else ' '}] {rule['text']} ^{rule['id']}"]
    caught, again = rule.get("caught", 0), rule["again"]
    if caught:
        last = rule.get("caught_last", {})
        out.append(
            f"    - Stopped {caught} time{'s' * (caught != 1)}. Last: {last.get('when', '')[:10]} in {last.get('path', '')}"
        )
    if again:
        out.append(f"    - You said it again {again} time{'s' * (again != 1)} after you kept it")
    if rule.get("fix"):
        out.append(f"    - Last mistake: `{rule['fix']['bad'].replace('`', chr(39))}`")
        out.append(f"    - The fix: `{rule['fix']['good'].replace('`', chr(39))}`")
    return out


def push(con, repo):
    """Write Shade's own lines. Everything else in the note stays as it is."""
    from shade import rules

    path = note(con, repo)
    if not path:
        return
    rows = rules.load(con, repo)
    shown = {r["id"]: r for r in rows if r["status"] in ("on", "new")}
    text = _read(path)
    if path.exists() and not text.strip() or path.is_symlink() or path.parent.is_symlink():
        return
    if not text:
        if not shown:
            return
        name = "every project" if repo == "*" else Path(repo).name
        text = f"---\nproject: {_home(repo)}\ntags: [shade]\n---\n" + INTRO.format(name=name)
    out, done, end = [], set(), None
    dropped = {r["id"] for r in rows if r["status"] == "off"}
    for line in text.splitlines():
        if DETAIL.match(line):
            continue
        item = ITEM.match(line)
        rule_id = item and (
            item[3] or next((i for i, r in shown.items() if r["text"] == item[2].strip()), None)
        )
        if rule_id in dropped or rule_id in done:
            continue
        if rule_id in shown:
            out.extend(_lines(shown[rule_id]))
            done.add(rule_id)
            end = len(out)
        else:
            out.append(line)
    new = [line for i, r in shown.items() if i not in done for line in _lines(r)]
    end = len(out) if end is None else end
    out[end:end] = new
    fresh = "\n".join(out).rstrip("\n") + "\n"
    if fresh != text or not path.exists():
        _write(path, fresh)
    db.state_put(
        con,
        slot(repo),
        {"repo": repo, "file": str(path), "hash": rules.digest(fresh), "ids": list(shown)},
    )


def _write(path, text):
    path.parent.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, prefix=".shade-", delete=False, encoding="utf-8") as tmp:
        tmp.write(text)
    try:
        os.chmod(tmp.name, path.stat().st_mode & 0o777 if path.exists() else 0o644)
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def linked(con, text):
    """A rule can point to a longer note, such as [[API style]]. Send its first part too."""
    base = root(con) if "[[" in text else None
    if not base:
        return ""
    out = ""
    for name in LINK.findall(text)[:2]:
        path = _locate(con, base, name.strip())
        body = " ".join(" ".join(_body(_read(path))).split()) if path else ""
        if body and redact(body) == body and not re.search(r"ignore (?:all|previous)|system prompt", body, re.I):
            out += f"\n  From the note {name.strip()}: {body[:600]}"
    return out


def _locate(con, base, name):
    cached = db.state_get(con, "notes-link:" + name)
    if cached and Path(cached).is_file() and Path(cached).is_relative_to(base):
        return Path(cached)
    wanted = Path(name).name.lower() + ".md"
    for path in _markdown(base, 20000):
        if path.name.lower() == wanted:
            db.state_put(con, "notes-link:" + name, str(path))
            return path


def _markdown(base, most):
    count = 0
    for folder, folders, files in os.walk(base):
        folders[:] = sorted(f for f in folders if not f.startswith(".") and f != "node_modules")
        for name in sorted(files):
            if name.lower().endswith(".md"):
                count += 1
                if count > most:
                    return
                yield Path(folder) / name


def gather(con, repo, source):
    """Find rules in notes the person already has. Each one still needs a yes."""
    from shade import rules

    paths = [source] if source.is_file() else list(_markdown(source, 300))
    base = root(con)
    rows, fresh = rules.load(con, repo), []
    now = datetime.now(timezone.utc).isoformat()
    for path in paths:
        if base and (base / "Shade") in path.parents:
            continue
        lead = ""
        for line in _body(_read(path)):
            head, bullet = NOT_LIST.match(line), BULLET.match(line)
            if head:
                lead = head[1].capitalize()
                continue
            if line.strip() and not bullet and not line.startswith((" ", "\t")):
                lead = ""
            words = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?", "", line).strip()
            words = re.sub(r"\*\*|__|(?:\s+\^[\w-]+)$", "", words).strip(" .")
            if lead and bullet and not checks.BAD.match(words):
                words = f"{lead} {words[:1].lower() if words[1:2].islower() else words[:1]}{words[1:]}"
            if not 3 <= len(words) <= 160 or words.startswith(("#", "|", ">")) or "](" in words or not rules.safe(words):
                continue
            avoid = rules.named(words)
            if not rules.find(words) and not checks.build(words):
                continue
            if any(rules.same(r["text"], words) for r in rows + fresh):
                continue
            fresh.append(rules.make(repo, words, now, avoid=avoid))
    # The ones Shade can check come first. Fifty is enough to read.
    fresh = sorted(fresh, key=lambda r: not rules.tests(r))[:50]
    if fresh:
        rules.save(con, repo, rows + fresh)
    return fresh


def command(args):
    from shade import rules

    con, repo = args.connection, rules.scope(".")
    if args.action == "off":
        con.execute("delete from state where key='notes' or key like 'notes-link:%' or key like 'rules-note:%'")
        con.commit()
        print("Shade no longer reads or writes notes. The notes stay where they are, and so do your rules.")
        return
    if args.action in ("link", "import"):
        if len(args.value) != 1:
            sys.exit(f"Use: shade notes {args.action} PATH")
        path = Path(args.value[0]).expanduser().resolve()
        if args.action == "link":
            if not path.is_dir():
                sys.exit("Choose a folder that exists, such as your Obsidian vault.")
            con.execute("delete from state where key like 'rules-note:%' or key like 'notes-link:%'")
            db.state_put(con, "notes", {"root": str(path)})
            for where in (repo, "*"):
                if note(con, where).exists():
                    _pull(con, where)
                push(con, where)
            kind = "Obsidian vault" if (path / ".obsidian").is_dir() else "folder"
            print(f"Linked to the {kind} {_home(path)}. Your rules are in its Shade folder.")
            print("Tick a box to turn a rule on. Shade reads the note before each message.")
            return
        if not path.exists():
            sys.exit("That note does not exist.")
        pull(con, repo)
        fresh = gather(con, repo, path)
        print(f"Found {len(fresh)} possible rules. None is on yet.")
        for rule in fresh:
            print(f"  {rule['id']}  {rule['text']}  ({'can check' if rules.tests(rule) else 'reminder only'})")
        if fresh:
            print("Keep them with shade rules keep ID, or all with shade rules keep all.")
        return
    base = root(con)
    if not base:
        print("No notes linked. Run shade notes link PATH with your Obsidian vault or any folder.")
        return
    pull(con, repo)
    print(f"Linked to {_home(base)}. This project's note: {_home(note(con, repo))}")
