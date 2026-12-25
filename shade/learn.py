"""Consent, resumable first-day learning and a private profile in Shade's local database."""

import json
import math
import os
import re
import secrets
import subprocess
import sys
import time
from collections import Counter
from contextlib import closing
from pathlib import Path

from shade import db, hear, look, lookback, reader, rules
from shade.preferences import digest, scope
from shade.records import redact

LIMIT = 480000  # UTF-8 bytes, about 120,000 tokens of English
SECONDS = 600
SLOW = 60  # seconds for one call
PROFILE = "learn:profile"
JOB = "learn:job"
PENDING = "learn:pending:"
SAID = "learn:said"
COMMON = {"about", "could", "does", "from", "have", "just", "like", "make", "please", "should", "that", "then", "there",
          "they", "this", "want", "what", "when", "will", "with", "would", "your"}


class Paused(Exception):
    pass


class InputLimit(Paused):
    pass


def put(con, key, value):
    con.execute("insert or replace into state values(?,?)", (key, json.dumps(value)))


def profile(con):
    return db.state_get(con, PROFILE, {"rules": [], "seeds": [], "approved": []})


def visible(con, group):
    return not any(db.excluded(con, path) for path in group["projects"])


def forget_path(con, root):
    """Drop mixed evidence together when it cannot be separated by folder."""
    def related(path):
        path = Path(path).resolve()
        return path.is_relative_to(root) or Path(root).is_relative_to(path)

    with con:
        con.execute("begin immediate")
        job = db.state_get(con, JOB, {})
        if job.get("status") == "running":
            put(con, JOB, dict(job, status="stopped"))
        state = db.state_get(con, PROFILE)
        if state:
            state["rules"] = [g for g in state["rules"] if not any(map(related, g["projects"]))]
            state["approved"] = [m for m in state["approved"] if not related(m["cwd"])]
            state["seeds"] = [s for s in state["seeds"] if not related(s[1]["cwd"])]
            put(con, PROFILE, state)
            con.execute("delete from state where key='learn:list'")
        put(con, SAID, [s for s in db.state_get(con, SAID, []) if not related(s["cwd"])])
        for key, value in con.execute(
            "select key,value from state where (key glob 'learn:last:*' or key glob 'learn:pending:*') "
            "and value != 'null'"
        ):
            if related(json.loads(value)["cwd"]):
                con.execute("delete from state where key=?", (key,))


def remember_said(con, rows):
    """Each complaint in the person's own words, with the rule it led to. The newest 1,000 stay."""
    if not rows:
        return
    known = {s["id"]: s for s in db.state_get(con, SAID, [])}
    for m, rule in rows:
        known[m["id"]] = dict(id=m["id"], ts=m["ts"], session=m["session"], cwd=m["cwd"], rule=rule, said=m["text"][:300])
    put(con, SAID, sorted(known.values(), key=lambda s: s["ts"])[-1000:])


def _words(text):
    return set(re.findall(r"[a-z]{4,}", text.lower())) - COMMON


def similar(con, turn, most=9):
    """Earlier complaints about work like this one, from other chats."""
    here = digest(turn.agent + ":" + turn.session)
    rows = [(s, _words(s["said"] + " " + s["rule"])) for s in db.state_get(con, SAID, [])
            if s["ts"] < turn.ts and s["session"] != here and not db.excluded(con, s["cwd"])]
    counts = Counter(w for _, words in rows for w in words)
    query = _words(turn.request + " " + turn.final[:3000])
    ranked = sorted(rows, reverse=True, key=lambda r: (
        sum(math.log(len(rows) / counts[w]) for w in r[1] & query) / (5 + len(r[1])) ** 0.5, r[0]["ts"]))
    found = {}
    for s, _ in ranked:
        found.setdefault(s["rule"], dict(rule=s["rule"], they_said=redact(s["said"])[:220]))
        if len(found) == most:
            break
    return list(found.values())


