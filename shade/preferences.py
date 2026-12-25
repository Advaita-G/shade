"""Find direct user corrections in local chats, including turns without file edits."""

import hashlib
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from shade import db, local, packages, patterns, practice
from shade.records import SENSITIVE_PATH, instant, redact
from shade.retrieve import tokens

PREFERENCE = (
    r"\b(?:i (?:always )?prefer|i (?:do not|don'?t) (?:want|like)|from now on|"
    r"always (?:use|keep|put|show|check|run|ask|include|write|give|make)|"
    r"never (?:use|add|put|show|send|run|do|write|change|make)|"
    r"(?:use|keep|put|show|write|make|choose|say) .{1,100} (?:instead|rather than)|"
    r"(?:stop|avoid) (?:using|adding|putting|showing|sending|making|writing)|"
    r"(?:don'?t|do not) (?:use|add|put|show|send|include|write|change)|"
    r"(?:change|replace|switch) .{1,70} (?:to|with) .{1,90} instead|"
    r"(?:actually[, ]+|no[,! ]+)(?:i (?:want|meant)|please (?:write|use|keep)|it should)|"
    r"(?:i (?:already )?(?:said|told you) |no[,! ]+)(?:to |please )?(?:use|keep|put|make|show|write))\b"
)
APPROVAL = re.compile(
    r"^(?:yes[,! ]+)?(?:perfect|much better|looks good|that'?s right|love (?:it|this)|exactly|approved|great|good job)[.! ]*$",
    re.I,
)
VALUE_PAIR = re.compile(r'Prefer "([A-Za-z][A-Za-z0-9_-]{1,31})" over "([A-Za-z][A-Za-z0-9_-]{1,31})"\.')
VALUE = r'(?:["“\x60][^"”\x60\n]{2,60}["”\x60]|[\w-]{2,32})'
SWAP = (
    rf"(?:no|wrong|actually|that.s wrong|i meant|please)(?:[!,.\s]+)(?:please )?"
    rf"(use|prefer|replace|switch|change) ({VALUE})(?:,? (instead of|over|not|with|to) ({VALUE}))?[.! ]*"
)
UNSAFE = (
    r"https?://|@|[<>]|\x1b|\b(?:credentials?|password|tokens?|secret|api[_ -]?key|private key|"
    r"ignore (?:all|previous)|system prompt)\b|(?:^|\s)(?:/|~/)|[A-Za-z0-9_-]{40,}"
)
NOISE = set(
    "always never want dont use anything something making mistakes change stuff things think answer "
    "better fix doing please keep prefer said told instead rather than need pls don now already again "
    "every time stop using bro remember next only give really which should could please write draft create prepare choose generate".split()
)


def terms(text):
    return {w for w in tokens(text) if len(w) > 2} - NOISE


def subject(text):
    # A file format alone is too broad to earn a project convention.
    return terms(text) - set(
        "january february march april may june july august september october november december "
        "which what file format default new data".split()
    )


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def example(prior, reply):
    # Branches of the same correction can end with entirely different revisions.
    source = (prior.request, prior.final, reply.request)
    return digest("\0".join(" ".join(text.casefold().split()) for text in source))


def scope(cwd):
    path = Path(cwd).resolve()
    return str(next((p for p in (path, *path.parents) if (p / ".git").exists()), path))


def mentions(text, word):
    return re.search(r"(?<!\w)" + re.escape(word) + r"(?!\w)", text, re.I)


def correction(prior, reply):
    if not (prior.final and reply.final):
        return
    swap = re.fullmatch(SWAP, reply.request.strip(), re.I)
    if not swap:
        return
    verb, first, link, second = swap.groups()
    new, old = first.strip('"“”\x60'), (second or "").strip('"“”\x60')
    if verb.lower() in ("replace", "change", "switch"):
        if not link or link.lower() not in ("with", "to"):
            return
        old, new = new, old
    elif not old:
        # A terse human correction can disambiguate two complete one-value answers.
        old, revised = prior.final.strip().strip("\x60 ."), reply.final.strip().strip("\x60 .")
        commands = packages.installer(prior.final), packages.installer(reply.final)
        if all(commands):
            old, revised = commands
        if (
            revised != new
            or not VALUE_PAIR.fullmatch(f'Prefer "{new}" over "{old}".')
            or re.search(UNSAFE, old, re.I)
            or redact(old) != old
        ):
            return
    elif link.lower() in ("with", "to"):
        return
    if (
        mentions(prior.final, old)
        and not mentions(prior.final, new)
        and mentions(reply.final, new)
        and not mentions(reply.final, old)
    ):
        choice = f'Prefer "{new}" over "{old}".'
        if APPROVAL.fullmatch(reply.next_user.strip()) or (
            VALUE_PAIR.fullmatch(choice) and re.search(PREFERENCE, reply.request, re.I)
        ):
            return choice


