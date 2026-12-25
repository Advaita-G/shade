"""Record compact, local observations. Silence is never an approval."""

import re
from datetime import datetime, timezone
from pathlib import Path

from shade import db, packages, patterns, preferences
from shade.records import SENSITIVE_PATH, instant

AUTOMATED = 2


def session(agent, event):
    sid = event.get("session_id")
    return preferences.digest(agent + "\0" + sid) if isinstance(sid, str) and sid else ""


def attempt(agent, event):
    identity = event.get("turn_id" if agent == "codex" else "prompt_id")
    return preferences.digest(identity) if isinstance(identity, str) and identity else ""


def old_value(text, request, old):
    if text.strip().strip("` .") == old:
        return True
    if len(text) > 512:
        return False
    # A single literal, with its destination explicitly named by the user.
    match = re.fullmatch(
        r"""\s*(?:([a-zA-Z_]\w*)\s*=\s*(["'])([\w-]+)\2|\{\s*"([\w-]+)"\s*:\s*"([\w-]+)"\s*\})\s*""",
        text,
    )
    if not match or (match[3] or match[5]) != old:
        return False
    kind = r"(?:Python )?assignment (?:to|for)" if match[1] else r"(?:key|field)"
    return bool(
        re.search(
            r"\b" + kind + r"\s+[\x60'\"]?(?-i:" + re.escape(match[1] or match[4]) + r")(?![\w.-]\w|\w)",
            request,
            re.I,
        )
    )


def violation(row, text, request=""):
    if not row or not text.strip():
        return ""
    pair = preferences.VALUE_PAIR.fullmatch(row["quote"])
    if (
        pair
        and row["topic"] == packages.TOPIC
        and re.search(r"\bcommand\b", request, re.I)
        and packages.installer(text) == pair[2]
    ):
        return f"Your suggested command uses the old installer. The confirmed project default is {pair[1]}. Revise the suggestion only. Do not run it."
    if pair and old_value(text, request, pair[2]):
        return f'This answer is the old value. The confirmed project default is "{pair[1]}". Check the request before revising.'
    rule = preferences.portable(row["quote"])
    if (
        rule == "access"
        and preferences.REQUEST_LINK.search(request)
        and re.search(
            r"\b(?:here(?:'s|’s| is) (?:the |your |a )?(?:preview )?(?:link|url)|(?:link|url) (?:is )?(?:below|attached))[:.!\s]*$",
            text,
            re.I,
        )
        and not preferences.LOCATION.search(text)
        and not re.search(r"[/\\]|\b[\w-]+\.[a-z]{2,}\b", text, re.I)
    ):
        return "You promised a requested link but the answer has no visible destination. Supply an existing verified link if allowed, or correct the claim. Never publish or invent a URL."
    if rule not in preferences.PUNCTUATION:
        return ""
    from shade import evidence

    prose = evidence.prose(text)
    if preferences.PUNCTUATION[rule] in prose and re.search(r"[a-zA-Z]{2,}", prose):
        return f"Your draft contains a {rule}. Remove it from original prose only. Preserve literal quotations and code."
    return ""


def reaction(row, prompt):
    if not prompt or not prompt.strip():
        return "unknown"
    if preferences.APPROVAL.fullmatch(prompt.strip()):
        return "praise"
    if row:
        if row["quote"] in patterns.CHECKS:
            return (
                "repeat"
                if any(
                    check == row["quote"]
                    and (
                        set(row["topic"].split()) <= patterns.words(clause)
                        or patterns.BACKREF.match(clause)
                    )
                    for check, clause in patterns.complaints(prompt)
                )
                else "other"
            )
        rule = preferences.portable(row["quote"])
        if rule == "access" and preferences.ASK_LOCATION.search(prompt):
            return "repeat"
        pair = preferences.VALUE_PAIR.fullmatch(row["quote"])
        if (
            (rule and rule == preferences.portable(prompt))
            or (
                pair
                and preferences.mentions(prompt, pair[1])
                and re.search(r"^(?:no\b|actually\b|wrong\b|i (?:already )?(?:said|told))", prompt, re.I)
                and not re.search(
                    r"\b(?:instead of|not|avoid)\s+" + re.escape(pair[1]) + r"\b", prompt, re.I
                )
            )
            or row["quote"].lower() == prompt.strip().lower()
        ):
            return "repeat"
    return "other"


def prompt(con, agent, event, repo, row):
    sid = session(agent, event)
    if not sid:
        return
    ask = event.get("prompt", "")
    key = "offer:" + sid
    prior = db.state_get(con, key)
    if prior and prior.get("completed") and prior["repo"] == repo:
        lesson = con.execute("select * from preferences where id=?", (prior["lesson"],)).fetchone()
        con.execute(
            "update outcomes set reaction=? where id=? and reaction='unknown'",
            (reaction(lesson, ask), prior["completed"]),
        )
    db.state_put(
        con,
        key,
        {
            "repo": repo,
            "ask": preferences.digest(ask.strip()),
            "lesson": row["id"] if row else "",
            "attempt": attempt(agent, event),
        },
    )