def note(con, turns, line):
    """Add a correction from a live chat, only for a person who chose to learn from chats."""
    if line and len(turns) > 1 and (profile(con)["rules"] or db.state_get(con, JOB)):
        turn = turns[-1]
        m = dict(id=digest(turn.session + ":" + turn.ts), ts=turn.ts, session=digest(turn.agent + ":" + turn.session),
                 cwd=turn.cwd, text=lookback.short(turn.request, 300))
        with con:
            remember_said(con, [(m, line)])


def attach(con, rows):
    groups = {g["kept"]: g for g in profile(con)["rules"] if g.get("kept")}
    return [dict(r, examples=groups[r["id"]]["examples"]) if r["id"] in groups else r for r in rows
            if r["id"] not in groups or (kind(groups[r["id"]]) != "reminder only" and visible(con, groups[r["id"]]))]


def example(m):
    return dict(id=m["id"], session=m["session"], broken=m["before"], accepted=m["accepted"])


def new_group(text) -> dict:
    return dict(rule=text, count=0, projects=[], examples=[], chats=[], last="")


def incorporate(state, groups):
    for item in groups:
        text = item["rule"]
        group = next((g for g in state["rules"] if rules.same(g["rule"], text)), None)
        if group is None:
            group = new_group(text)
            state["rules"].append(group)
        for m in item["messages"]:
            if m.get("anchor"):
                continue
            group["count"] += 1
            group["last"] = max(group["last"], m["ts"])
            if m["session"] not in group["chats"]:
                group["chats"].append(m["session"])
            if m["cwd"] not in group["projects"]:
                group["projects"].append(m["cwd"])
            group["examples"].insert(0, example(m))
        group["examples"].sort(key=lambda e: bool(e.get("accepted")), reverse=True)
        del group["examples"][3:]
    state["rules"].sort(key=lambda g: g["count"], reverse=True)


def kind(group):
    text = group["rule"]
    if rules.tests(dict(text=text, avoid=rules.named(text))):
        return "exact check"
    if group.get("false_stops", 0) >= 2:
        return "reminder only"
    if look.VISUAL.search(text):
        return "page review"
    return "second look"


def show(con):
    job = db.state_get(con, JOB, {})
    if job:
        status = job["status"]
        if status == "running" and job["until"] < time.time():
            status = "interrupted"
        print(f"Learning {status}. Used about {job['used'] // 4:,} input tokens.")
    groups = [g for g in profile(con)["rules"] if visible(con, g)][:lookback.SHOW]
    if not groups:
        print("No repeated correction to offer yet.")
    for i, g in enumerate(groups, 1):
        label = "kept" if g.get("kept") else "off"
        how = kind(g) if look.text_on(con) or kind(g) != "second look" else "reminder"
        print(f"{i}. {g['rule']} ({g['count']} times, {len(g['projects'])} project(s), {how}, {label})")
    if groups:
        db.state_put(con, "learn:list", [g["rule"] for g in groups])
        print("Keep by number with shade learn --keep 1 3. Page review needs shade look on.")
    print("Shade can miss unseen work, taste and decisions outside these chats.")


