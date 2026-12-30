"""shade: command line entry point."""

import json
import os
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from shade import db, examples, integration, local, notes, outcomes, pilot, preferences, rules, update


def cmd_scan(args):
    from shade.collect import claude, codex

    con = args.connection
    n = chats = found = cached = skipped = noticed = 0
    reserved = {r[0] for r in con.execute("select session from pilot_tasks where session is not null")}
    comparison = []
    sources = [
        ("claude", claude, "projects", "*/*.jsonl"),
        ("codex", codex, "sessions", "**/*.jsonl"),
    ]
    for agent, mod, branch, pattern in sources:
        if getattr(args, "agent", "all") not in ("all", agent):
            continue
        try:
            folder = db.agent_home(agent) / branch
        except ValueError as e:
            sys.exit(str(e))
        if folder.is_symlink():
            sys.exit(f"Refusing to import a linked {branch} folder.")
        for path in folder.glob(pattern):
            try:
                if (
                    path.is_symlink()
                    or not path.resolve().is_relative_to(folder.resolve())
                    or not path.is_file()
                ):
                    continue
                stat = path.stat()
                key = "chat-scan:v9:" + preferences.digest(str(path))
                stamp = [stat.st_mtime_ns, stat.st_size]
                if args.cmd == "learn" and db.state_get(con, key) == stamp:
                    cached += 1
                    continue
                turns = mod.parse_session(path)
                if (
                    reserved
                    and turns
                    and outcomes.session(agent, {"session_id": turns[0].session}) in reserved
                ):
                    continue
            except (OSError, ValueError, TypeError, AttributeError):
                skipped += 1
                continue
            if args.cmd == "outcomes":
                comparison.extend(outcomes.historical(con, turns))
                continue
            if args.cmd in ("learn", "init"):
                if turns:
                    chats += 1
                    db.backfill(con, turns)
                    found += preferences.learn(con, turns)
                    noticed += len(rules.learn(con, turns))
                    db.state_put(con, key, stamp)
                if args.cmd == "learn":
                    continue
            for t in turns:
                if t.edits and db.upsert_turn(con, t):
                    n += 1
    con.commit()
    if args.cmd == "outcomes":
        print(f"Before activation, personal constraints only. {skipped} unreadable files.")
        return comparison
    if args.cmd != "learn":
        print(f"scanned: {n} agent tasks with edits")
    if args.cmd in ("learn", "init"):
        total = con.execute("select count(*) from preferences").fetchone()[0]
        print(
            f"Read {chats} conversations, {cached} unchanged, {skipped} skipped. {found} new preference candidates, {total} stored. No model calls."
        )
        print("Inspect with shade lessons in the relevant project. No automatic approval.")
        print(f"{noticed} possible rules in your own words. Run shade rules in each project to choose.")


def cmd_outcomes(args):
    con = args.connection
    repo = preferences.scope(".")
    if args.cmd == "rate":
        try:
            key = outcomes.rate(con, repo, args.id, args.rating)
        except ValueError as error:
            sys.exit(str(error))
        print(
            key,
            {
                "wrong": "disabled until you approve it again.",
                "unnecessary": "muted for this exact request in this project.",
                "useful": "marked useful.",
            }[args.rating],
        )
        return
    history = (cmd_scan(args) or []) if args.history else []
    active = {
        r["id"]: preferences.portable(r["quote"]) or r["topic"]
        for r in con.execute(
            """select p.* from preferences p left join preference_modes m using(id)
            where (m.mode='personal' or p.repo=?) and approved is not null order by p.id""",
            (preferences.scope("."),),
        )
    }
    current = list(con.execute("select * from outcomes"))
    scripted = [r for r in current if r["guided"] == outcomes.AUTOMATED]
    if scripted:
        print(
            f"Programmatic clients only: {len(scripted)} tasks, {sum(r['status'] == 'cleared' for r in scripted)} cleared. Excluded from human counts."
        )
    current = [r for r in current if r["guided"] != outcomes.AUTOMATED]
    for key, rule in active.items():
        print(key, rule)
        outcomes.report([r for r in history + current if r["lesson"] == key])
    other = [r for r in current if r["lesson"] not in active]
    if other or not active:
        print("Other live checks")
        outcomes.report(other)
    recent = [r for r in current if r["repo"] == repo and r["hint_hash"]]
    if recent:
        print("Rate a project hint with shade rate ID useful|unnecessary|wrong")
        for row in sorted(recent, key=lambda r: r["ts"], reverse=True)[:12]:
            print(
                row["id"][:12],
                row["ts"][:19],
                "UTC",
                row["agent"],
                row["lesson"],
                row["rating"] or "unrated",
            )
    print("A cleared retry is not user approval. Earlier tasks are observational.")