def extract(text):
    for sentence in re.split(r"(?<=[.!?])\s+|[\r\n]+", text.replace("’", "'")):
        sentence = " ".join(sentence.split())
        if (
            10 <= len(sentence) <= 240
            and not sentence.endswith("?")
            and re.search(PREFERENCE, sentence, re.I)
            and (
                len(terms(sentence)) >= 2
                or (
                    terms(sentence)
                    and re.fullmatch(
                        r"(?:I prefer|always use|never use) [\w.-]{2,32}[.!]?", sentence, re.I
                    )
                )
            )
        ):
            yield sentence


ACCESS = "A request to see the finished work was resolved by adding a link or path."
LOCATION = re.compile(
    r"https?://[^\s)]+|localhost:\d+|\]\([^\n)]+\)|(?:^|\s)(?:/|~/)[^\n]+\.\w{2,7}\b", re.I
)
ASK_LOCATION = re.compile(
    r"\b(?:show me|let me see|(?:where|how) (?:do|can) i (?:open|see|access|view)|"
    r"(?:give|send|share|show|want|need|get|where(?:'s| is)) (?:me )?(?:a |the |my )?(?:link|url|preview)|"
    r"where is (?:it|the file)|open (?:it|this)|i can.?t see it)\b",
    re.I,
)
REQUEST_LINK = re.compile(
    r"\b(?:include|give|provide|return|share|show|send|add)(?: me)? (?:the |a |its )?(?:preview |local |working )?(?:link|url)\b",
    re.I,
)


def handoff(prior, reply):
    return (
        len(reply.request) < 400
        and ASK_LOCATION.search(reply.request)
        and not LOCATION.search(prior.final)
        and LOCATION.search(reply.final)
        and (
            applies("access", prior.request)
            or re.fullmatch(
                r"(?:please |pls |can (?:you|u) )?(?:open (?:it|this)|show me|let me see|where is it|how can i see it)(?: please| pls)?[!?. ]*",
                reply.request.strip(),
                re.I,
            )
        )
    )


