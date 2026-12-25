"""Project checks learned from corrected commits. Parse code, never execute it."""

import ast
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from shade import db, edits, preferences
from shade.records import SENSITIVE_PATH, redact


def call(line):
    """Recognize one direct call, even when the target or arguments are new."""
    if not line or len(line) > 240 or redact(line) != line:
        return None
    try:
        statements = ast.parse(line.strip()).body
    except (SyntaxError, RecursionError, ValueError):
        return None
    if len(statements) != 1 or not isinstance(
        statements[0], (ast.Assign, ast.Return, ast.Expr, ast.AnnAssign)
    ):
        return None
    value = statements[0].value
    if isinstance(value, ast.Await):
        value = value.value
    if not isinstance(value, ast.Call) or any(k.arg is None for k in value.keywords):
        return None
    if any(isinstance(arg, ast.Starred) for arg in value.args):
        return None
    func = value.func
    while isinstance(func, ast.Attribute):
        func = func.value
    if not isinstance(func, ast.Name):
        return None
    return statements[0], value


def addition(proposed, kept):
    first, last = call(proposed), call(kept)
    if not first or not last:
        return None
    statement, value = last
    original = {k.arg for k in first[1].keywords}
    extra = [k for k in value.keywords if k.arg not in original]
    if len(extra) != 1 or not isinstance(extra[0].value, ast.Constant):
        return None
    option = extra[0]
    literal = option.value.value
    if type(literal) not in (int, bool) or abs(literal) > 1_000_000:
        return None
    value.keywords.remove(option)
    if ast.dump(first[0]) != ast.dump(statement):
        return None
    return ast.unparse(value.func), option.arg, repr(literal), len(value.args)


def rules(con, repo):
    # Recompute from the original observations so feedback and forget take effect immediately.
    cutoff = (datetime.now(timezone.utc) - timedelta(days=14)).isoformat()
    rows = con.execute(
        """select session,files,final,next_user,label from cases
        where agent='git' and cwd=? and ts>=? order by ts desc,idx desc limit 250""",
        (repo, cutoff),
    )
    accepted = {}
    evidence = {}
    for row in rows:
        paths = json.loads(row["files"])
        if len(paths) != 1 or not paths[0].endswith(".py"):
            continue
        draft = row["final"]
        kept = row["next_user"] if row["label"] == "bad" else draft
        final = call(kept)
        if not final:
            continue
        fn = ast.unparse(final[1].func)
        values = {k.arg: ast.unparse(k.value) for k in final[1].keywords}
        observed = accepted.setdefault(fn, [])
        key = addition(draft, kept) if draft != kept else None
        if key and all(k.get(key[1]) == key[2] for k in observed):
            sessions, inputs = evidence.setdefault(key, (set(), set()))
            sessions.add(row["session"])
            inputs.add(ast.dump(call(draft)[1]))
        observed.append(values)
    return {k: len(s) for k, (s, inputs) in evidence.items() if min(len(s), len(inputs)) >= 2}


RESTRICTED = re.compile(
    r"\b(?:(?:only|just|single|sole) (?:the |one )?(?:required |positional )?arguments?|"
    r"(?:only|just|strictly) (?:the )?positional|positional(?: (?:arguments?|inputs?|calls?))?[- ]only|"
    r"(?:only|just) pass\b|"
    r"leave (?:the )?(?:optional|keyword) (?:arguments|parameters|options) out|"
    r"(?:built[- ]in|library|system|factory) defaults?|defaults? (?:kwargs|keywords|arguments))\b",
    re.I,
)


def restricted(request):
    if preferences.overrides(request) or RESTRICTED.search(request):
        return True
    # A positional payload can coexist with optional keywords if the user asks for local defaults.
    return bool(re.search(r"\bpositional\b", request, re.I)) and not re.search(
        r"\b(?:use|apply|follow|respect) (?:our |the )?(?:local|repo|repository|project)(?:['’]s)? "
        r"(?:defaults?|guidance|conventions?|settings?)\b",
        request,
        re.I,
    )