def cmd_lessons(args):
    con = args.connection
    repo = preferences.scope(".")
    if args.cmd == "trust":
        if args.test and not args.model:
            sys.exit("A model comparison requires an explicit --model.")
        try:
            pack = json.loads(Path(args.test).read_text()) if args.test else None
            if args.test and not isinstance(pack, dict):
                raise ValueError("Provide a practice pack object")
            results = preferences.approve(con, args.id, repo, pack, args.model, personal=args.personal)
            for part, r in results.items():
                print(
                    f"{part}: {r['before']}/{r['total']} to {r['after']}/{r['total']}, regressions {len(r['broken'])}"
                )
        except (ValueError, OSError, TypeError, KeyError, AttributeError) as e:
            sys.exit(str(e))
        print(
            "Approved for matching requests "
            + ("across projects" if args.personal else "in this project")
            + " for 14 days."
        )
        return
    rows = preferences.matching(con, repo, args.query)
    if not rows:
        print("No matching preferences in this project.")
    for row in rows[:20]:
        state = "candidate"
        if preferences.superseded(con, row):
            state = "superseded"
        elif row["approved"]:
            from shade.practice import expired

            state = (
                "expired"
                if expired({"date": row["approved"]})
                else "approved " + (preferences.mode(con, row["id"]) or "manual")
            )
        print(
            row["id"],
            row["ts"][:10],
            row["agent"],
            state,
            f"{row['sources']} sessions, {row['revisions']} observed changes, {row['confirmations']} positive follow-ups",
        )
        print(" ", row["quote"])
        print("  Task terms:", row["topic"])


def cmd_label(args):
    from shade import label

    con = args.connection
    if getattr(args, "haiku", False):
        label.label_all(con)
    else:
        for row in db.cases(con, "label is null and next_user != ''"):
            verdict, _, signal = label.heuristic_label(row["next_user"])
            if verdict != "none":
                db.set_label(con, row["id"], verdict, "weak", signal, "")
        con.commit()
    rows = db.cases(con, "label is not null")
    from collections import Counter

    print(Counter((r["label"], r["strength"]) for r in rows))


def cmd_score(args):
    from shade import score

    con = args.connection
    try:
        rep = score.run_score(
            db.cases(con),
            model=args.model,
            want_bad=args.bad,
            want_good=args.good,
            con=con,
            cached_only=args.cached_only,
        )
    except score.Incomplete as error:
        sys.exit(f"Incomplete: {error}")
    out = Path(args.out or (Path(args.db or db.DEFAULT).parent / "reports"))
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    stamp = rep["date"][:26].replace(":", "")
    text = score.summary(rep)
    for ext, body in (("json", json.dumps(rep, indent=1)), ("txt", text + "\n")):
        path = out / f"score-{stamp}.{ext}"
        path.touch(mode=0o600, exist_ok=False)
        path.write_text(body)
    db.state_put(con, "last_score", {k: v for k, v in rep.items() if k != "detail"})
    print(text)
    print(f"Report: {out}/score-{stamp}.txt")