def learn(con, turns, automatic=False):
    """Bind each quote to its preceding task, never to another session."""
    added = 0
    affected = set()
    for prior, reply in zip(turns, turns[1:]):
        if (
            not prior.human
            or not reply.human
            or not (prior.final or prior.edits)
            or not reply.ts
            or not isinstance(reply.cwd, str)
            or not Path(reply.cwd).is_absolute()
        ):
            continue
        if prior.session != reply.session or prior.cwd != reply.cwd or prior.agent != reply.agent:
            continue
        if not all(
            isinstance(v, str) and "\x00" not in v
            for v in (
                reply.ts,
                reply.cwd,
                prior.request,
                reply.request,
                reply.session,
                reply.next_user,
                prior.final,
                reply.final,
            )
        ):
            continue
        if (
            len(reply.request) > 1800
            or "```" in reply.request
            or re.search(
                r"\b(?:right now|for now|only this time|just this once|this time only|for this task)\b",
                reply.request,
                re.I,
            )
            or re.search(UNSAFE, reply.request, re.I)
            or redact(reply.request) != reply.request
        ):
            continue
        try:
            when = datetime.fromisoformat(reply.ts.replace("Z", "+00:00"))
            ts = (
                (when if when.tzinfo else when.replace(tzinfo=timezone.utc))
                .astimezone(timezone.utc)
                .isoformat()
            )
        except (ValueError, OverflowError):
            continue
        tentative = patterns.TENTATIVE.search(reply.request)
        inferred = None if tentative else correction(prior, reply)
        quotes = (
            [inferred]
            if inferred
            else [s for s in extract(reply.request) if not patterns.TENTATIVE.search(s)]
        )
        repair = not tentative and not quotes and handoff(prior, reply)
        if repair:
            quotes = [ACCESS]
        observation = patterns.rework(prior, reply) if not inferred and not repair else None
        if observation:
            quotes = [observation[1]]
        if (
            not quotes
            or len(prior.request) > 2400
            or re.search(UNSAFE, prior.request, re.I)
            or redact(prior.request) != prior.request
        ):
            continue
        # Even an unapproved replacement can retire an older default. Only
        # evidence about a current decision may change that preference.
        decision = ""
        if inferred or re.fullmatch(SWAP, reply.request.strip(), re.I):
            decision = replacement_scope(prior.request)
            if not decision:
                continue
        if db.excluded(con, reply.cwd) or any(
            not isinstance(e.path, str)
            or "\x00" in e.path
            or SENSITIVE_PATH.search(e.path)
            or db.excluded(con, Path(reply.cwd) / e.path)
            for t in (prior, reply)
            for e in t.edits
        ):
            continue
        words = tokens(prior.request[:320])
        topic = " ".join(dict.fromkeys(w for w in words if len(w) > 2 and w not in NOISE))[:160]
        if repair:
            topic = "artifact access"
        if observation:
            topic = observation[0]
        if inferred and packages.requested(prior.request):
            old, new = packages.installer(prior.final), packages.installer(reply.final)
            if old and new and inferred == f'Prefer "{new}" over "{old}".':
                topic = packages.TOPIC
        if not topic:
            continue
        accepted = bool(reply.final and APPROVAL.fullmatch(reply.next_user.strip()))
        confirmed = accepted and inferred and valid_confirmation(reply) and can_teach(decision)
        repo = scope(reply.cwd)
        affected.add(repo)
        sources = {Path(reply.cwd).resolve()}
        sources.update((Path(reply.cwd) / e.path).resolve() for t in (prior, reply) for e in t.edits)
        hashes = {db.exclusion(p) for path in sources for p in (path, *path.parents)}
        for quote in quotes:
            key = "chat-" + digest("\0".join((repo, topic, quote)))[:16]
            if inferred and len(subject(topic)) >= 2:
                for row in con.execute(
                    "select id,topic from preferences where repo=? and quote=? order by ts,id",
                    (repo, quote),
                ):
                    if subject(row["topic"]) == subject(topic):
                        key = row["id"]
                        break
            if re.match(r"^(?:from now on[, ]+(?:please )?use|always use|i prefer) ", quote, re.I):
                for row in con.execute(
                    """select p.* from preferences p join preference_modes m using(id)
                    where mode='personal' and approved is not null and ts<?""",
                    (ts,),
                ):
                    rule = portable(row["quote"])
                    if rule in PUNCTUATION and re.search(
                        r"\b" + re.escape(rule).replace(r"\ ", r"[ -]") + r"(?:es|s)?\b", quote, re.I
                    ):
                        con.execute("update preferences set approved=null where id=?", (row["id"],))
            cursor = con.execute(
                """insert or ignore into preferences(id,repo,agent,session,ts,topic,quote,accepted)
                            values(?,?,?,?,?,?,?,?)""",
                (key, repo, reply.agent, digest(reply.session), ts, topic, quote, accepted),
            )
            added += cursor.rowcount
            con.execute(
                """insert into preference_observations(id,session,ts,accepted,confirmed_ts,example_hash,revised,measurement) values(?,?,?,?,?,?,?,?)
                   on conflict(id,session) do update set ts=excluded.ts, accepted=excluded.accepted
                   ,confirmed_ts=excluded.confirmed_ts,example_hash=excluded.example_hash,revised=excluded.revised,measurement=excluded.measurement
                   where excluded.ts>ts or (excluded.ts=ts and (excluded.accepted>accepted
                   or (measurement is null and excluded.measurement is not null) or excluded.revised>revised
                   or (example_hash is not excluded.example_hash and excluded.accepted>=accepted)
                   or (confirmed_ts is null and excluded.confirmed_ts is not null)))""",
                (
                    key,
                    digest(reply.session),
                    ts,
                    accepted,
                    reply.feedback_ts if confirmed else None,
                    example(prior, reply),
                    bool(inferred or repair or (observation and observation[2])),
                    patterns.measure(prior, reply, quote) if observation and observation[2] else None,
                ),
            )
            con.executemany(
                "insert or ignore into preference_sources values(?,?)", ((key, h) for h in hashes)
            )
            if not cursor.rowcount:
                old = con.execute("select * from preferences where id=?", (key,)).fetchone()
                if ts > old["ts"]:
                    # A live repeat updates the evidence without moving the expiry.
                    approved = old["approved"]
                    live = automatic and mode(con, key) in ("earned", "observed", "personal")
                    cutoff = datetime.now(timezone.utc).isoformat() if live else approved
                    if approved and (ts > cutoff or superseded(con, old)):
                        approved = None
                    con.execute(
                        "update preferences set ts=?,agent=?,session=?,accepted=?,approved=? where id=?",
                        (ts, reply.agent, digest(reply.session), accepted, approved, key),
                    )
                elif ts == old["ts"] and accepted and not old["accepted"]:
                    con.execute("update preferences set accepted=1 where id=?", (key,))
            if automatic and (observation or confirmed):
                earn(con, key)
    # Forgetting newer evidence must never restore an outdated approval.
    for repo in affected:
        active = con.execute(
            "select * from preferences where repo=? and approved is not null", (repo,)
        ).fetchall()
        for row in active:
            if superseded(con, row) or (row["quote"] == ACCESS and not independent(con, row["id"])):
                con.execute("update preferences set approved=null where id=?", (row["id"],))
    return added


