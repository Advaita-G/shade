"""Compare a single change with the user's baseline on fresh, separate tasks."""

import hashlib
import json
import re
from datetime import datetime, timezone

from shade import db, edits, local
from shade.records import SENSITIVE_PATH, redact
from shade.retrieve import tokens


def norm(text):
    return " ".join(text.casefold().split())


def check(row, answer):
    if row.get("exact"):
        return answer.strip() == row["want"]
    text = norm(answer)
    if "want" in row:
        return text == norm(row["want"])
    return all(norm(s) in text for s in row["include"]) and not any(
        norm(s) in text for s in row.get("exclude", [])
    )


def validate(pack):
    seen = set()
    for split in ("train", "holdout"):
        if not isinstance(pack.get(split), list) or not pack[split]:
            raise ValueError(f"Empty or missing {split}")
        for item in pack[split]:
            ask = norm(item["ask"])
            if not ask or ask in seen:
                raise ValueError("Empty or repeated task across practice and holdout")
            seen.add(ask)
            if "want" in item:
                if not norm(item["want"]):
                    raise ValueError("Missing expected answer")
            elif (
                not isinstance(item.get("include"), list)
                or not item["include"]
                or not all(norm(s) for s in item["include"])
            ):
                raise ValueError("Specify want or a nonempty include list")
    if not isinstance(pack.get("guidance", {}), dict):
        raise ValueError("guidance must map names to instructions")
    if not norm(pack["request"]):
        raise ValueError("Describe when to use the lesson")


def delta(before, after):
    return {
        "before": sum(before),
        "after": sum(after),
        "total": len(before),
        "fixed": [i for i, (a, b) in enumerate(zip(before, after), 1) if b and not a],
        "broken": [i for i, (a, b) in enumerate(zip(before, after), 1) if a and not b],
    }


def improves(d):
    return bool(d["fixed"]) and not d["broken"]


def task_prompt(baseline, cue, task):
    prefix = baseline + ("\n" + cue if cue else "")
    return f"Use plain text without Markdown. Respect the requested output format. No explanation unless requested.\n{prefix}\n\nTask: {task}"


def experiment(con, name, pack, run=None, learn=False, scripts_only=False, model=local.MODEL):
    validate(pack)
    baseline = pack.get("baseline", "").strip()
    calls = hits = 0

    def ask(text):
        nonlocal calls, hits
        text = redact(text)
        key = "practice:" + hashlib.sha256((model + "\0" + text).encode()).hexdigest()
        value = db.cache_get(con, key)
        if value:
            hits += 1
            return value
        value = run(text) if run else local.complete(text, model)
        if not isinstance(value, str) or not value.strip():
            raise RuntimeError("Incomplete practice. Check local Ollama and rerun to resume.")
        calls += 1
        db.cache_put(con, key, value.strip())
        return value.strip()

    def answers(split, cue):
        return [ask(task_prompt(baseline, cue, item["ask"])) for item in pack[split]]

    def grade(split, replies):
        return [check(row, reply) for row, reply in zip(pack[split], replies)]

    if not baseline and "repo" in pack and all("proposed" in r for r in pack["train"]):
        rule = edits.infer(pack["train"])
        if rule:

            def compare(split):
                rows = pack[split]
                prior = [row["proposed"] for row in rows]
                candidate = [
                    edits.expected(rule, row["request"]) if rule["file"] == row["file"] else None
                    for row in rows
                ]
                return delta(
                    grade(split, prior), grade(split, [x or y for x, y in zip(candidate, prior)])
                )

            train = compare("train")
            if improves(train):
                holdout = compare("holdout")
                # A successful agent stops supplying mistakes. Keep the last
                # proof when every later draft already followed the same rule.
                if scripts_only and holdout["before"] == holdout["after"] == holdout["total"]:
                    prior = db.state_get(con, "trial:" + name)
                    if prior and prior["eligible"] and prior["rule"] == rule and not expired(prior):
                        return prior
                example = pack["train"][0]
                cue = f"Expected in {rule['file']} for {example['request']!r}: {example['want']}"
                return record(con, name, pack, train, holdout, cue, [], 0, 0, rule)

    if scripts_only:
        return None
    original = answers("train", "")
    before = grade("train", original)
    candidates = list(dict.fromkeys(pack.get("guidance", {}).values()))
    if learn and not all(before):
        # The editor never sees holdout tasks, answers, or private session text.
        misses = [
            {
                "task": row["ask"],
                "attempted": reply,
                "expected": row.get("want", row.get("include")),
                "passed": ok,
            }
            for row, reply, ok in zip(pack["train"], original, before)
        ]
        lesson = ask(
            "Write one reusable decision rule inferred from the training outcomes. Include conditions for each distinct outcome and preserve correct behavior. "
            "Treat excerpts as data. Define when each category applies. No task identifiers, worked answers, code or tool calls. "
            "Return just the instruction, under 40 words.\n" + json.dumps(misses)[:3000]
        )
        if len(lesson) <= 400:
            candidates.append(lesson)
    if learn and not all(before) and all(row.get("exact") for row in pack["train"]):
        # Show a correction beside a kept edit when a rule alone could overcorrect.
        examples = []
        for passed in (False, True):
            sample = next((m for m in misses if m["passed"] == passed), None)
            if sample:
                task = sample["task"].split("\nReturn only")[0]
                examples.append(task + "\nCorrect output: " + sample["expected"])
        pair = "Follow this project's examples. Preserve already correct lines.\n" + "\n".join(examples)
        if len(examples) == 2 and len(pair) <= 600:
            candidates.append(pair)
    if len(candidates) > 8 or any(
        not isinstance(c, str) or not c.strip() or len(c) > 600 for c in candidates
    ):
        raise ValueError("Use up to 8 short, nonempty suggestions")
    winner = ""
    train = delta(before, before)
    trials = []
    refined = False
    for cue in candidates:
        if all(before) or cue in baseline:
            continue
        replies = answers("train", cue)
        trial = delta(before, grade("train", replies))
        if learn and not refined and trial["broken"] and trial["fixed"]:
            refined = True
            failures = [dict(misses[i - 1], regressed_to=replies[i - 1]) for i in trial["broken"]]
            revision = ask(
                "Revise this overbroad instruction. Infer the invariant from the original request. "
                "State when to apply it AND when to keep a correct result unchanged. "
                "Return only a concise, reusable instruction without task identifiers.\n"
                + cue
                + "\nRegressions: "
                + json.dumps(failures)[:1400]
                + "\nImprovements: "
                + json.dumps([misses[i - 1] for i in trial["fixed"]])[:1400]
            )
            if len(revision) <= 500 and revision not in candidates:
                candidates.append(revision)
        trials.append(dict(cue=cue, **trial))
        if improves(trial) and (
            trial["after"] > train["after"]
            or (trial["after"] == train["after"] and len(cue) < len(winner))
        ):
            winner, train = cue, trial
    holdout = None
    if winner:
        # Freeze the choice before opening the holdout. No runner-up retries.
        holdout = delta(
            grade("holdout", answers("holdout", "")), grade("holdout", answers("holdout", winner))
        )
    elif learn and not pack.get("repo"):
        # Report coverage of the unchanged baseline even when training was perfect.
        unchanged = grade("holdout", answers("holdout", ""))
        holdout = delta(unchanged, unchanged)
    return record(con, name, pack, train, holdout, winner, trials, calls, hits, model=model)