def reminder(con, repo, request):
    """A named call can use a learned option before the first edit."""
    request = re.sub(
        r"\b(?:just|only) (?=(?:(?:give|return|output|show) )?(?:the |a |one )?(?:return statement|expression|code)\b)",
        "",
        request,
        flags=re.I,
    )
    if (
        not re.search(r"\b(?:call|invoke|send|pass|write|implement|add|return)\b", request, re.I)
        or re.search(
            r"\b(?:describe|explain|blog|example|docs?|documentation|signature only|why|how|"
            r"compare|omit|literal|preserve|unchanged|just|only)\b",
            request,
            re.I,
        )
        or restricted(request)
    ):
        return ""
    text = preferences.choices(request)
    candidates = [
        (fn, option, literal)
        for fn, option, literal, _ in rules(con, repo)
        if "." in fn
        and re.search(r"(?<![\w.])" + re.escape(fn) + r"(?!\w|\.\w)", text)
        and not preferences.mentions(text, option)
    ]
    if len(candidates) != 1:
        return ""
    fn, option, literal = candidates[0]
    return f"Shade: Earlier commits added {option}={literal} to {fn}. Use that default for matching calls unless this task specifies an exception."


def changed_calls(con, repo, turn):
    if not turn:
        for (file, _), line in edits.changes(repo, "HEAD").items():
            if line and file.endswith(".py") and not db.excluded(con, Path(repo) / file):
                parsed = call(line)
                if parsed:
                    yield file, parsed[1]
        return
    # The log can contain superseded edits. Only inspect introduced lines still on disk.
    touched = {}
    for edit in turn.edits:
        path = (Path(turn.cwd) / edit.path).resolve()
        if (
            path.suffix != ".py"
            or not path.is_relative_to(repo)
            or SENSITIVE_PATH.search(str(path))
            or db.excluded(con, path)
            or ".git" in path.parts
        ):
            continue
        old = "\n".join(s.strip() for s in edit.old.splitlines())
        new = "\n".join(
            (x.removeprefix("+") if turn.agent == "codex" else x).strip() for x in edit.new.splitlines()
        )
        touched.setdefault(path, []).append(("\n" + old + "\n", "\n" + new + "\n"))
    for path, edits_in_file in touched.items():
        try:
            if not path.is_file() or path.stat().st_size > 131072:
                continue
            text = path.read_text()
            tree = ast.parse(text)
        except (OSError, UnicodeError, SyntaxError, ValueError, RecursionError):
            continue
        # A different binding can spell the same call. Abstain even if scope is uncertain.
        rebound = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                rebound.add(node.id)
            elif isinstance(node, ast.arg):
                rebound.add(node.arg)
            elif isinstance(node, ast.alias) and node.asname:
                rebound.add(node.asname)
            elif isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                rebound.add(node.name)
        source = [s.strip() for s in text.splitlines()]
        for node in ast.walk(tree):
            if (
                not isinstance(node, (ast.Assign, ast.AnnAssign, ast.Return, ast.Expr))
                or node.end_lineno - node.lineno > 16
            ):
                continue
            line = "\n".join(source[node.lineno - 1 : node.end_lineno])
            block = "\n" + line + "\n"
            if any(block in new and block not in old for old, new in edits_in_file):
                parsed = call(line)
                if parsed and ast.unparse(parsed[1].func).split(".")[0] not in rebound:
                    yield str(path.relative_to(repo)), parsed[1]


def findings(con, repo, turn=None):
    if db.excluded(con, repo):
        return []
    pair = None
    if turn:
        if not (turn.human or turn.automated) or preferences.scope(turn.cwd) != repo:
            return []
        if restricted(turn.request):
            return []
        _, pair = preferences.selection(con, repo, turn.request, derived=True)
    learned = rules(con, repo)
    if not learned and not pair:
        return []
    issues = []
    for file, value in changed_calls(con, repo, turn):
        location = (
            Path(file).name if re.fullmatch(r"[\w.-]{1,80}", Path(file).name) else "edited Python file"
        )
        name = ast.unparse(value.func)
        if pair and pair[1].isidentifier() and pair[2].isidentifier() and name.split(".")[0] == pair[2]:
            issues.append(
                f"{location}: {name} uses {pair[2]}. Check the approved preference for {pair[1]} on this task."
            )
        for (fn, option, literal, arity), count in learned.items():
            if name != fn or len(value.args) != arity or any(k.arg == option for k in value.keywords):
                continue
            if turn and preferences.mentions(preferences.choices(turn.request), option):
                continue
            issues.append(
                f"{location}: {fn} lacks {option}. In {count} different commits the project added {option}={literal}. Check whether this call needs it and verify the result. Keep explicit exceptions."
            )
    return list(dict.fromkeys(issues))
