"""One locally enrolled work item per fresh host session. No inference from silence."""

import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from shade import db, outcomes, preferences
from shade.records import SENSITIVE_PATH, instant, unique_keys

HOSTS = ("claude", "codex")
OBSERVED = ("clean", "repeat", "other")
RESULTS = (*OBSERVED, "unknown", "abandoned")
BAD = ("unnecessary", "wrong")
HINTS = ("useful", *BAD, "unknown")
RETRIES = ("valid", *BAD, "unknown")
COMPLETE = ("answered", "rechecked", "unresolved")


def start(con, repo, agent, opportunity, prompt):
    import secrets

    if (
        not prompt
        or len(prompt) > 32000
        or SENSITIVE_PATH.search(str(Path.cwd().resolve()))
        or db.excluded(con, Path.cwd())
        or not db.state_get(con, "gate_on", True)
    ):
        raise ValueError("Provide a nonempty brief in an enabled project.")
    with con:
        con.execute("begin immediate")
        if con.execute(
            "select 1 from pilot_tasks where repo=? and result is null and stage in ('pending','matched','retry')",
            (repo,),
        ).fetchone():
            raise ValueError("Finish the current work item first. See shade pilot status.")
        con.execute(
            "insert or ignore into state values('pilot-participant',?)",
            (json.dumps(secrets.token_hex(16)),),
        )
        key = secrets.token_hex(6)
        con.execute(
            """insert into pilot_tasks(id,repo,agent,started,guided,opportunity,brief)
               values(?,?,?,?,?,?,?)""",
            (
                key,
                repo,
                agent,
                datetime.now(timezone.utc).isoformat(),
                secrets.randbelow(2),
                opportunity,
                preferences.digest(prompt),
            ),
        )
    print("Enrolled", key, "for", agent, "in this project. Send the exact brief in a fresh session.")


def lookup(con, repo, agent, event, prompt):
    sid = outcomes.session(agent, event)
    if not sid:
        return None
    row = con.execute("select * from pilot_tasks where session=?", (sid,)).fetchone()
    if row:
        return row
    row = con.execute(
        """select * from pilot_tasks where repo=? and agent=? and session is null
                        and result is null and brief=?""",
        (repo, agent, preferences.digest(prompt.strip())),
    ).fetchone()
    if row and not db.state_get(con, "offer:" + sid):
        return row


def submit(con, item, event, prompt):
    if item["session"]:
        return ""
    repo, agent = item["repo"], item["agent"]
    cue = ""
    lesson = None
    if item["guided"]:
        row, cue = preferences.advice(con, repo, prompt, derived=True)
        lesson = row["id"] if row else None
    with con:
        bound = con.execute(
            """update pilot_tasks set session=?,attempt=?,stage='matched',hint=?,lesson=?,guidance=?
                             where id=? and session is null and result is null""",
            (
                outcomes.session(agent, event),
                outcomes.attempt(agent, event),
                "unknown" if cue else "none",
                lesson,
                cue,
                item["id"],
            ),
        ).rowcount
    return cue if bound else ""


def observe(con, item, event, turns, repo, inspect):
    if (
        not item["session"]
        or item["result"]
        or item["repo"] != repo
        or len(turns) != 1
        or item["stage"] not in ("matched", "retry")
    ):
        return
    turn = turns[0]
    sent = instant(turn.ts)
    if (
        not turn.interactive
        or not turn.human
        or turn.automated
        or sent is None
        or not instant(item["started"]) - 1 <= sent <= datetime.now(timezone.utc).timestamp() + 1
        or not turn.final.strip()
        or preferences.digest(turn.request.strip()) != item["brief"]
        or (item["attempt"] and item["attempt"] != outcomes.attempt(item["agent"], event))
        or any(
            SENSITIVE_PATH.search(e.path) or db.excluded(con, Path(turn.cwd) / e.path)
            for e in turn.edits
        )
    ):
        return
    recheck = item["stage"] == "retry"
    if bool(event.get("stop_hook_active")) != recheck:
        return
    reason = ""
    stage = "answered"
    if item["guided"]:
        _, issues = inspect(con, repo, turn, True)
        if recheck:
            stage = "unresolved" if issues else "rechecked"
        elif issues:
            reason = issues[0]
            stage = "retry"
    guidance = item["guidance"] or ""
    if reason:
        reason = "Shade: " + reason
        guidance = (guidance + "\n" + reason).strip()
    with con:
        changed = con.execute(
            """update pilot_tasks set stage=?, retry=?, guidance=?
                               where id=? and stage=? and result is null""",
            (stage, "unknown" if reason else item["retry"], guidance, item["id"], item["stage"]),
        ).rowcount
    if changed and reason:
        return {"decision": "block", "reason": reason}