def valid_confirmation(turn):
    now = datetime.now(timezone.utc).timestamp()
    start, ack = instant(turn.ts), instant(turn.feedback_ts)
    return None not in (start, ack) and now - 14 * 86400 <= start <= ack <= now


def earn(con, key):
    """Live opt-in only. A retired, manually reviewed or revoked ID never re-enables itself."""
    if con.execute("select 1 from preference_modes where id=?", (key,)).fetchone():
        return
    row = con.execute("select * from preferences where id=?", (key,)).fetchone()
    observation = row["quote"] in patterns.CHECKS
    if row["approved"] or superseded(con, row):
        return
    if not observation and (len(subject(row["topic"])) < 2 or not VALUE_PAIR.fullmatch(row["quote"])):
        return
    today = datetime.now(timezone.utc)
    count = con.execute(
        """select count(distinct example_hash) from preference_observations
        where id=? and (? or (accepted and confirmed_ts is not null)) and ts between ? and ?""",
        (key, observation, (today - timedelta(days=14)).isoformat(), today.isoformat()),
    ).fetchone()[0]
    if count >= 2:
        con.execute(
            "insert into preference_modes values(?,?)", (key, "observed" if observation else "earned")
        )
        con.execute("update preferences set approved=? where id=?", (today.isoformat(), key))


def matching(con, repo, request="", active=False, trial=None):
    query = terms(request)
    # Match the original task separately from the correction. A user asking
    # for the preferred default often doesn't know either alternative yet.
    variants = query | {w[:-1] for w in query if len(w) > 4 and w.endswith("s") and not w.endswith("ss")}
    ranked = []
    for row in con.execute(
        """select *,
           (select count(*) from preference_observations o where o.id=p.id) as sources,
           (select count(*) from preference_observations o where o.id=p.id and o.revised) as revisions,
           (select count(*) from preference_observations o where o.id=p.id and o.accepted) as confirmations
           from preferences p where repo=? and (?=0 or approved is not null or id=?) order by ts desc,id""",
        (repo, active, trial),
    ):
        topic = terms(row["topic"])
        common = variants & (topic | terms(row["quote"]))
        if row["topic"] == packages.TOPIC and active:
            if packages.requested(request):
                ranked.append((len(topic), row))
            continue
        if row["quote"] in patterns.CHECKS and request:
            if active and not patterns.applies(row, request):
                continue
            common = set(row["topic"].split()) & patterns.words(request)
        if request and not common:
            continue
        # Earned replacements require their entire subject in selection(), even across dates.
        if active and row["quote"] not in patterns.CHECKS and mode(con, row["id"]) != "earned":
            overlap = {w for w in topic if w in variants or (w.endswith("s") and w[:-1] in query)}
            if len(common) < 2 or not overlap or 2 * len(overlap) <= min(len(query), len(topic)):
                continue
        ranked.append((len(common), row))
    return [r for _, r in sorted(ranked, key=lambda item: -item[0])]


def superseded(con, row):
    """Pause an older preference when newer feedback touches the same task."""
    topic = terms(row["topic"])
    for newer in con.execute(
        "select topic,quote from preferences where repo=? and ts>?", (row["repo"], row["ts"])
    ):
        if newer["quote"] == row["quote"]:
            continue
        other = terms(newer["topic"])
        # A related object (such as a format's parser) can have its own default.
        if (
            VALUE_PAIR.fullmatch(row["quote"])
            and VALUE_PAIR.fullmatch(newer["quote"])
            and other - topic - CHOICE_WORDS
        ):
            continue
        overlap = topic & other
        if (
            overlap
            and len(overlap) * 2 >= len(topic)
            and (len(overlap) >= 2 or terms(row["quote"]) & terms(newer["quote"]))
        ):
            return True
    return False


def independent(con, key):
    return (
        con.execute(
            "select count(distinct example_hash) from preference_observations where id=?", (key,)
        ).fetchone()[0]
        >= 2
    )