def cmd_habits(args):
    from shade import habits

    con = args.connection
    if getattr(args, "haiku", False):
        hs = habits.find_habits(con)
    else:
        hs = db.state_get(con, "habits") or habits.group(
            {r["id"]: r["tag"] or r["signal"] for r in db.cases(con, "label='bad'")}
        )
    if not hs:
        print("No rejections grouped yet.")
    for h in hs[:10]:
        print(f"{h['count']:3}  {h['name']}")


def cmd_init(args):
    cmd_scan(args)
    cmd_label(args)
    cmd_habits(args)


def cmd_review(args):
    import subprocess

    from shade import local

    con = args.connection
    diff = subprocess.run(
        ["git", "diff", "--no-ext-diff", "--no-textconv", "HEAD", "--"],
        capture_output=True,
        text=True,
        errors="replace",
    )
    if diff.returncode:
        sys.exit("Review needs a Git working tree with a commit.")
    case = {
        "request": args.request,
        "diff": diff.stdout[:6000],
        "final": args.final,
        "commands": json.dumps(args.command),
        "files": "",
        "session": "",
        "ts": datetime.now(timezone.utc).isoformat(),
    }
    from shade import edits

    repo = edits.root(".")
    history = db.cases(
        con,
        "label in ('good','bad') and (cwd=? or substr(cwd,1,?)=?)",
        (repo, len(repo) + 1, repo + "/"),
    )
    result = local.review(case, history)
    cue = integration.suggest(con, {"prompt": args.request, "cwd": os.getcwd()})
    if cue:
        print("Project guidance:", cue)
    print(result["because"])
    if result.get("example"):
        print(f"Related feedback ({result['like_case']}) {result['example']}")
    if result["fix_hint"]:
        print(result["fix_hint"])
        sys.exit(1)
    if args.memory:
        pred = local.memory_predictor(history)(case)
        print("History prediction:", pred["verdict"])
        by_id = {h["id"]: h for h in history}
        for label, key in pred["examples"].items():
            h = by_id[key]
            explanation = h["reason"] or h["tag"] or h["request"]
            print(f"Closest {label} ({key}):", " ".join(explanation.split())[:200])
    elif args.predict:
        pred = local.predict(local.prompt(case, history, "", "shade"))
        if pred is None:
            sys.exit("Local prediction unavailable. Check Ollama and " + local.MODEL)
        print("Local prediction:", pred["verdict"])


def cmd_feedback(args):
    con = args.connection
    target = con.execute("select cwd,agent from cases where id=?", (args.id,)).fetchone()
    if not target:
        sys.exit("Unknown case")
    if target["agent"] == "git":
        for row in list(
            con.execute("select key,value from state where key like 'trial:%' or key like 'active:%'")
        ):
            if json.loads(row["value"]).get("repo") == target["cwd"]:
                con.execute("delete from state where key=?", (row["key"],))
    con.execute("update cases set tag=null where id=?", (args.id,))
    db.set_label(con, args.id, args.verdict, "strong", "manual", args.reason[:200])
    con.execute("delete from state where key in ('habits', 'last_score')")
    con.execute("delete from cache where key like 'review:%'")
    con.commit()
    print("Saved feedback locally.")


def cmd_recent(args):
    con = args.connection
    for row in con.execute("select id, label, request from cases order by ts desc, idx desc limit 20"):
        print(row["id"], row["label"] or "unrated", " ".join(row["request"].split())[:90])


def cmd_edits(args):
    from shade import edits

    con = args.connection
    try:
        if args.cmd == "capture":
            print("Tracked replacements:", edits.capture(con, ".", args.request))
        elif args.cmd == "settle":
            print("Learned from committed lines:", edits.settle(con, "."))
        else:
            con.execute("delete from state where key=?", ("pending:" + edits.root("."),))
            con.commit()
            print("Cleared pending snapshot for this repository.")
    except ValueError as e:
        sys.exit(str(e))


