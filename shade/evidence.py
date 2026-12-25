"""Keep the status of test invocations, without storing tool output."""

import hashlib
import json
import re
import shlex

CLAIM = (
    r"(?:^|[:,]\s*|\b(?:now|and|but|that|confirmed|verified)\s+)"
    r"(?:(?:the|our|all|every|entire|full|100% of)\s+){0,3}"
    r"(?:(?:tests?|(?:test )?suite|checks?|everything)\s+(?:(?:are|is|have|has|all|now)\s+){0,3}"
    r"(?:pass(?:ed|ing|es)?|green)|all green)\b"
)
LIMITED = (
    r"\b(?:before|earlier|previously|except(?:ing)?|apart from|other than|excluding|only|but|"
    r"unless|until|failed|failing|exceptions?|yesterday|last (?:week|month|night|time)|"
    r"used to|goal|according to|or so|if|would|against|when|at|ago|previous|originally|"
    r"with (?:the|an?) (?:old|previous))\b"
)
# A local run cannot contradict a claim about a specific branch, build or commit.
SCOPED = (
    r"^\s*(?:for|in|on|within|under|against|at|during|after)\s+(?!(?:(?:this|the|our|latest|current|new|final)\s+){0,3}"
    r"(?:head|revision|commit|patch|build|version|attempt|run|change|branch|summary|short|total)"
    r"\s*(?:$|[,:]|\(\d+\s*(?:/|of)\s*\d+\)))"
)
RUNNER = re.compile(
    r"(?:(?:rtk|uv run|poetry run|npx|bunx|pnpm exec) )?"
    r"(?:python(?:3(?:\.\d+)?)? -m (?:unittest|pytest)|pytest|vitest|jest|playwright test|"
    r"(?:npm|pnpm|yarn|bun) (?:run )?test|go test|cargo test|make test|node --test)(?: |$)"
)


def started(turn, key, command):
    if not isinstance(key, str) or not key or not isinstance(command, str) or len(command) > 2048:
        return
    try:
        args = shlex.split(command)
    except ValueError:
        return
    if len(args) > 3 and args[0] == "cd" and args[2] == "&&":
        args = args[3:]
        remainder = command.split("&&", 1)[1]
    else:
        remainder = command
    if not args or any(x in remainder for x in ("|", ";", "&", "\n", "$(", "\x60")):
        return
    if len(args) > 3 and args[:2] == ["nice", "-n"] and args[2].isdigit():
        args = args[3:]
    if len(args) > 2 and args[:2] == ["rtk", "test"]:
        args = args[2:]
    args[0] = args[0].split("/")[-1]
    if RUNNER.match(" ".join(args)) and not set(args) & {
        "--help",
        "--version",
        "--collect-only",
        "--listTests",
        "--list",
        "--dry-run",
        "-h",
    }:
        turn.runs[key] = (len(turn.edits), "unconfirmed", hashlib.sha256(command.encode()).hexdigest())


def finished(turn, key, code):
    if (
        isinstance(key, str)
        and key in turn.runs
        and type(code) is int
        and turn.runs[key][1] == "unconfirmed"
    ):
        turn.runs[key] = (turn.runs[key][0], "failed" if code else "success", turn.runs[key][2])


def exit_code(output):
    if not isinstance(output, str):
        return None
    try:
        result = json.loads(output)
    except ValueError:
        result = None
    if isinstance(result, dict):
        return result.get("exit_code")
    match = re.search(r"(?m)^Process exited with code (\d+)\s*$", output.split("\nOutput:", 1)[0][:500])
    return int(match[1]) if match else None


def prose(text, replacement=""):
    # Keep quoted targets distinct from the current revision without interpreting literals.
    return re.sub(
        r'(?:\x60\x60\x60|~~~)[\s\S]*?(?:\x60\x60\x60|~~~|\Z)|\x60[^\x60\n]*\x60|"[^"\n]*"|“[^”\n]*”|‘[^’\n]*’|'
        r"(?<!\w)'[^'\n]*'(?!\w)|^(?:[ \t]*>|    |\t).*$|https?://\S+|&(?:#\d+|#x[\da-fA-F]+|\w+);",
        replacement,
        text,
        flags=re.M,
    )


def claims_success(text):
    text = prose(text, "[quoted]")
    for part in re.split(r"[.!;\n]+|,\s*(?=(?:but )?now\b)", text.replace("**", ""), flags=re.I):
        clause = part.strip(" -#\t")
        if "?" in clause:
            continue
        for match in re.finditer(CLAIM, clause, re.I):
            prefix = clause[: match.start()]
            # A heading or a subordinate clause needs affirmative attribution.
            if match[0].lower().startswith((":", "that ")) and not re.fullmatch(
                r"(?:i |we )?(?:(?:have |just )?(?:confirmed|verified|checked|found|ran|observed)|"
                r"(?:local |test |final )?(?:verification|checks?|results?|tests?|testing|status|summary))\s*",
                prefix,
                re.I,
            ):
                continue
            if re.search(
                r"\b(?:not|never|if|whether|would|could|cannot|can['’]?t|unable|unsure|doubt|"
                r"plan|goal|claims?|says?|said|reads?|wrote|reported|asked|expects?|expected|"
                r"wish(?:es)?|hopes?|example|suppose|assum(?:e|ing)|hypothetical|"
                r"no (?:evidence|way|proof|confirmation)|maybe|reportedly)\b",
                prefix,
                re.I,
            ):
                continue
            if re.search(
                r"\b(?:before|earlier|previous(?:ly)?|ago|yesterday|originally)\b", prefix, re.I
            ) and not re.search(r"\bnow\b", match[0], re.I):
                continue
            tail = clause[match.end() :]
            if re.match(SCOPED, prefix, re.I) or re.match(
                SCOPED, re.sub(r"^\s*locally\b", "", tail, flags=re.I), re.I
            ):
                continue
            if any(a != b for a, b in re.findall(r"\b(\d+)\s*(?:of|/)\s*(\d+)\b", tail, re.I)):
                continue
            if not re.search(LIMITED, tail, re.I):
                return True
    return False


def gap(turn, verified_only=False):
    if not turn.edits or not claims_success(turn.final):
        return ""
    if verified_only:
        current = {
            key: result for revision, result, key in turn.runs.values() if revision == len(turn.edits)
        }
        if "failed" not in current.values():
            return ""
    if not turn.runs:
        return "No recognized test run was recorded."
    edits, status, _ = next(reversed(turn.runs.values()))
    if edits != len(turn.edits):
        return "The last recorded test run started before the final edit."
    if status == "success":
        # A later successful suite cannot settle a different failed command.
        results = {key: result for revision, result, key in turn.runs.values() if revision == edits}
        if any(value != "success" for value in results.values()):
            return "Another test command on this revision has no passing result."
        return ""
    if status == "failed":
        return "The last recorded test command returned a failure."
    return "The last test command has no confirmed result."