def keep(con, picks):
    names = db.state_get(con, "learn:list", [])
    if not names and db.state_get(con, "lookback-list"):
        return lookback.keep(con, " ".join(picks))
    numbers = [str(i + 1) for i in range(len(names))] if picks == ["all"] else picks
    if not numbers or any(not n.isdecimal() or not 1 <= int(n) <= len(names) for n in numbers):
        sys.exit("Choose numbers from the last shade learn list.")
    state = profile(con)
    by_name = {g["rule"]: g for g in state["rules"] if visible(con, g)}
    selected = [names[int(n) - 1] for n in dict.fromkeys(numbers)]
    if any(name not in by_name for name in selected):
        sys.exit("The list changed. Run shade learn again.")
    for name in selected:
        group = by_name[name]
        homes = {scope(path) for path in group["projects"]}
        where = homes.pop() if len(homes) == 1 and homes != {scope(Path.home())} else rules.EVERYWHERE
        text = group["rule"]
        rows = rules.load(con, where)
        rule = next((r for r in rows if r["text"] == text), None)
        if rule is None:
            rule = rules.make(where, text, group["last"], "on", rules.named(text))
            rule.update(count=group["count"], chats=len(group["chats"]))
            rows.append(rule)
        rule["status"] = "on"
        rule["reminder"] = kind(group) == "reminder only"
        rules.save(con, where, rows)
        with con:
            con.execute("begin immediate")
            current = profile(con)
            for item in current["rules"]:
                if item["rule"] == text:
                    item["kept"] = rule["id"]
                    put(con, PROFILE, current)
                    break
        print(f'On: "{text}". {rules.promise(rule, look.covers(con, rule))}')


DISPUTE = re.compile(r"\b(?:false (?:positive|alarm)|(?:shade|the (?:reader|review|check|rule)) "
                     r"(?:is |was )?(?:wrong|mistaken|doesn.t apply|does not apply|got it wrong))\b", re.I)


def slot(turn):
    return "learn:last:" + digest(turn.agent + ":" + turn.session)


def remember(con, turn, rows, found):
    """Retain one decision per recent chat, only for rules picked from the profile."""
    ids = [r["id"] for r in rows if r.get("examples")]
    if not ids or not turn.session or not lookback.allowed(con, turn):
        return
    with con:
        con.execute("begin immediate")
        if not db.state_get(con, JOB):
            return
        put(con, slot(turn), dict(request=digest(turn.request), cwd=turn.cwd, ids=ids,
                                  flagged=list(dict.fromkeys(r["id"] for r, _ in found if r)),
                                  edits=len(turn.edits), reply=lookback.excerpt(turn)))
        con.execute("delete from state where rowid in (select rowid from state where key glob 'learn:last:*' "
                    "order by rowid desc limit -1 offset 20)")


def feedback(con, turns, retry):
    """Resolve a decision at the following human turn. Do not learn from an ambiguous reaction."""
    turn = turns[-1]
    key = slot(turn)
    prior = db.state_get(con, key)
    if not prior or prior["cwd"] != turn.cwd or not lookback.allowed(con, turn):
        return ""
    if retry:
        if (prior["request"] == digest(turn.request) and len(turn.edits) == prior["edits"]
                and DISPUTE.search(turn.final)):
            con.execute("update state set value=? where key=? and value=?",
                        (json.dumps(dict(prior, disputed=True)), key, json.dumps(prior)))
            con.commit()
        return ""
    if (len(turns) < 2 or turns[-2].session != turn.session or prior["request"] != digest(turns[-2].request)
            or not lookback.allowed(con, turns[-2])):
        return ""
    marked = hear.marked(turn.final)
    correction = marked[1] if marked else rules.find(turn.request)
    dispute = DISPUTE.search(turn.request) or (prior.get("disputed") and not correction
                                              and not lookback.pushback(turn.request))
    demote = None
    with con:
        con.execute("begin immediate")
        if not con.execute("delete from state where key=? and value=?", (key, json.dumps(prior))).rowcount:
            return ""
        state = profile(con)
        choices = [g for g in state["rules"] if g.get("kept") in prior["ids"] and visible(con, g)]
        if dispute and len(prior["flagged"]) == 1:
            candidates = [g for g in choices if g["kept"] in prior["flagged"]]
            label = "accepted"
        elif correction:
            candidates = [g for g in choices if g["kept"] not in prior["flagged"]
                          and rules.same(g["rule"], correction)]
            label = "broken"
        else:
            return ""
        if len(candidates) != 1:
            return ""
        group = candidates[0]
        group["examples"].insert(0, {"id": digest(key + turn.ts), "session": key.split(":")[-1],
                                     label: prior["reply"]})
        del group["examples"][3:]
        if label == "accepted":
            group["false_stops"] = group.get("false_stops", 0) + 1
            if group["false_stops"] == 2:
                demote = group
        else:
            group["count"] += 1
        put(con, PROFILE, state)
    if demote:
        rules.change(con, turn.cwd, demote["kept"], reminder=True)
        return f'Shade switched "{demote["rule"]}" to a reminder after two mistaken stops.'
    return ""