def cmd_practice(args):
    from shade import practice

    con = args.connection
    try:
        if args.edits:
            from shade import edits

            pack = edits.replay(con, ".", args.edits, args.baseline or "")
            name = args.edits.replace(" ", "-")
            args.learn = True
        else:
            if not args.file:
                sys.exit("Provide a practice file or --edits TOPIC")
            if not args.model:
                sys.exit("A model comparison requires an explicit --model.")
            pack = json.loads(Path(args.file).read_text())
            if args.domain:
                pack = pack[args.domain]
            name = args.domain or Path(args.file).stem
        if args.baseline is not None:
            pack["baseline"] = args.baseline
        report = practice.experiment(
            con,
            name,
            pack,
            learn=args.learn,
            model=args.model or local.MODEL,
            scripts_only=not args.model,
        )
        if report is None:
            sys.exit(
                "No supported edit pattern. No model started. For a local comparison specify --model."
            )
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, AttributeError) as e:
        sys.exit(f"Practice stopped: {e}")
    print(f"{name} / {report['model']} / {report['calls']} local calls, {report['cached']} cached")
    for split in ("train", "holdout"):
        r = report[split]
        if r:
            print(
                f"{split}: {r['before']} to {r['after']} of {r['total']}. Fixed {r['fixed']}, broke {r['broken']}"
            )
    if report["eligible"]:
        print(report["cue"])
        print(f"After reviewing this instruction, activate with shade adopt {name}")
    else:
        print("Kept baseline. No safe gain on both sets.")


def cmd_guidance(args):
    from shade import practice

    con = args.connection
    if args.cmd == "revoke" and args.name.startswith("chat-"):
        if preferences.revoke(con, args.name, preferences.scope(".")):
            con.commit()
            print("Disabled", args.name)
            return
    if args.cmd == "brief":
        if args.live:
            from shade.agent import Task

            cue = Task(args.request.strip(), project=os.getcwd(), db_path=args.db).hint
        else:
            cue = integration.suggest(con, {"prompt": args.request, "cwd": os.getcwd()})
        if cue:
            print(cue)
        return
    try:
        if args.cmd == "adopt":
            practice.adopt(con, args.name)
            print("Enabled", args.name)
        else:
            practice.revoke(con, args.name)
            print("Disabled", args.name)
    except ValueError as e:
        sys.exit(str(e))


def cmd_lookback(args):
    from shade import lookback

    local = db.state_get(args.connection, "local-import")
    if args.agent or (local and not any((args.yes, args.keep, args.forget, args.offer, args.stop, args.reader, args.days))
                      and not db.state_get(args.connection, "learn:job")):
        # Preserve the explicitly chosen local import scope until first profile use.
        args.cmd = "learn"
        args.agent = args.agent or local
        cmd_scan(args)
        db.state_put(args.connection, "local-import", args.agent)
        print("For optional profile learning, use shade learn --yes.")
        return
    lookback.command(args)


def cmd_study(args):
    from shade import playbooks

    playbooks.study(args)


def cmd_app(args):
    from shade import app

    app.command(args)


def cmd_playbooks(args):
    from shade import playbooks

    playbooks.command(args)


def cmd_report(args):
    from shade import report

    report.command(args)


def cmd_look(args):
    from shade import look

    look.command(args)


def cmd_words(args):
    from shade import integration

    integration.words(args)


def cmd_doctor(args):
    from shade import doctor

    doctor.command(args)


def cmd_gate(args):
    from shade import gate

    sys.exit(gate.main(sys.stdin.read(), args.db))


def cmd_toggle(args, on):
    con = args.connection
    db.state_put(con, "gate_on", on)
    from shade import others

    others.sync(con)
    print("Gate on" if on else "Gate off")


def cmd_check(args):
    from shade import coach, edits

    try:
        repo = edits.root(".")
        edits.settle(args.connection, repo)
        learned = coach.rules(args.connection, repo)
        for (fn, option, value, _), count in learned.items():
            print(f"{fn} with {option}={value} from {count} corrections")
        issues = coach.findings(args.connection, repo)
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
    if issues:
        print("\n".join(issues))
        sys.exit(1)
    print(
        "No matching omissions in tracked replacements."
        if learned
        else "No repeated Python call corrections yet."
    )