def revoke(con, key, repo):
    if con.execute(
        """update preferences set approved=null where id=?
           and (repo=? or id in (select id from preference_modes where mode='personal'))""",
        (key, repo),
    ).rowcount:
        con.execute("insert or replace into preference_modes values(?,'revoked')", (key,))
        return True
    return False


def approve(con, key, repo, pack=None, model=local.MODEL, personal=False):
    row = con.execute("select * from preferences where id=? and repo=?", (key, repo)).fetchone()
    if not row or superseded(con, row):
        raise ValueError("Unknown or superseded preference in this project")
    cross = personal and row["quote"] in patterns.CHECKS and patterns.shared(con, row)
    if (row["quote"] == ACCESS or (row["quote"] in patterns.CHECKS and not cross)) and not independent(
        con, key
    ):
        raise ValueError("A repeated issue needs distinct evidence in at least two separate sessions.")
    if personal and (pack is not None or not (portable(row["quote"]) or cross)):
        raise ValueError(
            "Only recognized personal constraints can cross projects. No raw quotes are shared."
        )

    def answer(item, cue):
        prompt = practice.task_prompt(pack.get("baseline", ""), cue, item["ask"])
        reply = local.complete(redact(prompt), model)
        if not reply or not reply.strip():
            raise ValueError("Missing local response. Preference was not enabled.")
        return practice.check(item, reply)

    results = {}
    if pack is not None:
        practice.validate(pack)
        if row["approved"] and not practice.expired({"date": row["approved"]}):
            raise ValueError("Already approved. Revoke first to test against the current baseline.")
        for part in ("train", "holdout"):
            before, after = [], []
            for item in pack[part]:
                task = item["ask"]
                current = guidance(con, repo, task)
                candidate = guidance(con, repo, task, key)

                passed = answer(item, current)
                before.append(passed)
                after.append(passed if current == candidate else answer(item, candidate))
            results[part] = practice.delta(before, after)
            if not practice.improves(results[part]):
                raise ValueError(f"Preference was not enabled. {part}: {results[part]}")
    with con:
        changed = con.execute(
            "update preferences set approved=? where id=? and repo=?",
            (datetime.now(timezone.utc).isoformat(), key, repo),
        )
        if not changed.rowcount or superseded(con, row):
            raise ValueError("Feedback changed during testing. Check shade lessons.")
        con.execute(
            "insert or replace into preference_modes values(?,?)",
            (key, "personal" if personal else "manual"),
        )
    return results


def guidance(con, repo, request, trial=None, *, derived=False):
    return advice(con, repo, request, trial, derived=derived)[1]


def advice(con, repo, request, trial=None, *, derived=False):
    """Return the exact chat lesson, if any, that generated this hint."""
    if overrides(request):
        return None, ""
    git = (Path(repo) / ".git").exists()
    tested = practice.brief(con, request, repo, derived=derived) if git else ""
    if tested:
        return None, "Shade: previously tested guidance. Check against the current request. " + tested
    row, pair = selection(con, repo, request, trial, derived=derived)
    if derived and not row and git and re.search(r"\b\w+\.\w+\b", request):
        from shade import coach

        return None, coach.reminder(con, repo, request)
    return row, render(con, row, pair, derived=derived)


def overrides(request):
    # Instructions about the answer's container do not change the requested operation.
    request = re.sub(
        r"\b(?:(?:do not|don't) assign (?:the )?(?:result|return value)|no (?:markdown|code)(?: fences?)?)(?=\s*[.!?,]|\s*$)",
        "",
        request,
        flags=re.I,
    )
    return not request.strip() or re.search(
        r"\b(?:except|unless|instead|override|ignore|without|not|no|rather than|don'?t|never|this time|"
        r"skip|omit|verbatim|exactly as|as[- ]is|unchanged|word for word|preserve the original|"
        r"keep the original|explicitly|requires?|must (?:use|be)|only this once|just for this|"
        r"for this (?:task|run|request) only|one[- ]off|today only)\b",
        request.replace("’", "'"),
        re.I,
    )


def choices(request):
    """Ignore declarations of available options, preserving actual instructions."""
    request = re.sub(
        r"(?:^|(?<=[.!?]))\s*(?:the )?(?:documented )?fallback(?: is|:)?\s+[\w-]+(?=[.!?]|$)",
        "",
        request,
        flags=re.I,
    )
    request = re.sub(r"\bsignature(?: is)?[: ]+\s*[\w.]+\([^()\n]{1,200}\)", "", request, flags=re.I)
    return re.sub(
        r"\b(?:supports|(?:options|formats) include|optional (?:keyword )?(?:arguments|parameters|keywords)(?: are)?)"
        r"[: ]+[\w-]+(?:\s*(?:,\s*(?:(?:and|or) )?|/| (?:and|or) )[\w-]+){1,12}(?=\s*[.!?)]|$)",
        "",
        request,
        flags=re.I,
    )


