"""What the app shows and changes besides playbooks: the agents, the rules, the page check and the settings."""

import contextlib
import io
import re
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from shade import connect, db, doctor, look, others, playbooks, reader, rules, update

WELCOMED = "app:welcomed"
DAYS = 14
COUNTS = ("messages", "corrections", "stops", "looks", "sent")
TEMP = {str(Path(p).resolve()) for p in (tempfile.gettempdir(), "/tmp", "/private/tmp", "/var/tmp")}


class Refused(Exception):
    """A plain sentence for the person."""


# What the page can see


def state(con):
    return dict(
        welcomed=bool(db.state_get(con, WELCOMED)),
        hosts=[host(con, agent) for agent in reader.NAMES] + others.hosts(con),
        rules=listed(con),
        days=days(con),
        look=checks(con),
        settings=dict(
            hear=bool(db.state_get(con, "hear_on", False)),
            paused=not db.state_get(con, "gate_on", True),
            updates="off" if db.state_get(con, update.OFF) else "ask" if db.state_get(con, update.ASK) else "on"),
    )


def host(con, agent):
    found, problem = doctor.entries(agent)
    seen = db.state_get(con, "seen:" + agent) or {}
    try:
        here = db.agent_home(agent).is_dir()
    except ValueError:
        here = False
    return dict(id=agent, name=reader.NAMES[agent], full=True, here=here or bool(reader.choose(agent)), on=len(found) == len(doctor.KINDS) and not problem,
                part=0 < len(found) < len(doctor.KINDS), problem=problem, seen=seen.get("when"))


def gone(repo):
    """A test folder, or a project that is not there now. Its rules would only confuse here."""
    path = Path(repo)
    return not path.is_dir() or any(str(p) in TEMP for p in (path, *path.parents))


def listed(con):
    """Every rule and every note that still counts, newest first."""
    out, home = [], str(Path.home())
    oldest = (datetime.now(timezone.utc) - timedelta(days=rules.KEEP_DAYS)).isoformat()
    for where in rules.homes(con, home):
        everywhere = where == rules.EVERYWHERE
        if not everywhere and (gone(where) or db.excluded(con, where)):
            continue
        for r in rules.load(con, where):
            if r["status"] not in ("on", "new", "off") or (r["status"] == "new" and r["last"] < oldest):
                continue
            how = "remind" if r.get("soft") else "stop" if rules.tests(r) else "look" if look.covers(con, r) else "remind"
            out.append(dict(
                id=r["id"], text=r["text"], status=r["status"], everywhere=everywhere,
                where="" if everywhere or where == home else Path(where).name, how=how, count=r["count"], again=r["again"],
                caught=r.get("caught", 0), last=r["last"], said=[t for t in r.get("examples") or [] if t != r["text"]][-3:]))
    return sorted(out, key=lambda r: r["last"], reverse=True)


def days(con):
    """One row for each of the last days, oldest first. Counts only."""
    today = datetime.now().date()
    out = {(today - timedelta(days=n)).isoformat(): dict.fromkeys(COUNTS, 0) for n in range(DAYS - 1, -1, -1)}
    for key, value in con.execute("select key, value from state where key like 'day:%'"):
        _, day, name = key.split(":")
        if day in out and name in COUNTS:
            out[day][name] = int(value)
    return [dict(day=day, **row) for day, row in out.items()]


def checks(con):
    last = db.state_get(con, "look-last") or {}
    return dict(on=look.on(con), text=bool(db.state_get(con, "look_text", False)), agent=look.selected(con),
                used=db.state_get(con, "look:" + datetime.now().date().isoformat(), 0), most=look.DAY,
                last=last.get("when"), failed=bool(last.get("failed")), browser=bool(look.screen.browser()))


# What each button does


def clean(text):
    text = " ".join(str(text or "").split())
    if not 3 <= len(text) <= 160:
        raise Refused("Write 3 to 160 letters.")
    if not rules.safe(text):
        raise Refused("A rule cannot hold a link, an email, a file path or a password.")
    return text


def add(con, body):
    text = clean(body.get("text"))
    rows = rules.load(con, rules.EVERYWHERE)
    if any(r["status"] == "on" and rules.same(r["text"], text) for r in rows):
        raise Refused("You already have that rule.")
    rows = [r for r in rows if not rules.same(r["text"], text)]
    rules.save(con, rules.EVERYWHERE, rows + [rules.make(rules.EVERYWHERE, text, rules._stamp(), "on", rules.named(text))])