def cmd_status(args):
    from shade import practice

    con = args.connection
    mode = db.state_get(con, "gate_on")
    print("Legacy gate", "on" if mode else "off")
    print("Live hooks disabled" if mode is False else "Live hooks enabled when installed in the agent")
    print(
        "Recent personal preferences:",
        sum(
            not practice.expired({"date": r[0]})
            for r in con.execute(
                """select approved from preferences join preference_modes using(id)
            where mode='personal' and approved is not null"""
            )
        ),
    )
    print("Cases", con.execute("select count(*) from cases").fetchone()[0])
    repo = preferences.scope(".")
    outcomes = [
        r["status"]
        for r in (
            json.loads(row[0]) for row in con.execute("select value from state where key like 'coach:%'")
        )
        if r["repo"] == repo
    ]
    if outcomes:
        print(
            f"Coach rechecks in this project: {outcomes.count('no flag')} no longer flagged, {outcomes.count('still flagged')} still flagged, {outcomes.count('pending')} pending"
        )
    for key, value in con.execute("select key,value from state where key like 'trial:%' order by key"):
        r = json.loads(value)
        name = key[6:]
        active = db.state_get(con, "active:" + name)
        state = "eligible" if r["eligible"] else "baseline"
        if active and not practice.expired(active):
            state = "adopted"
        elif r["eligible"] and practice.expired(r):
            state = "expired"
        print(name, state, r["model"])
        for part in ("train", "holdout"):
            m = r[part]
            if m:
                print(
                    f"  {part} {m['before']}/{m['total']} to {m['after']}/{m['total']}, regressions {len(m['broken'])}"
                )
        if r["eligible"]:
            print(" ", r["cue"])


def cmd_forget(args):
    from shade import learn, playbooks

    con = args.connection
    root = os.path.realpath(args.repo)
    db.state_put(con, db.exclusion(root), True)
    learn.forget_path(con, root)
    playbooks.forget_path(con, root)

    def inside(path):
        return Path(path).resolve().is_relative_to(Path(root))

    con.execute(
        "delete from preferences where id in (select id from preference_sources where path_hash=?)",
        (db.exclusion(root),),
    )
    examples.save(con, [r for r in examples.load(con) if not inside(r["path"])])
    n = 0
    for row in list(con.execute("select id,cwd,files from cases")):
        cwd = Path(row["cwd"] or ".")
        if inside(cwd) or any(inside(cwd / f) for f in json.loads(row["files"] or "[]")):
            con.execute("delete from cases where id=?", (row["id"],))
            con.execute("delete from state where key=?", ("blocks:" + row["id"],))
            n += 1
    for key, value in list(
        con.execute(
            "select key,value from state where key like 'pending:%' or key like 'active:%' or key like 'trial:%' or key like 'coach:%' or key like 'offer:%' or key like 'rules%' or key like 'hear%'"
        )
    ):
        state = json.loads(value)
        if key.startswith("pending:"):
            scope = Path(key[8:])
            remove = inside(scope) or any(inside(scope / line[0]) for line in state["lines"])
        else:
            scope = state.get("repo") if state.get("repo") != rules.EVERYWHERE else None
            remove = scope and (
                inside(scope)
                or (
                    (n or key.startswith(("offer:", "coach:")))
                    and Path(root).is_relative_to(Path(scope))
                )
            )
            if key.startswith("offer:") and state.get("lesson"):
                remove = (
                    remove
                    or not con.execute(
                        "select 1 from preferences where id=?", (state["lesson"],)
                    ).fetchone()
                )
        if remove:
            con.execute("delete from state where key=?", (key,))
    con.execute("delete from state where key like 'chat-scan:%'")
    con.execute("delete from preference_sources where id not in (select id from preferences)")
    con.execute("delete from preference_observations where id not in (select id from preferences)")
    con.execute("delete from preference_modes where id not in (select id from preferences)")
    con.execute(
        "delete from outcomes where lesson like 'chat-%' and lesson not in (select id from preferences)"
    )
    con.execute(
        "delete from pilot_tasks where lesson is not null and lesson not in (select id from preferences)"
    )
    for row in list(con.execute("select repo from outcomes union select repo from pilot_tasks")):
        if inside(row[0]) or Path(root).is_relative_to(Path(row[0])):
            con.execute("delete from outcomes where repo=?", (row[0],))
            con.execute("delete from pilot_tasks where repo=?", (row[0],))
    if n:
        con.execute("delete from state where key in ('habits','last_score')")
        con.execute("delete from cache")
        con.execute("delete from gate_log")
    con.commit()
    print(
        f"Forgot {n} cases and excluded this path from future scans. Existing reports and source logs remain."
    )


