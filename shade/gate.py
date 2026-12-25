"""The Gate: called by the agent's Stop hook. Blocks "done" only when Shade is confident the user would reject.

Fails open: any error, timeout or missing data lets the agent finish.
"""

import hashlib
import json
import os
from contextlib import closing

from shade import db
from shade.judge import DONE_CLAIM, TEST_CLAIM
from shade.local import review as run_judge

MIN_CASES = 30
MAX_BLOCKS = 2
DEFAULT_BLOCK_AT = 0.8


def _log(con, task, verdict, conf, action, reason):
    con.execute(
        "insert into gate_log(task, verdict, confidence, action, reason) values(?,?,?,?,?)",
        (task, verdict, conf, action, reason[:300]),
    )
    con.commit()


def decide(event, con, judge=run_judge, parse=None):
    """Returns (action, message). action in allow|block."""
    if os.environ.get("SHADE_INNER"):
        return "allow", "inner call"
    if not db.state_get(con, "gate_on", False):
        return "allow", "gate off"
    path = event.get("transcript_path")
    if not path:
        return "allow", "no transcript"
    if parse is None:
        if event.get("agent") == "codex":
            from shade.collect.codex import parse_session as parse
        else:
            from shade.collect.claude import parse_session as parse
    turns = parse(path)
    if not turns:
        return "allow", "no turns"
    t = turns[-1]
    if t.request.strip().lower().rstrip(".!") == "ship it":
        return "allow", "override"
    if not t.edits:
        return "allow", "no edits"
    if not (DONE_CLAIM.search(t.final or "") or TEST_CLAIM.search(t.final or "")):
        return "allow", "no done claim"
    history = db.cases(con, "label in ('good','bad')")
    if len(history) < MIN_CASES:
        return "allow", f"learning ({len(history)} cases)"
    task = t.case_id
    blocks = db.state_get(con, f"blocks:{task}", 0)
    if blocks >= MAX_BLOCKS:
        _log(con, task, "", 0, "allow", "block limit reached")
        return "allow", "block limit reached"
    case = {
        "id": task,
        "session": t.session,
        "ts": t.ts,
        "request": t.request,
        "diff": t.diff_text(),
        "final": t.final,
        "files": json.dumps(sorted({e.path for e in t.edits})),
        "commands": json.dumps(t.commands[-30:]),
    }
    key = "review:" + hashlib.sha256(json.dumps(case, sort_keys=True).encode()).hexdigest()
    verdict = db.cache_get(con, key)
    if verdict is None:
        verdict = judge(case, history, mode="shade", timeout=60)
        db.cache_put(con, key, verdict)
    block_at = db.state_get(con, "block_at", DEFAULT_BLOCK_AT)
    if verdict["verdict"] == "bad" and verdict["confidence"] >= block_at:
        db.state_put(con, f"blocks:{task}", blocks + 1)
        msg = f"Shade: {verdict['because']}"
        if verdict.get("like_case"):
            msg += f" (related case {verdict['like_case']})"
        if verdict.get("fix_hint"):
            msg += f" Fix: {verdict['fix_hint']}"
        _log(con, task, "bad", verdict["confidence"], "block", msg)
        return "block", msg
    _log(con, task, verdict["verdict"], verdict["confidence"], "allow", verdict.get("because", ""))
    return "allow", verdict.get("because", "")


def main(stdin_text, db_path=None):
    try:
        event = json.loads(stdin_text or "{}")
        with closing(db.connect(db_path)) as con:
            action, msg = decide(event, con)
    except Exception:  # fail open: never trap the agent
        return 0
    if action == "block":
        print(json.dumps({"decision": "block", "reason": msg}))
    return 0