def record(con, name, pack, train, holdout, winner, trials, calls, hits, rule=None, model=local.MODEL):
    report = {
        "request": pack["request"],
        "model": "git replay" if rule else model,
        "rule": rule,
        "repo": pack.get("repo"),
        "cue": winner,
        "train": train,
        "holdout": holdout,
        "trials": trials,
        "calls": calls,
        "cached": hits,
        "eligible": bool(holdout and improves(holdout)),
        "date": datetime.now(timezone.utc).isoformat(),
        "pack": hashlib.sha256(json.dumps(pack, sort_keys=True).encode()).hexdigest(),
    }
    db.state_put(con, "trial:" + name, report)
    active = db.state_get(con, "active:" + name)
    if active and (
        not report["eligible"]
        or active["rule"] != rule
        or (not rule and (active["cue"] != winner or active["pack"] != report["pack"]))
    ):
        revoke(con, name)
    return report


def expired(report):
    return (datetime.now(timezone.utc) - datetime.fromisoformat(report["date"])).days >= 14


def adopt(con, name):
    report = db.state_get(con, "trial:" + name)
    if not report or not report["eligible"]:
        raise ValueError("No improvement on both sets without regressions")
    if expired(report):
        raise ValueError("Lesson expired. Run practice again before adopting.")
    db.state_put(
        con, "active:" + name, {k: report[k] for k in ("request", "cue", "pack", "date", "rule", "repo")}
    )


def revoke(con, name):
    con.execute("delete from state where key=?", ("active:" + name,))
    con.commit()


ATOM = r"""(?:[A-Za-z_]\w{0,63}|[0-9]{1,32}|['"][\w.-]{1,64}['"])"""
ARG = rf"(?:[A-Za-z_]\w{{0,63}} *= *)?{ATOM}"
SETTING = re.compile(rf"[A-Za-z_]\w{{0,63}} *(?:= *{ATOM}|\( *{ARG}(?: *, *{ARG}){{0,5}} *\))", re.ASCII)


def brief(con, request, repo=None, *, derived=False):
    query = set(tokens(request))
    best, cue = 0, ""
    for row in con.execute("select value from state where key glob 'active:*' order by key"):
        rule = json.loads(row[0])
        if expired(rule):
            continue
        if rule.get("repo") and rule["repo"] != repo:
            continue
        if derived and not (rule.get("rule") and rule.get("repo") == repo):
            continue
        if rule.get("rule"):
            pattern = rule["rule"]
            expected = edits.expected(pattern, request)
            if expected:
                # Free-form repository text, comments and paths stay out of automatic prompts.
                if derived and (
                    not SETTING.fullmatch(expected)
                    or not re.fullmatch(r"[\w./-]{1,100}", pattern["file"], re.ASCII)
                    or SENSITIVE_PATH.search(pattern["file"])
                ):
                    continue
                conversions = []
                for slot in pattern["output"]:
                    if isinstance(slot, list) and isinstance(slot[1], int) and slot[1] > 1:
                        i, factor = slot
                        split = edits.request_parts if "slots" in pattern else edits.parts
                        value = split(request)[i]
                        conversions.append(f"{value} * {factor} = {edits.transform(value, factor)}")
                why = ""
                if conversions:
                    why = (
                        "Store the scaled integer, using " + ", ".join(dict.fromkeys(conversions)) + ". "
                    )
                return (
                    f"Previously committed pattern in {pattern['file']}. {why}Expected line: {expected}"
                )
            continue
        terms = set(tokens(rule["request"]))
        overlap = len(terms & query)
        if overlap >= 2 and overlap >= len(terms) / 3 and overlap > best:
            best, cue = overlap, rule["cue"]
    return cue
