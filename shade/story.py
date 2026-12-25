"""The whole story of a chat for the second look: what was asked before, each step of the last turn, and its pictures.

A reader that saw only the last reply could not tell good work from bad. See docs/LOOK.md.
"""

import base64
import binascii
import json
import re
from pathlib import Path

from shade.collect import claude, codex, lines
from shade.records import redact

CHAT = 16
STEPS = 70
PICTURES = {"image/png", "image/jpeg"}
BIG = 6_000_000  # letters in one encoded picture
DATA_URL = re.compile(r"data:(image/\w+);base64,(.+)", re.S)


def _json(value):
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _short(text, size):
    text = redact(text).strip()
    return text if len(text) <= size else text[:140] + " ... " + text[-200:]


def _picture(kind, data):
    if kind not in PICTURES or not isinstance(data, str) or len(data) > BIG:
        return None
    try:
        return base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        return None


def _claude(d):
    """Yield (what, call id, value). A helper agent's own steps are left out."""
    if d.get("isSidechain") or not isinstance(d.get("message") or {}, dict):
        return
    message = d.get("message") or {}
    content = message.get("content")
    for b in content if isinstance(content, list) else []:
        if not isinstance(b, dict):
            continue
        kind = b.get("type")
        if kind == "text" and d.get("type") == "assistant":
            yield "says", None, b.get("text") or ""
        elif kind == "tool_use":
            i = b.get("input") if isinstance(b.get("input"), dict) else {}
            shown = next((i[k] for k in ("command", "file_path", "description", "query", "url") if i.get(k)), i)
            yield "does", b.get("id"), f"{b.get('name', '')} {_json(shown)}"
        elif kind == "tool_result":
            parts = b.get("content")
            for part in parts if isinstance(parts, list) else [dict(type="text", text=_json(parts or ""))]:
                if isinstance(part, dict) and part.get("type") == "image":
                    yield "sees", b.get("tool_use_id"), part.get("source")
                elif isinstance(part, dict) and part.get("type") == "text":
                    yield "gets", b.get("tool_use_id"), part.get("text") or ""
        elif kind == "image" and d.get("type") == "user":
            yield "shown", None, b.get("source")


def _codex(d):
    p = d.get("payload")
    if d.get("type") != "response_item" or not isinstance(p, dict):
        return
    kind = p.get("type")
    if kind == "message":
        content = p.get("content")
        for part in content if isinstance(content, list) else []:
            if not isinstance(part, dict):
                continue
            if part.get("type") == "output_text" and p.get("role") == "assistant":
                yield "says", None, part.get("text") or ""
            elif part.get("type") == "input_image" and p.get("role") == "user":
                yield "shown", None, _url(part.get("image_url"))
    elif kind in ("function_call", "custom_tool_call"):
        yield "does", p.get("call_id"), f"{p.get('name', '')} {_json(p.get('arguments') or p.get('input') or '')}"
    elif kind in ("function_call_output", "custom_tool_call_output"):
        out = p.get("output")
        for part in out if isinstance(out, list) else [dict(type="input_text", text=_json(out or ""))]:
            if isinstance(part, dict) and part.get("type") == "input_image":
                yield "sees", p.get("call_id"), _url(part.get("image_url"))
            elif isinstance(part, dict):
                yield "gets", p.get("call_id"), part.get("text") or ""


def _url(value):
    found = DATA_URL.fullmatch(value) if isinstance(value, str) else None
    return dict(type="base64", media_type=found[1], data=found[2]) if found else None


def read(path, agent, start, end="", private=lambda text: False):
    """The steps and pictures between two times. Results of a step that touches a private path stay out."""
    events, steps, hidden = _claude if agent == "claude" else _codex, [], set()
    shown, seen = [], []
    for line in lines(Path(path)):
        if '"timestamp"' not in line:
            continue
        try:
            d = json.loads(line)
        except (ValueError, RecursionError):
            continue
        ts = d.get("timestamp") if isinstance(d, dict) else None
        if not isinstance(ts, str) or ts < start or (end and ts >= end):
            continue
        for what, call, value in events(d):
            if what == "says":
                steps.append("SAYS " + redact(value)[:500])
            elif what == "does":
                if private(value):
                    hidden.add(call)
                    steps.append("DOES something with a private file")
                else:
                    steps.append("DOES " + redact(value)[:300])
            elif call is not None and call in hidden:
                continue
            elif what == "gets":
                steps.append("GETS " + _short(value, 360))
            else:
                if what == "sees":
                    steps.append("SEES a picture")
                source = value if isinstance(value, dict) else {}
                picture = _picture(source.get("media_type"), source.get("data"))
                if picture:
                    (shown if what == "shown" else seen).append(picture)
                    del shown[:-1], seen[:-2]
    if len(steps) > STEPS:
        steps = steps[:15] + [f"[{len(steps) - STEPS} steps cut]"] + steps[-(STEPS - 15):]
    return [s[:330] for s in steps], shown + seen


def chat(earlier):
    """What was asked before in this chat and how each reply ended. The last three replies keep more."""
    kept = earlier[-CHAT:]
    return [dict(asked=redact(t.request)[:500], reply=redact(t.final)[-(600 if n >= len(kept) - 3 else 160):])
            for n, t in enumerate(kept)]


def earlier(path, agent, before):
    parser = claude if agent == "claude" else codex
    return [t for t in parser.iter_session(path) if t.ts < before]