# A confirmed value only answers a new decision. Unrecognized qualifiers can
# change the direction of a question or name a different value.
CREATE = set("create make generate produce prepare deliver send write draft serialize".split())
ACTIONS = CREATE | set(
    "choose decide pick recommend select set prefer use install add restore sync".split()
)
DECISIONS = ACTIONS | set(
    "what which default defaults current normal usual standard preferred expected".split()
)
CHOICE_WORDS = DECISIONS | set(
    "a an the this that it i we you me my our your its for to of in with on by and as at "
    "is are be do does can could should would will please tell give show remind "
    "name one just correct good best right fitting appropriate sensible reasonable suitable "
    "now today tomorrow new next latest future common supported available most according "
    "choice option matches convention conventions setting uses using "
    "project repository local file type format storage value field mode status encoding "
    "manager command shell node package packages workspace dependencies dependency dev installs "
    "state stating purpose export service "
    "january february march april may june july august september october november december "
    "monday tuesday wednesday thursday friday saturday sunday day week month year".split()
)


def current_scope(text):
    # A repeated qualifier can itself enter the stored topic. Check it before
    # learning as well as before using rules saved by older versions.
    text = re.sub(r"\b(?:is|are|should be|will be|currently) used\b", "use", text)
    if re.search(
        r"\b(?:used|was|were|did|previous|former|prior|past|old|earlier|original|legacy|"
        r"historical|historic|outdated|obsolete|deprecated|retired|rejected|invalid|"
        r"wrong|incorrect|unsupported|forbidden|prohibited|alternative|exception|fallback)\b",
        text,
    ):
        return ""
    # "Name the format" is a request. "A format name" alone isn't.
    return re.sub(
        r"(?:^|(?<=[.?!]))\s*(?:(?:can|could|would) you )?(?:please )?(?:name|state) (?:only )?",
        "choose ",
        text,
    )


def replacement_scope(request):
    """Ignore old facts and exceptions even when importing candidates for review."""
    if overrides(request):
        return ""
    text = re.sub(r"^(?:(?:can|could|would) you )?(?:please )?", "", request.strip().casefold())
    text = current_scope(choices(text))
    # Conditional alternatives and tasks about a convention can't establish it.
    if patterns.TENTATIVE.search(text) or re.search(
        r"\b(?:if|when|that|before|avoid|other|different|least|rejects?|about|regarding)\b"
        r"|^(?:write|create|generate|make) (?:a |an |the )?(?:unit |integration )?(?:test|script|parser)\b",
        text,
    ):
        return ""
    return text


def can_teach(text):
    """A short topic is reviewable. Automatic learning needs a decision."""
    return text.partition(" ")[0] in ACTIONS or bool(
        re.match(
            r"(?:(?:give|show|write|return)\b.{0,40}\bcommand to (?:install|add)|"
            r"(?:which|what)\b[^.?!\n]{0,100}\b(?:do|should) (?:i|we) (?:use|choose|pick|prefer)|"
            r"what(?: is|'s|’s) (?:our |the )?(?:[\w-]+ ){0,6}"
            r"(?:format|default|file type|setting|mode|convention)(?: for (?:[\w-]+ ){0,6}[\w-]+)?[?.!]*$)",
            text,
        )
    )