def record(con, agent, event, turn, repo, issue, active):
    sid = session(agent, event)
    if not sid:
        return
    key = "offer:" + sid
    offer = db.state_get(con, key, {})
    matched = offer.get("repo") == repo and offer.get("ask") == preferences.digest(turn.request.strip())
    token = preferences.digest("\0".join([sid, repo, turn.ts, turn.request]))
    before = con.execute("select * from outcomes where id=?", (token,)).fetchone()
    if before:
        if before["status"] != "clean" or issue:
            con.execute(
                "update outcomes set status=? where id=?",
                (
                    "retry" if before["status"] == "clean" else "still flagged" if issue else "cleared",
                    token,
                ),
            )
            con.commit()
        return
    lesson = (offer.get("lesson") if matched else "") or (active["id"] if active else "")
    if not lesson and not issue:
        return
    con.execute(
        """insert into outcomes(id,session,repo,agent,lesson,ts,guided,status,hint_hash)
                   values(?,?,?,?,?,?,?,?,?)""",
        (
            token,
            sid,
            repo,
            agent,
            lesson,
            datetime.now(timezone.utc).isoformat(),
            AUTOMATED if turn.automated else bool((matched and offer.get("lesson")) or issue),
            "retry" if issue else "clean",
            offer["ask"] if turn.human and matched and offer.get("lesson") else None,
        ),
    )
    if matched and turn.human:
        db.state_put(con, key, dict(offer, completed=token))
    con.commit()


def rate(con, repo, ident, rating):
    if not re.fullmatch(r"[a-f0-9]{12}", ident):
        raise ValueError("Use a 12-character ID from shade outcomes.")
    with con:
        rows = con.execute(
            """select o.id, o.lesson from outcomes o join preferences p on p.id=o.lesson
               where o.repo=? and o.id like ? and o.guided=1 and o.hint_hash is not null
               and p.approved<=o.ts""",
            (repo, ident + "%"),
        ).fetchall()
        if len(rows) != 1:
            raise ValueError("No unique, current recommendation in this project.")
        key = rows[0]["lesson"]
        con.execute("update outcomes set rating=? where id=?", (rating, rows[0]["id"]))
        if rating == "wrong":
            preferences.revoke(con, key, repo)
    return key


def historical(con, turns):
    """Read-only comparison on earlier eligible tasks, excluding each lesson's source."""
    observations = []
    profiles = list(
        con.execute(
            """select p.* from preferences p join preference_modes m using(id)
                where mode='personal' and approved is not null order by p.quote=?,approved desc""",
            (preferences.ACCESS,),
        )
    )
    for turn in turns:
        if not turn.human or not turn.final or not turn.cwd or preferences.overrides(turn.request):
            continue
        when = instant(turn.ts)
        if when is None:
            continue
        for row in profiles:
            if (
                not (instant(row["ts"]) < when < instant(row["approved"]))
                or preferences.digest(turn.session) == row["session"]
            ):
                continue
            if not preferences.personal_match(con, row, turn.request):
                continue
            if con.execute(
                """select 1 from preference_observations o join preferences p using(id)
                            where p.topic=? and p.quote=? and (o.session=? or o.ts>=?)""",
                (row["topic"], row["quote"], preferences.digest(turn.session), turn.ts),
            ).fetchone():
                continue
            if (
                db.excluded(con, turn.cwd)
                or SENSITIVE_PATH.search(turn.cwd)
                or any(
                    SENSITIVE_PATH.search(e.path) or db.excluded(con, Path(turn.cwd) / e.path)
                    for e in turn.edits
                )
            ):
                break
            seen = instant(turn.feedback_ts)
            result = (
                reaction(row, turn.next_user)
                if seen and when <= seen < instant(row["approved"])
                else "unknown"
            )
            observations.append(
                {
                    "lesson": row["id"],
                    "guided": False,
                    "reaction": result,
                    "status": "flagged" if violation(row, turn.final, turn.request) else "clean",
                }
            )
            break
    return observations


def report(rows):
    from collections import Counter

    for guided, name in [(0, "Without guidance"), (1, "With guidance")]:
        group = [r for r in rows if r["guided"] == guided]
        feedback = Counter(r["reaction"] for r in group)
        checked = Counter(r["status"] for r in group)
        observed = len(group) - feedback["unknown"]
        repeats = feedback["repeat"]
        rate = f" ({repeats / observed:.1%})" if observed else ""
        print(
            f"{name}: {len(group)} eligible, {observed} follow-ups, {repeats} repeat{'s' if repeats != 1 else ''}{rate}, "
            f"{feedback['praise']} explicit positive, {feedback['other']} other, {feedback['unknown']} unknown"
        )
        if guided:
            print(
                f"Retries: {checked['cleared']} cleared, {checked['still flagged']} still flagged, {checked['retry']} awaiting recheck."
            )
        elif group:
            print(f"Retrospective flags: {checked['flagged']}.")