def close(con, repo, args):
    with con:
        con.execute("begin immediate")
        row = con.execute(
            "select * from pilot_tasks where id=? and repo=? and result is null", (args.id, repo)
        ).fetchone()
        if not row:
            raise ValueError("No such open work item in this project.")
        hint, retry = args.hint or row["hint"], args.retry or row["retry"]
        cell = [
            row["agent"],
            row["guided"],
            row["opportunity"],
            row["stage"],
            hint,
            retry,
            args.result,
            1,
        ]
        if (
            (args.hint and row["hint"] == "none")
            or (args.retry and row["retry"] == "none")
            or not valid(cell)
        ):
            raise ValueError(
                "The verdict needs a completed human task and matching interventions. Use unknown for missing evidence."
            )
        con.execute(
            "update pilot_tasks set hint=?,retry=?,result=?,guidance=null where id=?",
            (hint, retry, args.result, args.id),
        )
    print("Closed", args.id, args.result)


def valid(cell):
    if not isinstance(cell, list) or len(cell) != 8:
        return False
    agent, guided, opp, stage, hint, retry, result, n = cell
    return (
        agent in HOSTS
        and type(guided) is int
        and guided in (0, 1)
        and type(opp) is int
        and opp in (0, 1)
        and type(n) is int
        and 1 <= n <= 1_000_000
        and result in RESULTS
        and (opp or result != "repeat")
        and stage in ("pending", "matched", "retry", *COMPLETE)
        and hint in ("none", *HINTS)
        and retry in ("none", *RETRIES)
        and (guided or hint == retry == "none")
        and (stage != "pending" or hint == "none")
        and ((stage in ("retry", "rechecked", "unresolved")) == (retry != "none"))
        and (
            stage in COMPLETE
            or (result not in OBSERVED and hint in ("none", "unknown") and retry in ("none", "unknown"))
        )
    )


def export(con):
    person = db.state_get(con, "pilot-participant")
    days = set()
    cells = Counter()
    for row in con.execute("select * from pilot_tasks"):
        if row["result"] in OBSERVED:
            days.add(row["started"][:10])
        cells[
            row["agent"],
            row["guided"],
            row["opportunity"],
            row["stage"],
            row["hint"],
            row["retry"],
            row["result"] or "unknown",
        ] += 1
    return dict(
        format=1, participant=person, days=len(days), cells=[[*k, n] for k, n in sorted(cells.items())]
    )


def read(path):
    if not path.is_file() or path.stat().st_size > 256000:
        raise ValueError("Expected a small local pilot export.")
    data = json.loads(path.read_text(), object_pairs_hook=unique_keys)
    if (
        not isinstance(data, dict)
        or set(data) != {"format", "participant", "days", "cells"}
        or type(data["format"]) is not int
        or data["format"] != 1
        or not isinstance(data["participant"], str)
        or not re.fullmatch("[0-9a-f]{32}", data["participant"])
        or type(data["days"]) is not int
        or not isinstance(data["cells"], list)
        or not all(valid(c) for c in data["cells"])
        or len({tuple(c[:-1]) for c in data["cells"]}) != len(data["cells"])
    ):
        raise ValueError("Invalid pilot export.")
    judged = sum(c[-1] for c in data["cells"] if c[-2] in OBSERVED)
    if not (int(bool(judged)) <= data["days"] <= judged):
        raise ValueError("Inconsistent pilot dates.")
    return data


def counts(cells):
    c = Counter()
    for host, g, opp, stage, hint, retry, result, n in cells:
        judged = result in OBSERVED
        c["verified"] += n * judged
        c["total"] += n
        c["opps", g] += n * opp
        c["judged", g] += n * opp * judged
        c["repeat", g] += n * (result == "repeat")
        if not g:
            continue
        bad = hint in BAD or retry in BAD
        c["guided"] += n
        c["bad"] += n * bad
        c["adverse"] += n * (bad or stage not in COMPLETE or "unknown" in (hint, retry))
        c["valid"] += n * (retry == "valid")
        c["retries"] += n * (retry != "none")
        c["unresolved"] += n * (stage == "unresolved")
        c["useful"] += n * (hint == "useful")
        c["hints"] += n * (hint != "none")
        quiet = stage in COMPLETE and hint == retry == "none"
        c["quiet"] += n * quiet
        c["missed"] += n * (quiet and result == "repeat")
        c["missing"] += n * (stage not in COMPLETE)
    return c