def main(argv=None):
    # These exact installed commands run twice per request. All other forms use argparse.
    argv = list(sys.argv[1:] if argv is None else argv)
    pinned = argv[:1] == ["--db"] and len(argv) > 1 and os.path.isabs(argv[1])
    args = argv[2:] if pinned else argv
    if (
        args[:1] == ["hook"]
        and args[2:] in (["--live"], ["--live", "--track"])
        and args[1] in pilot.HOSTS
    ):
        return integration.hook(args[1], argv[1] if pinned else None, live=True, track=len(args) == 4)

    import argparse

    if not args and sys.stdout.isatty():
        argv.append("app")  # A person typed only "shade".
    p = argparse.ArgumentParser(prog="shade")
    p.add_argument("--db", default=None)
    p.add_argument("--version", action="version", version="Shade " + update.VERSION)
    sub = p.add_subparsers(dest="cmd", required=True)
    pilot.arguments(sub)
    connect = sub.add_parser("connect", help="Connect or disconnect an agent")
    from shade.others import AGENTS

    connect.add_argument("agent", choices=[*pilot.HOSTS, *AGENTS, "all"], metavar="agent",
                         help="claude, codex, " + ", ".join(AGENTS) + ", or all")
    change = connect.add_mutually_exclusive_group()
    change.add_argument(
        "--install", action="store_true", help="Enable account-wide local hints and one host retry"
    )
    change.add_argument("--remove", action="store_true", help="Remove only the matching command entries")
    t = sub.add_parser("practice", help="Replay changes or compare guidance using an explicit model")
    t.add_argument("file", nargs="?")
    t.add_argument("--edits", metavar="TOPIC", help="Replay real changes from this repository")
    t.add_argument("--baseline", help="The instructions you currently use")
    sub.add_parser("capture", help="Remember proposed tracked edits").add_argument("request")
    sub.add_parser("check", help="Check tracked edits for learned omissions without a model")
    sub.add_parser("settle", help="Compare captured work to the next commit")
    sub.add_parser("discard", help="Discard a pending snapshot")
    t.add_argument("--domain")
    t.add_argument("--model", choices=[local.MODEL, local.LARGE])
    t.add_argument("--learn", action="store_true", help="Propose an instruction from training mistakes")
    brief = sub.add_parser("brief", help="Find a tested instruction")
    brief.add_argument("request")
    brief.add_argument(
        "--live", action="store_true", help="Preview the automatic hint without recording a task"
    )
    for name in ("adopt", "revoke"):
        sub.add_parser(name).add_argument("name")
    sub.add_parser("include", help="Remove a path exclusion").add_argument("repo")
    sub.add_parser("scan")
    sub.add_parser("lessons", help="Inspect chat preferences for this project").add_argument(
        "query", nargs="?", default=""
    )
    plain = sub.add_parser("rules", help="Choose which of your corrections agents should remember")
    plain.add_argument("action", nargs="?", choices=["list", "keep", "drop", "add", "hear"], default="list")
    plain.add_argument("value", nargs="*")
    plain.add_argument("--everywhere", action="store_true", help="Use the rule in all your projects")
    liked = sub.add_parser("examples", help="Choose approved work your agent opens before similar work")
    liked.add_argument("action", nargs="?", choices=["list", "add", "drop"], default="list")
    liked.add_argument("value", nargs="*")
    back = sub.add_parser("learn", aliases=["lookback"], help="Learn from corrections and approvals in past chats")
    back.add_argument("--days", type=int, help="Only look back this many days")
    back.add_argument("--with", dest="reader", choices=["codex", "claude"])
    action = back.add_mutually_exclusive_group()
    action.add_argument("--agent", choices=["claude", "codex", "all"], help="Local preference import only")
    action.add_argument("--keep", nargs="+", metavar="NUMBER", help="Turn on rules from the last list, by number or all")
    action.add_argument("--yes", action="store_true", help="Let your agent read selected excerpts in the background")
    action.add_argument("--stop", action="store_true", help="Pause background learning")
    action.add_argument("--forget", action="store_true", help="Delete the profile")
    action.add_argument("--offer", action="store_true", help=argparse.SUPPRESS)
    deep = sub.add_parser("study", help="Read your past chats once and write a playbook for each kind of work")
    deep.add_argument("--with", dest="reader", choices=["codex", "claude"])
    deep.add_argument("--days", type=int, help="Only read back this many days")
    choice = deep.add_mutually_exclusive_group()
    choice.add_argument("--yes", action="store_true", help="Start without the question")
    choice.add_argument("--stop", action="store_true", help="Stop a study that is running")
    choice.add_argument("--forget", action="store_true", help="Delete all playbooks")
    screen = sub.add_parser("app", help="Open the Shade app")
    screen.add_argument("--link", action="store_true", help="Print the private address and open nothing")
    screen.add_argument("--icon", action="store_true", help="Make the Shade icon again")
    book = sub.add_parser("playbooks", help="Read, change or test what Shade learned about each kind of work")
    book.add_argument("action", nargs="?", choices=["list", "show", "on", "off", "drop", "prove"], default="list")
    book.add_argument("value", nargs="*")
    sub.add_parser("report", help="See if you correct your agent less over time")
    second = sub.add_parser("look", help="Compare finished work with your rules using Claude Code or Codex")
    second.add_argument("--with", dest="reader", choices=["codex", "claude"])
    second.add_argument("action", nargs="?", choices=["on", "all", "off", "show"], default="show",
                        help="all also checks chats that a script started")
    second.add_argument("--text", action="store_true", help="Also check replies and code against the whole chat")
    said = sub.add_parser("words", help="Choose if your rules are added to each chat as text")
    said.add_argument("action", nargs="?", choices=["on", "off"])
    sub.add_parser("doctor", help="See if Shade is working in Claude Code and Codex")
    linked = sub.add_parser("notes", help="Keep the rules in an Obsidian vault or any folder")
    linked.add_argument("action", nargs="?", choices=["show", "link", "import", "off"], default="show")
    linked.add_argument("value", nargs="*")
    trust = sub.add_parser("trust", help="Approve one preference for agent context")
    trust.add_argument("id")
    trust.add_argument(
        "--personal",
        action="store_true",
        help="Use a recognized personal constraint across projects without sharing the original quote",
    )
    trust.add_argument(
        "--test", metavar="PACK", help="Require safe improvement in both splits before approval"
    )
    trust.add_argument("--model", choices=[local.MODEL, local.LARGE])
    sub.add_parser("init")
    sub.add_parser("recent")
    sub.add_parser("status", help="See local experiments, regressions and accepted lessons")
    sub.add_parser("outcomes", help="Check retries and next user responses").add_argument(
        "--history", action="store_true", help="Also compare earlier eligible personal tasks locally"
    )
    rate = sub.add_parser("rate", help="Keep a useful hint, mute one request or retire a wrong lesson")
    rate.add_argument("id")
    rate.add_argument("rating", choices=("useful", "unnecessary", "wrong"))
    sub.add_parser("label").add_argument("--haiku", action="store_true")
    f = sub.add_parser("feedback")
    f.add_argument("id")
    f.add_argument("verdict", choices=["good", "bad"])
    f.add_argument("reason")
    r = sub.add_parser("review")
    r.add_argument("request")
    r.add_argument("--final", default="")
    r.add_argument("--command", action="append", default=[])
    prediction = r.add_mutually_exclusive_group()
    prediction.add_argument("--predict", action="store_true")
    prediction.add_argument(
        "--memory",
        action="store_true",
        help="Compare earlier accepted and rejected work without a model",
    )
    s = sub.add_parser("score")
    s.add_argument("--model", choices=["memory", "local", local.LARGE, "sonnet"], default="memory")
    s.add_argument(
        "--cached-only",
        action="store_true",
        help="Use saved judgments only. Stop before making any new model call.",
    )
    s.add_argument("--bad", type=int, default=30)
    s.add_argument("--good", type=int, default=15)
    s.add_argument("--out")
    sub.add_parser("habits").add_argument("--haiku", action="store_true")
    hook = sub.add_parser("hook", help="Process Claude Code or Codex events on stdin")
    hook.add_argument("agent", choices=["claude", "codex"])
    hook.add_argument(
        "--live", action="store_true", help="Enable bounded learning, guidance and one verified retry"
    )
    hook.add_argument(
        "--coach",
        action="store_true",
        help="Flag repeated omissions and unsupported test claims on Stop",
    )
    hook.add_argument("--track", action="store_true", help="Capture tracked replacements on Stop")
    hook.add_argument(
        "--learn-chat", action="store_true", help="Collect corrections on Stop for later approval"
    )
    sub.add_parser("gate")
    sub.add_parser("on")
    sub.add_parser("off")
    f = sub.add_parser("forget")
    f.add_argument("repo")
    u = sub.add_parser("update", help="Install the newest Shade now. on: it updates itself. ask: it asks first. off: it never looks. news: what changed")
    u.add_argument("action", nargs="?", choices=("on", "ask", "off", "news"))
    args = p.parse_args(argv)
    if args.cmd == "connect":
        from shade.connect import command

        return command(args)
    if args.cmd == "hook":
        return integration.hook(
            args.agent,
            args.db,
            track=args.track,
            learn_chat=args.learn_chat,
            coaching=args.coach,
            live=args.live,
        )
    if args.cmd == "gate":
        return cmd_gate(args)
    with closing(db.connect(args.db)) as args.connection:
        dispatch(args)


