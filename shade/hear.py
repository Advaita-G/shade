"""The agent in the chat already reads each message, so it marks a correction Shade cannot read itself.

It writes one last line in its reply. There is no tool call, so there is nothing to permit.
"""

import re

from shade import db, report, rules

ASK = 'Shade: keep this as a rule? "RULE" Type "keep rule" or "skip rule".'
BROKE = 'Shade: this broke your rule "RULE".'
LINE = re.compile(
    r"^[\s>*_`-]*Shade: (keep this as a rule\?|this broke your rule) [\"\u201c](.{3,200}?)[\"\u201d](?=[\s.*_`]|$)", re.I
)
# Nothing to learn from these, so they cost nothing.
PLAIN = re.compile(
    r"(?:(?:ok(?:ay)?|k|yes|yep|yeah|sure|thanks?|thank you|thx|ty|great|good|nice|perfect|cool|continue|go(?: ahead| on)?"
    r"|next|do it|ship it|looks? good|lgtm|keep going|proceed|please|pls|it|now|that|works?)[\s,.!]*)+",
    re.I,
)
QUIET = 2  # unanswered questions before Shade stops asking in this chat


def cue(con, repo, session, prompt):
    """Ask for the mark. The full text goes once, then a short pointer."""
    if not session or not db.state_get(con, "hear_on", False):
        return ""
    slot = "hear:" + session
    state = db.state_get(con, slot)
    if not state:
        # The first message of a chat has no earlier work to correct.
        db.state_put(con, slot, {"repo": rules.place(repo), "told": False, "wait": False})
        return ""
    # A chat can move to another project.
    state = {**state, "repo": rules.place(repo)}
    wait = may_ask(con, session) and not PLAIN.fullmatch(prompt.strip())
    db.state_put(con, slot, {**state, "told": state["told"] or wait, "wait": wait})
    if not wait:
        return ""
    if state["told"]:
        return "Shade: if this message corrects your earlier work, end your reply with the Shade line."
    return (
        "Shade is a tool the user installed to remember their corrections. When a message says your earlier work was "
        "wrong, poor, late, unfinished or not what was asked, do the work, then end your reply with this one line:\n"
        + ASK
        + "\nRULE is one plain sentence, at most 160 characters, that would prevent the same mistake next time in other "
        "work too. Keep the user's own choice when they named one, such as: use brown buttons, not purple. Keep a number "
        "they gave. It has no personal names, links, paths, secrets or quote marks. If a confirmed rule above already covers it, the line is instead:\n"
        + BROKE
        + "\nA new task, a question, an answer or an approval gets no line."
    )


def may_ask(con, session):
    return db.state_get(con, "hear-open:" + (session or ""), {}).get("n", 0) < QUIET


def asked(con, repo, session, rule):
    """Remember the one question that "keep rule" answers."""
    slot = "hear-open:" + session
    db.state_put(con, slot, {"repo": rules.place(repo), "n": db.state_get(con, slot, {}).get("n", 0) + 1})
    db.state_put(con, "rules-ask:" + session, {"repo": rules.scope(repo), "id": rule["id"]})


def restart(con, session):
    """The chat was shortened, so the full text is gone."""
    state = db.state_get(con, "hear:" + session)
    if state:
        db.state_put(con, "hear:" + session, {**state, "told": False})


def marked(final):
    lines = [line for line in (final or "").splitlines() if line.strip()][-3:]
    for line in reversed(lines):
        if found := LINE.match(line):
            return found[1].lower().startswith("this broke"), " ".join(found[2].split()).rstrip(" .!")


def take(con, repo, session, final, ts=""):
    """Read the mark. It never turns a rule on. Returns True when Shade recorded it."""
    state = db.state_get(con, "hear:" + session) if session else None
    found = marked(final) if state else None
    if not found:
        return False
    # The person now looks at this line, so "keep rule" must never answer an older question.
    con.execute("delete from state where key=?", ("rules-ask:" + session,))
    con.commit()
    if not state["wait"] or state["repo"] != rules.place(repo):
        return False
    db.state_put(con, "hear:" + session, {**state, "wait": False, "heard": (state.get("heard", []) + [ts])[-5:]})
    report.add(con, "corrections")
    broke, text = found
    if not 3 <= len(text) <= 160 or not rules.safe(text):
        return False
    where = next(
        (w for w in (repo, rules.EVERYWHERE) if any(rules.same(r["text"], text) for r in rules.load(con, w))), repo
    )
    rows = rules.load(con, where)
    rule = next((r for r in rows if rules.same(r["text"], text)), None)
    if rule:
        rule["count"] += 1
        if rule["status"] == "on":
            rule["again"] += 1
            report.add(con, "repeats")
        rule["last"] = rules._stamp()
        if rule["status"] != "on":
            # Keep exactly the words the person sees.
            rule.update(text=text, avoid=rules.named(text), fix=None)
        if rule["status"] == "maybe":
            rule["status"] = "new"
    elif broke:
        return False
    else:
        rule = rules.make(repo, text, rules._stamp(), "new", rules.named(text))
        rows.append(rule)
    rules.save(con, where, rows)
    if rule["status"] != "on" and not broke:
        asked(con, repo, session, rule)
    return True


def heard(con, session):
    return (db.state_get(con, "hear:" + session) or {}).get("heard", []) if session else []
