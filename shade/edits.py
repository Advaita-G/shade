"""Learn small, attributable corrections without storing project snapshots."""

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from shade import db
from shade.records import SENSITIVE_PATH, redact
from shade.retrieve import tokens

DIFF = ("--no-ext-diff", "--no-textconv", "--no-color", "--no-renames", "--diff-filter=M")
PATCH = (*DIFF, "--raw", "-z", "-U0")


def git(path, *args):
    import subprocess

    p = subprocess.run(
        ["git", "--literal-pathspecs", "-C", str(path), *args],
        capture_output=True,
        text=True,
        errors="replace",
    )
    if p.returncode:
        raise ValueError("Expected a Git worktree with an existing commit.")
    return p.stdout


def root(path):
    return git(path, "rev-parse", "--show-toplevel").strip()


def changes(path, base, target=(), only=None):
    if only is None:
        only = git(path, "diff", *DIFF, "--name-only", "-z", base, *target, "--").split("\0")
    files = [f for f in only if f and not SENSITIVE_PATH.search(f)]
    out = {}
    for i in range(0, len(files), 16):
        group = files[i : i + 16]
        raw = git(path, "diff", *PATCH, base, *target, "--", *group)
        out.update(replacements(group, raw))
    return out


def replacements(group, raw):
    # --raw -z pairs patches with unquoted paths, including tabs and newlines.
    header, _, body = raw.partition("\0\0")
    names = header.split("\0")[1::2]
    patches = re.split(r"^diff --git ", body, flags=re.M)[1:]
    if len(names) != len(patches) or set(names) - set(group):
        raise ValueError("Cannot associate changes with tracked files.")
    out = {}
    for file, patch in zip(names, patches):
        for chunk in re.split(r"^@@ .*?@@.*?\n", patch, flags=re.MULTILINE)[1:]:
            lines = chunk.splitlines()
            if len(lines) != 2 or not lines[0].startswith("-") or not lines[1].startswith("+"):
                continue
            old, new = [s[1:].strip() for s in lines]
            if old and new and old != new and max(len(old), len(new)) <= 240 and redact(chunk) == chunk:
                key = (file, old)
                out[key] = new if key not in out else None
    return out


def capture(con, path, request, files=None):
    repo, base = git(path, "rev-parse", "--show-toplevel", "HEAD").rstrip("\n").rsplit("\n", 1)
    if db.excluded(con, repo):
        raise ValueError("Repository excluded")
    key = "pending:" + repo
    if db.state_get(con, key):
        if files is not None:
            return 0
        raise ValueError("Pending snapshot. Commit and settle it or run shade discard.")
    lines = [
        [f, old, new]
        for (f, old), new in changes(repo, base, only=files).items()
        if new
        and not db.excluded(con, Path(repo) / f)
        and (files is None or (old, new) in files.get(f, ()))
    ]
    if not lines:
        if files is not None:
            return 0
        raise ValueError("No unambiguous one-line replacements in tracked files.")
    db.state_put(
        con,
        key,
        {"base": base, "request": redact(request[:500]), "lines": lines, "automatic": files is not None},
    )
    return len(lines)


def settle(con, path):
    return settle_pending(con, root(path))


def settle_pending(con, repo):
    """Settle a snapshot at an already resolved worktree root."""
    if db.excluded(con, repo):
        raise ValueError("Repository excluded")
    key = "pending:" + repo
    pending = db.state_get(con, key)
    if not pending:
        return 0
    if not (Path(repo) / ".git").exists():
        raise ValueError("The captured worktree is no longer present.")
    files = sorted({line[0] for line in pending["lines"]})
    # --always includes HEAD and its parents even if this commit touched none of these paths.
    header, _, patch = git(
        repo, "diff-tree", "-r", "--always", "--format=%H %P", *PATCH, "HEAD", "--", *files[:16]
    ).partition("\0")
    head, *parents = header.split()
    if head == pending["base"]:
        return 0
    if parents != [pending["base"]]:
        if pending.get("automatic"):
            # Never attribute multiple commits to a single prompt or stall later captures.
            con.execute("delete from state where key=? and value=?", (key, json.dumps(pending)))
            con.commit()
            return 0
        raise ValueError("Cannot isolate one commit. Discard the snapshot and capture again.")
    from shade.model import Edit, Turn

    final = replacements(files[:16], patch)
    if len(files) > 16:
        final.update(changes(repo, pending["base"], (head,), files[16:]))
    saved = 0
    for i, (file, old, new) in enumerate(pending["lines"]):
        kept = final.get((file, old))
        if not kept:
            continue
        t = Turn(
            "git-" + head,
            i,
            datetime.now(timezone.utc).isoformat(),
            repo,
            "git",
            pending["request"],
            [Edit(file, old, new)],
            final=new,
            next_user=kept,
        )
        t.feedback_ts = t.ts
        if not db.upsert_turn(con, t):
            continue
        db.set_label(
            con, t.case_id, "good" if new == kept else "bad", "weak", "commit", "Committed: " + kept
        )
        for row in list(
            con.execute("select key,value from state where key glob 'active:*' or key glob 'trial:*'")
        ):
            learned = json.loads(row["value"])
            rule = learned.get("rule")
            if learned.get("repo") == repo and rule and rule["file"] == file:
                guess = expected(rule, pending["request"])
                if guess and guess != kept:
                    con.execute("delete from state where key=?", (row["key"],))
        saved += 1
    con.execute("delete from state where key in (?, 'habits')", (key,))
    con.commit()
    if saved:
        discover(con, repo, pending["request"])
    return saved