def report(exports):
    def percent(a, b):
        return f"{a / b:.2%}" if b else "unmeasured"

    if len({e["participant"] for e in exports}) != len(exports):
        raise ValueError("Duplicate participant. Use one current export per person.")
    exports = [e for e in exports if e["cells"]]
    cells = [cell for e in exports for cell in e["cells"]]
    c = counts(cells)
    enough = sum(e["days"] >= 3 and counts(e["cells"])["verified"] >= 20 for e in exports)
    print(
        f"{len(exports)} installation(s), {c['verified']} verified tasks out of {c['total']} enrolled. "
        f"{enough} with 20 reviewed tasks across at least 3 UTC days. Confirm independent participants separately."
    )
    for i, e in enumerate(exports, 1):
        for agent in HOSTS:
            a = counts(row for row in e["cells"] if row[0] == agent)
            if a["total"]:
                print(
                    f"#{i} ({e['days']} active UTC days overall) {agent}: {a['verified']}/{a['total']} reviewed, "
                    f"{a['repeat', 0]}/{a['judged', 0]} control, {a['repeat', 1]}/{a['judged', 1]} guided repeats, "
                    f"{a['valid']}/{a['retries']} valid retries, {a['adverse']}/{a['guided']} adverse."
                )
    print(
        f"{c['valid']}/{c['retries']} valid retries ({percent(c['valid'], c['retries'])}), {c['unresolved']} unresolved on recheck, "
        f"{c['useful']}/{c['hints']} useful hints. Unjudged decisions receive no credit."
    )
    print(
        f"{c['bad']}/{c['guided']} unnecessary ({percent(c['bad'], c['guided'])}), "
        f"{c['adverse']}/{c['guided']} adverse ({percent(c['adverse'], c['guided'])}) including unknowns. "
        f"{c['quiet']} verified quiet, {c['missed']} silent repeats, {c['missing']} incomplete guided deliveries."
    )
    print(
        "Repeat corrections on reviewed opportunities:",
        f"{c['repeat', 0]}/{c['judged', 0]} control, {c['repeat', 1]}/{c['judged', 1]} guided.",
    )
    if c["repeat", 0] and c["judged", 1]:
        observed = 1 - (c["repeat", 1] / c["judged", 1]) / (c["repeat", 0] / c["judged", 0])
        adverse = 1 - ((c["repeat", 1] + c["opps", 1] - c["judged", 1]) / c["opps", 1]) / (
            c["repeat", 0] / c["opps", 0]
        )
        print(f"{observed:.1%} observed reduction, {adverse:.1%} adverse reduction with all unknowns.")
    else:
        print(
            "Repeat reduction undefined. Need control repeats and reviewed opportunities in both groups."
        )
    print("Descriptive only. A zero denominator is unmeasured.")


def command(args):
    con, repo = args.connection, preferences.scope(".")
    try:
        if args.action == "start":
            if sys.stdin.isatty():
                print(
                    "Paste one brief, then press Ctrl-D. A verified retry can use one host response.",
                    file=sys.stderr,
                )
            start(con, repo, args.agent, args.kind == "opportunity", sys.stdin.read(32001).strip())
        elif args.action == "close":
            close(con, repo, args)
        elif args.action == "status":
            rows = con.execute(
                "select * from pilot_tasks where repo=? and result is null order by started", (repo,)
            ).fetchall()
            if not rows:
                print("No open work item in this project.")
            for row in rows:
                print(
                    row["id"],
                    row["agent"],
                    row["started"][:19],
                    "UTC",
                    row["stage"],
                    "hint",
                    row["hint"],
                    "retry",
                    row["retry"],
                    row["lesson"] or "",
                )
                if row["stage"] in COMPLETE and row["guidance"]:
                    print(row["guidance"])
        elif args.action == "export":
            data = export(con)
            if not data["participant"]:
                raise ValueError("No enrolled work to export.")
            print(json.dumps(data))
        else:
            report([read(Path(p)) for p in args.files] if args.files else [export(con)])
    except (ValueError, OSError, RecursionError) as error:
        sys.exit(str(error))


def arguments(sub):
    actions = sub.add_parser("pilot", help="Opt in one real task at a time").add_subparsers(
        dest="action", required=True
    )
    begin = actions.add_parser(
        "start", help="Read the exact first brief from stdin. A retry uses one host response."
    )
    begin.add_argument("agent", choices=HOSTS)
    begin.add_argument("kind", choices=("opportunity", "other"))
    actions.add_parser("status")
    finish = actions.add_parser("close")
    finish.add_argument("id")
    finish.add_argument("result", choices=RESULTS)
    finish.add_argument("--hint", choices=HINTS)
    finish.add_argument("--retry", choices=RETRIES)
    actions.add_parser("export")
    actions.add_parser("report").add_argument("files", nargs="*")