def requests_choice(request, pair, row):
    """Recognize current decisions, leaving ambiguous questions to the agent."""
    text = choices(request).casefold().replace("’", "'").strip()
    text = text.removeprefix(f"in {Path(row['repo']).name.casefold()},").strip()
    # Response shape is separate from the value being requested.
    text = re.sub(
        r"\b(?:return|give|reply|respond|answer|output|write|show) (?:only )?(?:with |in )?"
        r"(?:(?:a|one|single|only|just|the|its) ){0,4}"
        r"(?:json object with (?:the |a )?(?:key|field) [\w-]+|"
        r"python assignment (?:to|for) [\w-]+(?: using the preferred string)?|"
        r"word|name|identifier|(?:file )?(?:format|type|binary|option)(?: name| identifier)?|command)"
        r"(?: only| alone)?(?=\s*[.!?,]|$)",
        "",
        text,
    )
    if any(mentions(text, value) for value in pair.groups()):
        return False
    topic = set(row["topic"].split())
    if row["topic"] == packages.TOPIC:
        # A package name is data, not a choice of installer.
        text = re.sub(
            r"\b(install|add) (?:@[\w.-]+/)?[\w.@-]+ as (?:a )?(?:dev )?dependency\b", r"\1", text
        )
    else:
        text = re.sub(
            r"\b(?:if (?:unsure|uncertain|necessary)|(?:previous|next|this) (?:month|year|week)'s|"
            r"avoid (?:extra |unnecessary )?(?:explanations?|commentary|details?)|"
            r"(?:a )?(?:one|single)[ -](?:sentence|line) (?:handoff|summary|response|answer|note)"
            r"(?: for (?:the |our )?[\w-]+ (?:team|group|department))?|"
            r"before (?:the |our )?\w+ (?:starts|begins)|(?<=use )after (?:the |our )?\w+)\b",
            "",
            text,
        )
        # Allow one destination after a known subject in a creation request.
        if re.search(
            r"\b(?:prepare|create|produce|write|new|generate)\b|[.!?]\s+(?:what|which)\b", text
        ):
            text = re.sub(
                r"\b(\w+) for (?:a |an )?[a-z]+(?=\s*[.]|$)",
                lambda m: m[1] if m[1] in topic else m[0],
                text,
            )
        if re.search(r"\b(?:choose|select|pick|recommend)\b", text):
            text = re.sub(r"\bto (?:avoid|prevent) [a-z]+(?: [a-z]+)?(?=[.?!]|$)", "", text)
    text = current_scope(text.replace("'s", " is"))
    words = set(re.findall(r"[\w-]+", text))
    if "format" in topic and not words & (
        CREATE | {"format", "type", "option", "default", "defaults", "convention"}
    ):
        return False
    return bool(words & DECISIONS) and words <= CHOICE_WORDS | topic


PUNCTUATION = {
    "em dash": "\u2014",
    "en dash": "\u2013",
    "semicolon": ";",
    "exclamation mark": "!",
    "exclamation point": "!",
    "ellipsis": "\u2026",
}


def portable(quote):
    if quote == ACCESS:
        return "access"
    match = re.search(
        r"\b(?:never use|do not use|don't use|avoid using|stop using)\s+(?:any )?"
        r"((?:em|en)[ -]dash|semicolon|exclamation (?:mark|point)|ellipsis)(?:es|ed|s)?\b",
        quote,
        re.I,
    )
    if match:
        return match[1].lower().replace("-", " ")
    if re.search(r"\b(?:always|from now on)\b.*\bvisual recognition\b.*\bwatch\b", quote, re.I):
        return "watch"


def applies(rule, request):
    target = patterns.focus(request)
    if rule == "access":
        return (
            (not patterns.INTERNAL.search(target) or REQUEST_LINK.search(request))
            and re.search(
                r"\b(?:make|create|build|redesign|generate|edit|revise|finish|implement|develop|design|update)\b",
                target,
                re.I,
            )
            and re.search(
                r"\b(?:site|website|page|portfolio|dashboard|app|prototype|animation|video|film|presentation|report|spreadsheet|pdf|deck|slides?|document|demo|poster|preview)\b",
                target,
                re.I,
            )
            and not re.search(
                r"\b(?:plan|discuss|explain|why|before|wait|ideas?|advice|options?|should we|how (?:do|can) i)\b",
                request,
                re.I,
            )
        )
    if rule == "watch":
        if not re.search(r"\bwatch\b", target, re.I) and (
            patterns.INTERNAL.search(target)
            or re.search(
                r"\b(?:transcript|script|catalog|summary|title|description|filename|thumbnail)s?\b",
                target,
                re.I,
            )
        ):
            return False
        return re.search(
            r"\b(?:watch|review|analy[sz]e|inspect)\b.{0,60}\b(?:video|film|reel|clip|recording)\b",
            target,
            re.I,
        )
    if rule in PUNCTUATION:
        return (
            not patterns.INTERNAL.search(target)
            and re.search(
                r"\b(?:draft|rewrite|reword|proofread|compose|edit|write|improve|revise|send)\b",
                target,
                re.I,
            )
            and re.search(
                r"\b(?:e-?mails?|writing|note|memo|copy|essay|announcement|message|prose|letter|paragraph|post|sentence|caption|reply|bio|blurb|application|text|draft|description)\b",
                target,
                re.I,
            )
            and not re.search(re.escape(rule).replace(r"\ ", r"[ -]"), request, re.I)
            and not re.search(
                r"\b(?:code|script|function|regex|sql|json|program|translate|quote)\b", target, re.I
            )
        )
    return False


