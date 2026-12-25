"""Parse Codex sessions (~/.codex/sessions/**/*.jsonl) into turns.

Codex edits through apply_patch, sometimes wrapped inside an exec call.
We find patch blocks in any tool call input.
"""

import json
import re
from pathlib import Path

from shade import evidence
from shade.collect import lines
from shade.records import redact

FILE_HEADER = re.compile(r"\*\*\* (Update|Add) File: ([^\n`'\"]+)")
NOISE_PREFIXES = ("<", "# AGENTS.md", "<environment_context", "<user_instructions", "<turn_aborted")


def _patch_edits(text):
    edits = []
    heads = list(FILE_HEADER.finditer(text))
    for i, m in enumerate(heads):
        from shade.model import Edit

        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        body = text[m.end() : end]
        stop = body.find("*** End Patch")
        if stop != -1:
            body = body[:stop]
        body = body.replace("\\n", "\n")
        old = "\n".join(l[1:] for l in body.splitlines() if l.startswith("-"))
        new = "\n".join(l for l in body.splitlines() if l.startswith("+") or m.group(1) == "Add")
        edits.append(Edit(m.group(2).strip(), old, new))
    return edits


def _text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(x.get("text", "") for x in content if isinstance(x, dict))
    return ""


def _direct_call(raw):
    # Accept only a single, literal, unmodified result. Never run a logged script.
    if len(raw) > 4096:
        return {}
    wrapper = re.fullmatch(
        r"\s*text\(\s*await\s+tools\.exec_command\((\{.*\})\)\s*\)\s*;?\s*", raw, re.S
    )
    if wrapper:
        raw = re.sub(
            r"([{,])\s*(cmd|workdir|yield_time_ms|max_output_tokens)\s*:", r'\1"\2":', wrapper[1]
        )
    try:
        args = json.loads(raw)
    except ValueError:
        return {}
    return args if isinstance(args, dict) else {}


def _result(p):
    output = p.get("output")
    if p["type"] == "custom_tool_call_output":
        if (
            not isinstance(output, list)
            or len(output) != 2
            or not all(isinstance(b, dict) for b in output)
        ):
            return
        if not str(output[0].get("text")).startswith("Script completed"):
            return
        output = output[1].get("text")
        if not isinstance(output, str) or not output.lstrip().startswith("{"):
            return
    return evidence.exit_code(output)


def parse_session(path, recent=False, *, make_turn=None):
    return list(iter_session(path, recent, make_turn=make_turn))


def iter_session(path, recent=False, *, make_turn=None):
    if make_turn is None:
        from shade.model import Turn as make_turn

    path = Path(path)
    index, cur = 0, None
    session, cwd, ts = path.stem, "", ""
    human = True
    automated = False
    source = None
    for line in lines(path, recent):
        try:
            d = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(d, dict):
            continue
        p = d.get("payload") or {}
        if not isinstance(p, dict):
            continue
        if d.get("type") == "session_meta":
            session = p.get("id") or session
            cwd = p.get("cwd", "")
            ts = p.get("timestamp", "") or d.get("timestamp", "")
            source = p.get("source")
            human = not p.get("forked_from_id") and not isinstance(source, dict) and source != "exec"
            automated = source == "exec" and not p.get("forked_from_id")
            continue
        if d.get("type") != "response_item":
            continue
        kind = p.get("type")
        if kind == "message" and p.get("role") == "user":
            t = _text(p.get("content")).strip()
            if not t or t.startswith(NOISE_PREFIXES):
                continue
            if cur is not None:
                cur.next_user = t
                cur.feedback_ts = d.get("timestamp", "")
                yield cur
                index += 1
            cur = make_turn(
                session=session,
                index=index,
                ts=d.get("timestamp", ts),
                cwd=cwd,
                agent="codex",
                request=t,
                human=human,
                automated=automated,
                interactive=human and source in ("cli", "vscode"),
            )
        elif cur is None:
            continue
        elif (
            kind in ("function_call_output", "custom_tool_call_output") and p.get("call_id") in cur.runs
        ):
            evidence.finished(cur, p.get("call_id"), _result(p))
        elif kind in ("custom_tool_call", "function_call"):
            raw = p.get("input") or p.get("arguments") or ""
            raw = raw if isinstance(raw, str) else json.dumps(raw)
            found = _patch_edits(raw)
            cur.edits.extend(found)
            if not found and p.get("name") in ("exec", "shell", "exec_command"):
                cur.commands.append(redact(raw)[:300])
                args = _direct_call(raw)
                evidence.started(cur, p.get("call_id"), args.get("cmd") or args.get("command"))
        elif kind == "message" and p.get("role") == "assistant":
            t = _text(p.get("content")).strip()
            if t:
                cur.final = t
    if cur is not None:
        yield cur