class Run:
    """Hold the writer lock only during a checkpoint, never while reading files or waiting for an agent."""

    def __init__(self, con, token):
        self.con = con
        self.token = token
        self.full = False

    def current(self):
        job = db.state_get(self.con, JOB, {})
        if job.get("token") != self.token or job["status"] != "running":
            raise Paused("stopped")
        return job

    def check(self):
        job = self.current()
        if time.time() >= job["until"]:
            raise Paused("paused at time limit")
        return job

    def call(self, prompt, again=False):
        with self.con:
            self.con.execute("begin immediate")
            job = self.check()
            job["used"] += len(prompt.encode("utf-8"))
            if job["used"] > LIMIT:
                raise InputLimit("paused at input limit")
            put(self.con, JOB, job)
        try:
            return lookback.answer(prompt, job["agent"], min(SLOW, max(1, job["until"] - time.time())))
        except reader.ERRORS:
            # One slow or broken answer must not end the whole run. Two in a row do.
            if again:
                raise
            return self.call(prompt, again=True)

    def collect(self, key, stamp, messages):
        with self.con:
            self.con.execute("begin immediate")
            self.check()
            for m in messages:
                # A processed ID remains a tombstone when an existing log grows.
                self.con.execute("insert or ignore into state values(?,?)", (PENDING + m["id"], json.dumps(m)))
            if stamp:
                put(self.con, key, stamp)
        if messages and not self.full:
            try:
                self.batch(full=True)
            except InputLimit:
                # Keep scanning locally after the discovery budget is exhausted.
                self.full = True

    def batch(self, full=False):
        rows = self.con.execute(
            "select value from state where key glob 'learn:pending:*' and value != 'null' order by rowid limit ?",
            (lookback.BATCH,),
        ).fetchall()
        if not rows or (full and len(rows) < lookback.BATCH):
            return False
        batch = [json.loads(row[0]) for row in rows]
        self.check()
        state = profile(self.con)
        usable = [m for m in batch if not db.excluded(self.con, m["cwd"])]
        corrections = [m for m in usable if not m["positive"]]
        seeds = [s for s in state["seeds"] if not db.excluded(self.con, s[1]["cwd"])]
        groups, said = [], []
        if corrections:
            # Let one new correction join a known group without recounting its older evidence.
            for g in state["rules"][:lookback.SHOW]:
                if visible(self.con, g):
                    seeds.append((g["rule"], dict(anchor=g["rule"], session=g["chats"][0])))
            groups, _ = lookback.find(corrections, self.call, seeds, said)
            seeds = [s for s in seeds if not s[1].get("anchor")]
        with self.con:
            self.con.execute("begin immediate")
            self.current()
            state = profile(self.con)
            incorporate(state, groups)
            remember_said(self.con, said)
            state["seeds"] = seeds
            state["approved"] = ([m for m in usable if m["positive"]] + state["approved"])[:10]
            put(self.con, PROFILE, state)
            for m in batch:
                put(self.con, PENDING + m["id"], None)
        return True

    def work(self):
        try:
            job = self.check()
            status = "complete"
            try:
                lookback.collect(self.con, job["days"], self.collect, check=self.check)
                while not self.full and self.batch():
                    pass
                if self.full:
                    status = "paused at input limit"
            except InputLimit as error:
                status = str(error)
        except Paused as error:
            status = str(error)
        except reader.ERRORS:
            status = "paused after reader failure. Check sign-in or usage limits"
        except Exception as error:
            status = "paused after " + type(error).__name__
        with self.con:
            self.con.execute("begin immediate")
            job = db.state_get(self.con, JOB, {})
            if job.get("token") == self.token and job["status"] == "running":
                put(self.con, JOB, {**job, "status": status})