def discover(con, repo, request):
    """Stage recurring patterns locally. Never call a model or enable a rule here."""
    from shade import practice

    latest = set(tokens(request))
    related = [
        set(tokens(r["request"]))
        for r in con.execute(
            "select request from cases where agent='git' and cwd=? order by ts desc limit 50", (repo,)
        )
        if len(latest.intersection(tokens(r["request"]))) >= 2
    ]
    if len(related) < 5:
        return
    shared = set.intersection(*related[:5])
    if len(shared) < 2:
        return
    topic = " ".join(sorted(shared))
    key = "auto-" + hashlib.sha256((repo + topic).encode()).hexdigest()[:10]
    try:
        pack = replay_repo(con, repo, topic, "")
        practice.experiment(con, key, pack, scripts_only=True)
    except ValueError:
        return


def replay(con, path, topic, baseline):
    return replay_repo(con, root(path), topic, baseline)


def replay_repo(con, repo, topic, baseline):
    terms = set(tokens(topic))
    groups = {}
    for c in db.cases(con, "cwd=? and agent='git'", (repo,)):
        if not terms or not terms.issubset(tokens(c["request"])):
            continue
        want = c["final"] if c["label"] == "good" else c["next_user"]
        if c["label"] == "bad" and want == c["final"]:
            continue
        ask = (
            f"{c['request']}\nFile: {json.loads(c['files'])[0]}\nProposed line: {c['final']}\n"
            "Return only the corrected line, unchanged if already correct."
        )
        groups.setdefault(c["session"], []).append(
            {
                "ask": ask,
                "want": want,
                "exact": True,
                "request": c["request"],
                "file": json.loads(c["files"])[0],
                "proposed": c["final"],
            }
        )
    if len(groups) < 4:
        raise ValueError(
            "Need at least four matching commits. Use shade capture before each commit and shade settle after."
        )
    sets = list(groups.values())[-8:]
    return {
        "repo": repo,
        "request": topic,
        "baseline": baseline,
        "train": sum(sets[:-2], []),
        "holdout": sum(sets[-2:], []),
    }


def parts(line):
    return re.findall(r"[A-Za-z]+|[0-9]+|[^A-Za-z0-9]+", line)


def request_parts(line):
    return re.findall(r"[A-Za-z]+|[0-9]+(?:\.[0-9]+)?|[^A-Za-z0-9]+", line)


def transform(value, op):
    if op == 1:
        # Copy slots are individual words or integers, never fractional identifiers.
        return value if value.isalnum() else None
    if op in ("upper", "lower", "capitalize"):
        return getattr(value, op)() if value.isalpha() else None
    if len(value) > 13 or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value):
        return None
    from fractions import Fraction

    scaled = Fraction(value) * op
    return str(scaled) if scaled.denominator == 1 else None


def infer(rows):
    """Learn typed slots from paired examples. Reject ambiguous or ignored inputs."""
    from fractions import Fraction

    if len(rows) < 3 or len({r["file"] for r in rows}) != 1:
        return None
    inputs = [request_parts(r["request"]) for r in rows]
    outputs = [parts(r["want"]) for r in rows]
    if len({len(v) for v in inputs}) != 1 or len({len(v) for v in outputs}) != 1:
        return None
    columns = list(zip(*inputs))
    pattern = [col[0] if len(set(col)) == 1 else None for col in columns]
    slots = {}
    for i, literal in enumerate(pattern):
        if literal is not None:
            continue
        col = columns[i]
        if len(set(col)) < 3:
            return None
        if all(s.isalpha() for s in col):
            slots[str(i)] = "word"
        elif all(s[0].isdigit() and len(s) <= 13 for s in col):
            slots[str(i)] = "number"
        else:
            return None
    output = []
    for values in zip(*outputs):
        if len(set(values)) == 1:
            output.append(values[0])
            continue
        matches = []
        for index, kind in slots.items():
            i = int(index)
            source = columns[i]
            if source == values:
                matches.append([i, 1])
            elif kind == "word":
                for op in ("upper", "lower", "capitalize"):
                    if tuple(transform(s, op) for s in source) == values:
                        matches.append([i, op])
            elif all(v.isdecimal() and len(v) <= 13 for v in values):
                first = next((j for j, s in enumerate(source) if Fraction(s)), None)
                if first is None:
                    continue
                scale = int(values[first]) // Fraction(source[first])
                if scale > 1 and tuple(transform(s, scale) for s in source) == values:
                    matches.append([i, scale])
        if len(matches) != 1:
            return None
        output.append(matches[0])
    used = {str(part[0]) for part in output if isinstance(part, list)}
    if not used or used != set(slots) or not any(p and p.isalpha() for p in pattern):
        return None
    return {"pattern": pattern, "slots": slots, "output": output, "file": rows[0]["file"]}


def expected(rule, request):
    # Preserve the tokenizer for existing approved integer rules.
    inputs = request_parts(request) if "slots" in rule else parts(request)
    if len(inputs) != len(rule["pattern"]):
        return None
    for i, (actual, literal) in enumerate(zip(inputs, rule["pattern"])):
        if literal is None:
            kind = rule.get("slots", {}).get(str(i))
            if len(actual) > 64:
                return None
            if kind == "number":
                if not actual[0].isdigit() or len(actual) > 13:
                    return None
            elif not (actual.isalpha() if kind == "word" else actual.isalnum()):
                return None
        elif actual != literal:
            return None
    result = []
    for part in rule["output"]:
        if isinstance(part, str):
            result.append(part)
        else:
            i, op = part
            value = transform(inputs[i], op)
            if value is None:
                return None
            result.append(value)
    line = "".join(result)
    return line if len(line) <= 240 and redact(line) == line else None
