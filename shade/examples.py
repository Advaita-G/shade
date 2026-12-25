"""Work the person approved. The agent opens the closest one before it starts something similar."""

import sys
from datetime import datetime, timezone
from pathlib import Path

from shade import db
from shade.preferences import digest
from shade.records import SENSITIVE_PATH
from shade.retrieve import tokens

KEY = "examples:*"
LIMIT = 100
COMMON = set("new page file work good best approved example design app site build create add change update fix".split())


def load(con):
    return db.state_get(con, KEY, {}).get("rows", [])


def save(con, rows):
    db.state_put(con, KEY, {"repo": "*", "rows": rows[-LIMIT:]})


def words(text):
    # "pages" and "page" are the same kind of work.
    return {t[:-1] if len(t) > 3 and t.endswith("s") else t for t in tokens(text)}


def add(con, path, about):
    from shade.rules import safe

    place = Path(path).expanduser().resolve()
    about = " ".join(about.split())
    if not place.exists():
        raise ValueError("That file or folder does not exist.")
    if SENSITIVE_PATH.search(str(place)) or db.excluded(con, str(place)):
        raise ValueError("Shade does not use private or excluded paths.")
    if not 3 <= len(about) <= 200 or not safe(about):
        raise ValueError("Say what it is and what is good about it, in 3 to 200 characters. No links or secrets.")
    if not words(about) - COMMON:
        raise ValueError("Name the kind of work, such as landing page, reel or cold email.")
    row = dict(id=digest(str(place))[:6], path=str(place), about=about, added=datetime.now(timezone.utc).isoformat())
    save(con, [r for r in load(con) if r["id"] != row["id"]] + [row])
    return row


def closest(con, request, limit=2):
    """Match on the kind of work. No match means no reminder."""
    asked, found = words(request), []
    for row in load(con):
        shared = words(row["about"]) & asked
        if shared - COMMON and Path(row["path"]).exists() and not db.excluded(con, row["path"]):
            found.append((len(shared - COMMON), len(shared), row["added"], row))
    found.sort(key=lambda item: item[:3], reverse=True)
    return [item[3] for item in found[:limit]]


def cue(con, repo, session, request):
    slot = "examples-sent:" + session
    sent = (db.state_get(con, slot) if session else None) or {"ids": []}
    rows = [r for r in closest(con, request) if r["id"] not in sent["ids"]]
    if not rows:
        return ""
    if session:
        db.state_put(con, slot, {"repo": repo, "ids": sent["ids"] + [r["id"] for r in rows]})
    return (
        "Shade: The person approved this earlier work. If you are about to make something of the same kind, open it "
        "first and match its level of finish. You may reuse its working parts. Do not reuse its main idea, story, scene "
        "or look: this request needs its own. "
        "What the request says comes first.\n" + "\n".join(f"- {r['path']}: {r['about']}" for r in rows)
    )


def command(args):
    con = args.connection
    try:
        if args.action == "add":
            if len(args.value) < 2:
                raise ValueError('Use: shade examples add PATH "landing page, big photo and clear type"')
            row = add(con, args.value[0], " ".join(args.value[1:]))
            return print(f"Saved {row['id']}. Your agent will open it before similar work.")
        if args.action == "drop":
            rows = [r for r in load(con) if r["id"] not in args.value]
            if len(rows) == len(load(con)):
                raise ValueError("No example with that ID. Run shade examples to see the list.")
            save(con, rows)
            return print("Dropped. The file itself is unchanged.")
    except ValueError as error:
        sys.exit(str(error))
    for r in load(con):
        print(f"  {r['id']}  {r['about']}  {r['path']}" + ("" if Path(r["path"]).exists() else "  (missing)"))
    if not load(con):
        print('No examples yet. Add work you like: shade examples add PATH "landing page, big photo and clear type"')
