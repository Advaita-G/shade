"""Habit Finder: groups rejected work into repeated mistakes, with real examples."""

from collections import defaultdict

from shade import db
from shade.model import extract_json, run_model

TAG_PROMPT = """Each item is AI agent work that a person rejected, with their reaction.
Name the agent's MISTAKE in 2 to 6 plain words (for example "claimed done without testing",
"generic bland layout", "ignored the reference", "too much text"). Reuse the same name for the same kind of mistake.
Names so far: {names}
Return ONLY JSON: [{{"i": <n>, "mistake": "<name>"}}]
ITEMS:
"""

MERGE_PROMPT = """Merge these mistake names into at most 12 groups of the same mistake.
Use a clear 2 to 6 word name for each group. Return ONLY JSON: {{"<old name>": "<group name>", ...}}
NAMES:
{names}
"""


def group(tags):
    """tags: {case_id: name}. Returns list of {name, count, cases} sorted by count."""
    g = defaultdict(list)
    for cid, name in tags.items():
        if name:
            g[name].append(cid)
    return sorted(
        ({"name": n, "count": len(c), "cases": c} for n, c in g.items()), key=lambda h: -h["count"]
    )


def find_habits(con, run=run_model, batch_size=40, log=print):
    bad = db.cases(con, "label='bad'")
    names = {r["tag"] for r in bad if r["tag"]}
    todo = [r for r in bad if not r["tag"]]
    for s in range(0, len(todo), batch_size):
        batch = todo[s : s + batch_size]
        items = "".join(
            f"\n### item {i}\nREQUEST: {c['request'][:300]}\nAGENT SAID: {c['final'][:200]}\n"
            f"REACTION: {c['next_user'][:300]}\n"
            for i, c in enumerate(batch)
        )
        data = extract_json(
            run(
                TAG_PROMPT.format(names=", ".join(sorted(names)) or "none") + items,
                model="haiku",
                timeout=180,
            )
        )
        for row in data if isinstance(data, list) else []:
            try:
                c = batch[int(row["i"])]
            except (KeyError, TypeError, ValueError, IndexError):
                continue
            name = str(row.get("mistake", "")).strip().lower()[:60]
            if name:
                db.set_tag(con, c["id"], name)
                names.add(name)
        con.commit()
        log(f"tagged {min(s + batch_size, len(todo))}/{len(todo)}")
    tags = {r["id"]: r["tag"] for r in db.cases(con, "label='bad' and tag is not null")}
    raw = group(tags)
    mapping = extract_json(
        run(MERGE_PROMPT.format(names="\n".join(h["name"] for h in raw)), model="haiku", timeout=180)
    )
    if isinstance(mapping, dict):
        tags = {cid: str(mapping.get(n, n)).lower() for cid, n in tags.items()}
    habits = group(tags)
    db.state_put(con, "habits", habits)
    return habits