def start(con, agent, days):
    path = con.execute("pragma database_list").fetchone()[2]
    if not path or Path(path).stat().st_mode & 0o077:
        sys.exit("Learning needs a private database readable and writable only by you.")
    token = secrets.token_hex(16)
    with con:
        con.execute("begin immediate")
        job = db.state_get(con, JOB, {})
        if job.get("status") == "running" and job["until"] > time.time():
            return print("Already learning. Run shade learn for results or shade learn --stop.")
        put(con, JOB, dict(token=token, status="running", agent=agent, days=days, used=0, until=time.time()+SECONDS))
    try:
        subprocess.Popen([sys.executable, "-m", "shade.learn", path, token],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, cwd=Path(__file__).resolve().parent.parent)
    except OSError:
        db.state_put(con, JOB, {"status": "failed to start", "used": 0})
        sys.exit("Could not start the background reader.")
    print("Learning in the background. Run shade learn for results or shade learn --stop to pause.")


def offer(agent):
    name = reader.NAMES.get(agent, "Claude Code or Codex")
    print("Shade can look for repeated corrections and approvals in past Claude Code and Codex chats on this computer.")
    print(f"After your yes, only selected excerpts go to your own {name} account. Shade hides recognized secrets.")
    print(f"About 5,000 input tokens per batch, about {LIMIT // 4:,} at most per run, up to {SECONDS // 60} minutes. Agent overhead and output cost extra.")
    print("The excerpts hold your message, the reply before it and sometimes a short piece of the change.")
    print("Shade keeps your complaints on this computer, so the second look can compare new work with them.")
    print("Only the rules you pick turn on.")


def command(args):
    con = args.connection
    if getattr(args, "forget", False):
        with con:
            con.execute("pragma secure_delete=on")
            con.execute("delete from state where key glob 'learn:*' or key in ('lookback-list', 'local-import')")
        return print("Forgot the profile and stopped learning. Separately kept rules remain.")
    if getattr(args, "stop", False):
        with con:
            con.execute("begin immediate")
            job = db.state_get(con, JOB, {})
            if job.get("status") == "running":
                put(con, JOB, {**job, "status": "stopped"})
        return print("Learning stopped. An in-flight call may finish. Resume with shade learn --yes.")
    if args.keep:
        return keep(con, args.keep)
    prior = db.state_get(con, JOB, {})
    agent = reader.choose(getattr(args, "reader", None) or prior.get("agent") or db.state_get(con, "look-reader"))
    if getattr(args, "offer", False):
        with con:
            if con.execute("insert or ignore into state values('learn-offered','true')").rowcount:
                offer(agent)
                print("Start with shade learn --yes.")
        return
    if not args.yes and prior:
        show(con)
        return print("Scan new chats or resume with shade learn --yes. Delete the profile with shade learn --forget.")
    offer(agent)
    if not agent:
        sys.exit("Choose an installed Claude Code or Codex reader with --with.")
    if not args.yes:
        if not sys.stdin.isatty():
            sys.exit("To go on, run it again with --yes.")
        if input("Start learning? Type yes to continue. ").strip().lower() != "yes":
            return print("Nothing was read or sent.")
    if args.days is not None and not 1 <= args.days <= 36500:
        sys.exit("Use a positive number of days up to 36500.")
    start(con, agent, args.days if args.days is not None else prior.get("days"))


if __name__ == "__main__":
    os.umask(0o077)
    with closing(db.connect(sys.argv[1])) as connection:
        Run(connection, sys.argv[2]).work()
