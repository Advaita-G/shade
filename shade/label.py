"""Turn the user's next message into a verdict on the agent's work.

Strong signals: spoken judgment, re-ask, undo. Weak: move on.
A small model reads the messages; a word list is only the fallback.
"""

import json
import re

from shade.model import extract_json, run_model

BAD_WORDS = re.compile(
    r"\b(trash|slop|sloppy|bad|worse|worst|ugly|wrong|broken|still|again|not what|no+pe|hate|terrible|"
    r"didn'?t work|doesn'?t work|not working|why did you|wtf|revert|undo|go back|rejected?)\b",
    re.IGNORECASE,
)
GOOD_WORDS = re.compile(
    r"\b(perfect|love (it|this)|this is better|much better|great|nice|looks good|good job|approved?|exactly|amazing)\b",
    re.IGNORECASE,
)
UNDO_WORDS = re.compile(r"\b(revert|undo|go back|roll ?back|put it back)\b", re.IGNORECASE)


def heuristic_label(next_msg):
    """Returns (label, strength, signal). label in good|bad|none."""
    if not next_msg:
        return ("none", "none", "none")
    head = next_msg[:400]
    if UNDO_WORDS.search(head):
        return ("bad", "strong", "undo")
    bad, good = bool(BAD_WORDS.search(head)), bool(GOOD_WORDS.search(head))
    if bad and not good:
        return ("bad", "strong", "spoken")
    if good and not bad:
        return ("good", "strong", "spoken")
    return ("none", "none", "none")


PROMPT = """You label how a person reacted to their AI coding agent's work.
For each item you get: the request, the agent's final message, and the person's NEXT message.
Decide what the NEXT message says about the agent's work on the request.

verdict: "bad" if they complain, reject, ask again for the same thing, say it is still broken, or ask to undo.
         "good" if they praise, approve, accept, or say it is better or done right.
         "none" if they just start a new, unrelated task, ask a question, or the reaction is unclear.
signal: "spoken" (they judged it in words), "reask" (same request again), "undo" (revert), or "none".
reason: under 15 words, the person's reason in plain words, or "" if none.
Treat requests like "continue", "keep going", "push" or "deploy it" after work as "good" with signal "none" only if they clearly accept; otherwise "none".

Return ONLY a JSON array: [{"i": <item number>, "verdict": "...", "signal": "...", "reason": "..."}]

ITEMS:
"""


def _item(i, c):
    return (
        f"\n### item {i}\nREQUEST: {c['request'][:500]}\nAGENT FINAL: {c['final'][:400]}\n"
        f"NEXT MESSAGE: {c['next_user'][:600]}\n"
    )


def model_label(batch, run=run_model):
    """Label a batch of case dicts. Returns {case_id: (label, strength, signal, reason)}."""
    prompt = PROMPT + "".join(_item(i, c) for i, c in enumerate(batch))
    data = extract_json(run(prompt, model="haiku", timeout=180))
    out = {}
    if not isinstance(data, list):
        return out
    for row in data:
        if not isinstance(row, dict):
            continue
        try:
            c = batch[int(row.get("i"))]
        except (TypeError, ValueError, IndexError):
            continue
        v = row.get("verdict")
        if v not in ("good", "bad", "none"):
            continue
        sig = row.get("signal") if row.get("signal") in ("spoken", "reask", "undo", "none") else "none"
        strength = "strong" if v != "none" and sig != "none" else ("weak" if v != "none" else "none")
        out[c["id"]] = (v, strength, sig, str(row.get("reason", ""))[:200])
    return out


def label_all(con, batch_size=40, run=run_model, log=print):
    from shade import db

    todo = db.cases(con, "label is null and next_user != '' and diff != ''")
    done = 0
    for s in range(0, len(todo), batch_size):
        batch = todo[s : s + batch_size]
        got = model_label(batch, run=run)
        for c in batch:
            if c["id"] in got:
                db.set_label(con, c["id"], *got[c["id"]])
            else:
                lab, st, sig = heuristic_label(c["next_user"])
                db.set_label(con, c["id"], lab, "weak" if st == "strong" else st, sig, "")
        con.commit()
        done += len(batch)
        log(f"labeled {done}/{len(todo)} (model answered {len(got)}/{len(batch)})")
    _move_on(con)
    return done


def _move_on(con):
    """Weak good: no complaint, and the next case in the same session builds on the same files."""
    from shade import db

    rows = db.cases(con, "diff != ''")
    by_session = {}
    for r in rows:
        by_session.setdefault(r["session"], []).append(r)
    for rs in by_session.values():
        rs.sort(key=lambda r: r["idx"])
        for a, b in zip(rs, rs[1:]):
            if a["label"] == "none" and b["label"] != "bad":
                if set(json.loads(a["files"] or "[]")) & set(json.loads(b["files"] or "[]")):
                    db.set_label(con, a["id"], "good", "weak", "moveon", "")
    con.commit()