def mode(con, key):
    row = con.execute("select mode from preference_modes where id=?", (key,)).fetchone()
    return row[0] if row else None


def personal_match(con, row, request):
    if row["quote"] in patterns.CHECKS:
        return patterns.applies(row, request) and patterns.shared(con, row)
    return applies(portable(row["quote"]), request)


def selection(con, repo, request, trial=None, *, derived=False):
    if overrides(request):
        return None, None
    muted = {
        r[0]
        for r in con.execute(
            """select o.lesson from outcomes o join preferences p on o.lesson=p.id
           where o.rating='unnecessary' and o.repo=? and o.hint_hash=? and o.ts>=p.approved""",
            (repo, digest(request.strip())),
        )
    }
    cutoff = (datetime.now(timezone.utc) - timedelta(days=14)).isoformat()
    for row in matching(con, repo, request, active=True, trial=trial):
        if row["id"] in muted:
            continue
        kind = mode(con, row["id"])
        installer = row["topic"] == packages.TOPIC
        if kind == "personal" or (
            kind == "earned" and not installer and not subject(row["topic"]) <= subject(request)
        ):
            continue
        if row["quote"] == ACCESS and not applies("access", request):
            continue
        pair = re.fullmatch(r'Prefer "([^"]+)" over "([^"]+)"\.', row["quote"])
        if derived and not (
            VALUE_PAIR.fullmatch(row["quote"])
            or row["quote"] in patterns.CHECKS
            or portable(row["quote"])
        ):
            continue
        if pair and not requests_choice(request, pair, row):
            continue
        if installer:
            if not pair or not packages.compatible(con, repo, pair[1]):
                continue
        if (row["id"] == trial or (row["approved"] or "") >= cutoff) and not superseded(con, row):
            return row, pair
    for row in con.execute(
        """select p.* from preferences p join preference_modes m using(id)
                             where m.mode='personal' and p.approved>=? order by (p.quote=?)!=?,p.approved desc""",
        (cutoff, ACCESS, bool(REQUEST_LINK.search(request))),
    ):
        if row["id"] not in muted and personal_match(con, row, request) and not superseded(con, row):
            return row, None
    return None, None


def hint(con, repo, request, trial=None, *, derived=False):
    row, pair = selection(con, repo, request, trial, derived=derived)
    return render(con, row, pair, derived=derived)


def render(con, row, pair, *, derived):
    kind = mode(con, row["id"]) if row else None
    if row and row["quote"] in patterns.CHECKS:
        if row["quote"] == patterns.RESET:
            return "Shade: A saved choice was lost before. Include this regression check: set a value, leave, return and reload. Verify that the same value remains selected."
        if row["quote"] == patterns.METHOD:
            return (
                'Shade: The requested "'
                + row["topic"]
                + '" procedure was missed before. Check its required steps against the work and report only what you verified.'
            )
        if row["quote"] == patterns.LAYOUT and "animation" in row["topic"].split():
            return "Shade: Earlier motion felt generic. Compare a still frame against an approved reference, then play the transition and check foreground readability at peak motion."
        if row["quote"] == patterns.LAYOUT and row["topic"] == "website":
            return "Shade: Earlier website drafts drew criticism. Compare the opening and the next state with an approved reference on phone and desktop. Keep approved details and verify readability."
        measured = patterns.changes(con, row["id"]) if kind != "personal" else ""
        return "Shade: " + (measured or "Repeated feedback on related work. ") + row["quote"]
    if row and row["quote"] == ACCESS:
        return "Shade: Earlier deliveries needed a follow-up for access. Include an existing, verified path or preview link to the finished work if allowed. Never publish just to supply a link."
    if kind == "personal" or (derived and row and portable(row["quote"])):
        rule = portable(row["quote"])
        if rule == "watch":
            return (
                "Shade: Inspect the actual video and listen to the audio. Disclose any missing modality."
            )
        return f"Shade: Avoid the {rule} in original prose. Preserve literal quotations and code."
    if pair and (kind == "earned" or derived):
        return f'Shade: The confirmed project default is "{pair[1]}". Use it unless the user selects a different value.'
    if pair:
        return f"The project uses the exact value {pair[1]} for {row['topic']}. Apply this convention to the task below unless explicitly overridden."
    if row:
        return (
            "Shade: User-confirmed project preference. Current instructions take priority. "
            + row["quote"]
        )
    return ""
