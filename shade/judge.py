"""The Judge: predicts the user's verdict on new agent work.

It never sees the user's reaction to the work it judges.
Modes: "none" (no memory), "notes" (the user's written notes), "shade" (real past cases).
"""

import re

from shade.model import extract_json, instant, observed_before, run_model
from shade.retrieve import BM25, case_text

DONE_CLAIM = re.compile(
    r"\b(done|fixed|works|working|passing|pass(es)?|complete[d]?|ready|shipped|deployed|verified)\b",
    re.IGNORECASE,
)
TEST_CLAIM = re.compile(r"\b(tests? (pass|passing|passed)|all green)\b", re.IGNORECASE)
TEST_CMD = re.compile(
    r"\b(pytest|unittest|npm (run )?test|vitest|jest|go test|cargo test|playwright|rtk test|make test)\b"
)

HEADER = """You are a copy of one specific person, acting as their reviewer.
Predict how THIS person would react to their AI agent's work below: would they accept it ("good") or reject it ("bad")?
Judge by their standards, not general best practice.
"""

FOOTER = """
Return ONLY JSON:
{"verdict": "good" | "bad" | "unsure", "confidence": <0.0 to 1.0>, "because": "<under 25 words>",
 "like_case": "<id of the most similar past case, or empty>", "fix_hint": "<under 20 words, or empty>"}
"""


def process_facts(case):
    """Cheap machine checks. Returned as facts for the Judge."""
    facts = []
    final = case.get("final") or ""
    cmds = case.get("commands") or ""
    if TEST_CLAIM.search(final) and not TEST_CMD.search(cmds):
        facts.append("Tests claimed, but no test command found in the recorded work.")
    return facts


def new_work_block(case):
    facts = process_facts(case)
    return (
        f"\n## NEW WORK TO JUDGE\nREQUEST: {(case.get('request') or '')[:1500]}\n"
        f"FILES: {case.get('files', '')}\nCHANGES:\n{(case.get('diff') or '')[:6000]}\n"
        f"AGENT FINAL MESSAGE: {(case.get('final') or '')[:1500]}\n"
        + (f"FACTS: {' '.join(facts)}\n" if facts else "")
    )


def past_block(c):
    return (
        f"\n### case {c['id']} ({(c.get('ts') or '')[:10]}) VERDICT: {c['label']}\n"
        f"REQUEST: {(c.get('request') or '')[:400]}\nCHANGES: {(c.get('diff') or '')[:900]}\n"
        f"AGENT SAID: {(c.get('final') or '')[:300]}\n"
        f"THEIR REACTION: {(c.get('next_user') or '')[:300]}\n"
        + (f"WHY: {c['reason']}\n" if c.get("reason") else "")
    )


def build_prompt(case, history=(), notes="", mode="shade", k=8):
    parts = [HEADER]
    if mode == "notes" and notes:
        parts.append("\n## THIS PERSON'S WRITTEN NOTES AND RULES\n" + notes[:30000])
    if mode == "shade":
        cutoff = instant(case.get("ts"))
        labeled = [
            h
            for h in history
            if h.get("label") in ("good", "bad") and observed_before(h, cutoff, case.get("session"))
        ]
        if labeled:
            idx = BM25([case_text(h) for h in labeled]).top(case_text(case), k)
            picked = [labeled[i] for i in idx]
            if len(picked) < k:  # fill with the most recent cases so the Judge always sees real verdicts
                seen = {p["id"] for p in picked}
                picked += [h for h in reversed(labeled) if h["id"] not in seen][: k - len(picked)]
            parts.append("\n## REAL PAST CASES WITH THIS PERSON'S VERDICTS")
            parts.extend(past_block(c) for c in picked)
    parts.append(new_work_block(case))
    parts.append(FOOTER)
    return "".join(parts)


def judge(case, history=(), notes="", mode="shade", model="sonnet", run=run_model, timeout=120):
    prompt = build_prompt(case, history, notes, mode)
    return parse_prediction(run(prompt, model=model, timeout=timeout)) or {
        "verdict": "unsure",
        "confidence": 0.0,
        "because": "judge gave no answer",
        "like_case": "",
        "fix_hint": "",
    }


def parse_prediction(text):
    data = extract_json(text)
    if not isinstance(data, dict) or data.get("verdict") not in ("good", "bad", "unsure"):
        return None
    try:
        conf = max(0.0, min(1.0, float(data.get("confidence", 0))))
    except (TypeError, ValueError):
        conf = 0.0
    return {
        "verdict": data["verdict"],
        "confidence": conf,
        "because": str(data.get("because", ""))[:300],
        "like_case": str(data.get("like_case", ""))[:100],
        "fix_hint": str(data.get("fix_hint", ""))[:200],
    }
