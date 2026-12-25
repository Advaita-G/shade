"""Parse Claude Code transcripts (~/.claude/projects/**/*.jsonl) into turns.

A turn = one human request plus all agent work until the next human message.
Sidechain (subagent) work rolls up into the parent turn.
"""

import json
from pathlib import Path

from shade import evidence
from shade.collect import lines
from shade.records import redact

EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
NOISE_PREFIXES = (
    "You label how a person",
    "You are a copy of one specific person",
    "<local-command",
    "<command-name>",
    "<task-notification",
    "<system-reminder",
    "Stop hook feedback",
    "Caveat:",
)


def _human_text(d, include_sdk=False):
    if d.get("type") != "user" or d.get("isMeta"):
        return None
    if d.get("isSidechain"):
        return None
    origin = d.get("turnOrigin")
    source = d.get("promptSource")
    if (
        origin not in (None, "human")
        and source not in ("typed", "queued")
        and not (include_sdk and origin == "sdk" and source == "sdk")
    ):
        return None
    c = (d.get("message") or {}).get("content")
    if isinstance(c, list):
        texts = [x.get("text", "") for x in c if isinstance(x, dict) and x.get("type") == "text"]
        if not texts or any(isinstance(x, dict) and x.get("type") == "tool_result" for x in c):
            return None
        c = "\n".join(texts)
    if not isinstance(c, str) or not c.strip():
        return None
    s = c.strip()
    if s.startswith(NOISE_PREFIXES):
        return None
    return s


def _edits_from(block):
    from shade.model import Edit

    name = block.get("name")
    inp = block.get("input") or {}
    path = inp.get("file_path") or inp.get("notebook_path") or ""
    if name == "Edit":
        return [Edit(path, inp.get("old_string", ""), inp.get("new_string", ""))]
    if name == "Write":
        return [Edit(path, "", inp.get("content", ""))]
    if name == "MultiEdit":
        return [
            Edit(path, e.get("old_string", ""), e.get("new_string", "")) for e in inp.get("edits", [])
        ]
    if name == "NotebookEdit":
        return [Edit(path, "", inp.get("new_source", ""))]
    return []


def parse_session(path, recent=False, *, make_turn=None):
    return list(iter_session(path, recent, make_turn=make_turn))


def iter_session(path, recent=False, *, make_turn=None):
    if make_turn is None:
        from shade.model import Turn as make_turn

    path = Path(path)
    index, cur = 0, None
    session = path.stem
    for line in lines(path, recent):
        try:
            d = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(d, dict) or not isinstance(d.get("message") or {}, dict):
            continue
        if cur and d.get("type") == "user" and not d.get("isSidechain") and cur.runs:
            content = (d.get("message") or {}).get("content")
            for block in content if isinstance(content, list) else []:
                if not isinstance(block, dict) or block.get("type") != "tool_result":
                    continue
                error = block.get("is_error")
                result = d.get("toolUseResult")
                if isinstance(result, dict) and (
                    result.get("backgroundTaskId") or result.get("interrupted")
                ):
                    continue
                if isinstance(error, bool):
                    evidence.finished(cur, block.get("tool_use_id"), int(error))
        human = _human_text(d, include_sdk=recent)
        if human is not None:
            # Preserve legacy case indices even for synthetic SDK turns.
            typed = d.get("turnOrigin") in (None, "human") and d.get("promptSource") in (
                None,
                "typed",
                "queued",
            )
            if cur is not None:
                cur.next_user = human if typed else ""
                cur.feedback_ts = d.get("timestamp", "") if typed else ""
                yield cur
                index += 1
            cur = make_turn(
                session=d.get("sessionId") or session,
                index=index,
                ts=d.get("timestamp", ""),
                cwd=d.get("cwd", ""),
                agent="claude",
                request=human,
                human=typed,
                automated=d.get("promptSource") == "sdk",
                interactive=typed
                and (d.get("turnOrigin") == "human" or d.get("promptSource") in ("typed", "queued")),
            )
            continue
        if cur is None or d.get("type") != "assistant":
            continue
        content = (d.get("message") or {}).get("content")
        if not isinstance(content, list):
            continue
        for b in content:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use":
                if b.get("name") in EDIT_TOOLS:
                    cur.edits.extend(_edits_from(b))
                elif b.get("name") == "Bash":
                    cmd = (b.get("input") or {}).get("command", "")
                    if cmd:
                        cur.commands.append(redact(cmd)[:300])
                        if not d.get("isSidechain"):
                            evidence.started(cur, b.get("id"), cmd)
            elif b.get("type") == "text" and not d.get("isSidechain"):
                t = b.get("text", "").strip()
                if t:
                    cur.final = t
    if cur is not None:
        yield cur