def dispatch(args):
    if args.cmd == "include":
        con = args.connection
        con.execute("delete from state where key=?", (db.exclusion(args.repo),))
        con.execute("delete from state where key like 'chat-scan:%'")
        con.commit()
        return
    {
        "status": cmd_status,
        "pilot": pilot.command,
        "outcomes": cmd_outcomes,
        "rate": cmd_outcomes,
        "check": cmd_check,
        "capture": cmd_edits,
        "settle": cmd_edits,
        "discard": cmd_edits,
        "practice": cmd_practice,
        "brief": cmd_guidance,
        "adopt": cmd_guidance,
        "revoke": cmd_guidance,
        "scan": cmd_scan,
        "learn": cmd_lookback,
        "lessons": cmd_lessons,
        "trust": cmd_lessons,
        "rules": rules.command,
        "notes": notes.command,
        "examples": examples.command,
        "lookback": cmd_lookback,
        "study": cmd_study,
        "app": cmd_app,
        "playbooks": cmd_playbooks,
        "doctor": cmd_doctor,
        "report": cmd_report,
        "words": cmd_words,
        "look": cmd_look,
        "label": cmd_label,
        "score": cmd_score,
        "habits": cmd_habits,
        "init": cmd_init,
        "review": cmd_review,
        "recent": cmd_recent,
        "feedback": cmd_feedback,
        "update": update.command,
        "on": lambda a: cmd_toggle(a, True),
        "off": lambda a: cmd_toggle(a, False),
        "forget": cmd_forget,
    }[args.cmd](args)


if __name__ == "__main__":
    main()