def rule(con, body):
    """Keep it, drop it, bring it back, or change its words."""
    home, name = str(Path.home()), str(body.get("id"))
    try:
        if "text" in body:
            text = clean(body["text"])
            rules.change(con, home, name, text=text, avoid=rules.named(text))
        elif body.get("to") == "new":
            rules.change(con, home, name, status="new")
        elif body.get("to") in ("on", "off"):
            rules.decide(con, home, name, body["to"], bool(body.get("everywhere")))
        else:
            raise Refused("Shade does not know that button.")
    except ValueError:
        raise Refused("That rule changed somewhere else. Reload the page.") from None


def link(con, body):
    """Put the Shade hooks in the agent's own settings, or take them out."""
    agent, on = body.get("agent"), bool(body.get("on"))
    if str(agent).startswith("mine:") and not on:
        others.forget(con, agent[5:])
        return playbooks.install(con) and None
    if agent in others.AGENTS:
        try:
            others.link(con, agent, on)
        except (ValueError, OSError, UnicodeError) as error:
            raise Refused(f"{others.AGENTS[agent][0]} did not change. {error}") from None
        playbooks.install(con)
        return
    if agent not in reader.NAMES:
        raise Refused("Shade does not know that agent.")
    path = con.execute("pragma database_list").fetchone()[2]
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            connect.update(SimpleNamespace(agent=agent, install=on, remove=not on, db=path))
    except (ValueError, OSError) as error:
        raise Refused(f"{reader.NAMES[agent]} did not change. {error}") from None
    except SystemExit as error:
        raise Refused(f"{reader.NAMES[agent]} did not change. {error}") from None


def link_all(con, _):
    """One yes for every agent on this computer. One that fails does not stop the rest."""
    failed = []
    for h in state(con)["hosts"]:
        if h["here"] and not h["on"]:
            try:
                link(con, dict(agent=h["id"], on=True))
            except Refused as error:
                failed.append(str(error))
    return dict(failed=failed)


def named(con, body):
    """An agent the person typed. A known one is connected, and any other gets a line to paste."""
    name = " ".join(str(body.get("name", "")).split())
    if not re.fullmatch(r"\w[\w .+'-]{1,29}", name):
        raise Refused("Write the name of your agent.")
    agent = others.known(name)
    if agent:
        if agent in reader.NAMES and not host(con, agent)["here"]:
            raise Refused(f"Shade did not find {reader.NAMES[agent]} on this computer. Install it, then try again.")
        link(con, dict(agent=agent, on=True))
        return dict(id=agent)
    others.add(con, name)
    playbooks.install(con)
    return dict(id="mine:" + next(n for n in others.mine(con) if n.casefold() == name.casefold()))


def check(con, body):
    """Start the real hook once with an empty message."""
    agent = body.get("agent")
    if agent not in reader.NAMES:
        raise Refused("Shade does not know that agent.")
    name, (found, problem) = reader.NAMES[agent], doctor.entries(agent)
    if problem:
        raise Refused(problem)
    if len(found) < len(doctor.KINDS):
        raise Refused(f"{name} is not fully connected. Turn it on again.")
    speed = doctor.runs(found["UserPromptSubmit"])
    if speed is None:
        raise Refused(f"Shade does not start inside {name}. Turn it off and on again.")
    return dict(ms=speed)


def looks(con, body):
    if "on" in body:
        agent = reader.choose(body.get("agent") or db.state_get(con, "look-reader"))
        if body["on"] and not agent:
            raise Refused("Shade needs Claude Code or Codex on this computer.")
        if body["on"]:
            db.state_put(con, "look-reader", agent)
        db.state_put(con, "look_on", bool(body["on"]))
    if "text" in body:
        db.state_put(con, "look_text", bool(body["text"]))


def settings(con, body):
    if "hear" in body:
        db.state_put(con, "hear_on", bool(body["hear"]))
    if "paused" in body:
        db.state_put(con, "gate_on", not body["paused"])
        others.sync(con)
    if body.get("updates") in ("on", "ask", "off"):
        db.state_put(con, update.OFF, body["updates"] == "off")
        db.state_put(con, update.ASK, body["updates"] == "ask")
    if "welcomed" in body:
        db.state_put(con, WELCOMED, bool(body["welcomed"]))


def newest(con, _):
    """Look for a new version now, because the person asked."""
    try:
        found = update.newest()["version"]
    except update.ERRORS as error:
        raise Refused(str(error)) from None
    if not update.newer(found):
        return dict(newest=True)
    update.start(con, "install")
    return dict(version=found)


ACTS = {"rule-add": add, "rule": rule, "link": link, "link-all": link_all, "named": named, "check": check, "look": looks, "set": settings, "newest": newest}
