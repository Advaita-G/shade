"""Keep a correction in the person's own words, after they say yes. Local text rules, no model."""

import json
import re
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from pathlib import Path
from types import SimpleNamespace

from shade import checks, db, report
from shade.patterns import TENTATIVE
from shade.preferences import UNSAFE, correction, digest, scope
from shade.records import SENSITIVE_PATH, redact
from shade.retrieve import tokens

ONCE = re.compile(
    r"\b(?:for now|right now|this time|just (?:this )?once|for this (?:one|task|page|time)|temporar\w+|yet|today|until)\b",
    re.I,
)
CHAT = re.compile(
    r"\bnever ?mind\b|\bdon'?t (?:worry|bother|know|think|understand|care|get|see)\b"
    r"|\bi (?:don'?t|do not|never|always|can'?t)\b"
    r"|\b(?:don'?t|do not|stop|never|always|avoid)\s+\w+\s+(?:this|that|it|these|those|them)\b",
    re.I,
)
VERB = r"(?:use|keep|put|store|write|return|name|call|make|run|add|send|wrap|log|format|prefer|ship|give|say)"
DO = r"(?:use|using|add|adding|put|putting|commit|push|pushing|mock|skip|skipping|refactor\w*|rewrit\w*|apologi\w*|say|saying|write|writing|include|including|send|sending|show|showing|creat\w*|import\w*|hardcod\w*|log|logging|edit|editing|touch|chang\w*|delet\w*|remov\w*|format\w*|nam\w*|return\w*|type|typing|run|running|ask|asking|ship|deploy\w*|make|making|store|storing)"
# Clear wording for a lasting rule. Shade may ask about these the first time.
STRONG = [
    re.compile(p, re.I)
    for p in (
        r"^(?:please )?(?:never|always)\s+" + DO + r"\b\s+\S+",
        r"[,;]\s*(?:never|always)\s+\w+(?:\s+\w+)?",
        r"^(?:please )?(?:don'?t|do not|stop|avoid)\s+" + DO + r"\b(?!\s+(?:the|any(?:thing)?|all|my|now)\b)\s+\w+",
        r"^(?:please )?(?:we |our \w+ )?" + VERB + r"s?\s+\S+(?: \S+){0,4}?,?\s+(?:not|instead of|rather than|over)\s+\S+(?:\s+\S+){0,3}$",
        r"^(?:we|this (?:repo|project|codebase))\s+(?:always|never|only|use|uses|name|store|deploy)\b",
        r"^we'?re on\s+\w+\s+[\d.]+",
        r"^\w+(?: \w+){0,3}\s+(?:is|are)\s+always\s+\w+",
        r"^no\s+\w+(?: \w+)?\s*,\s*(?:just )?" + VERB + r"\b",
        r"^(?:please )?(?:store|wrap|log|format|name|return|write|keep)\s+(?:all|every|each)\s+\w+",
        r"^keep\s+\w+(?: \w+)?\s+(?:under|below|short|lowercase|uppercase|sorted|small)\b",
        r"^only\s+(?:log|use|commit|return|store|expose|import|run|write)\b",
        r"^(?:every|each)\s+\w+\s+(?:needs?|must|should|gets?|has to)\b",
    )
]
# Could be a rule or a remark about this task. Wait until the person says it twice.
WEAK = [
    re.compile(p, re.I)
    for p in (
        r"^(?:way |still )?too \w+\s*[,;:]\s*" + VERB + r"\b",
        r"\b(?:you|u)\s+(?:didn'?t|did not|never|forgot to|skipped)\s+(?:even |actually )?(?:run|test|check|read|ask|verify|follow|update|use)\b",
        r"^(?:please )?(?:don'?t|do not|stop|avoid|never|always)\s+\w+,?\s+\S+",
        r"^no\s+\w+\s+(?:in|on)\s+\w+",
        r"^\w+s\s+(?:are|go|live|belong|should be|must be)\s+\w+.*[,\s](?:not|never)\b",
        r"^all\s+(?!of\b|the\b)\w+\s+(?:go|must|should|need)\b",
        r"^(?:our|error|commit|test|api)\s+\w+(?: \w+)?\s+(?:should|must|are|go)\b",
        r"^\w+s\s+(?:should|must)\s+(?:be|use|say|have|live|return)\s+\w+",
        r"^make sure (?:every|each)\s+\w+",
    )
]
OPENING = re.compile(
    r"^(?:wait|why|what|how|who|when|where|which|if|it|it'?s|that|this|these|those|they|he|she|i|u|everything|nothing|all of|maybe|also|and also|then|so)\b(?! forgot| didn| never)",
    re.I,
)
CODE = r"[\w@./:+-]*[\w)]"
AVOID = re.compile(
    r"\b(?:not|instead of|rather than|over|(?:don'?t|do not|never|stop|avoid) (?:use|using)|avoid)\s+[`\"']?"
    r"(" + CODE + r")[`\"']?(?=\s*(?:$|[,.;!]|here\b|for\b|in\b|when\b))",
    re.I,
)
LIMIT = 500
COMMON = set(
    "only just wait it this that them these those here there more less much many again too very long short big small good bad "
    "ask guess stop start anything something everything everyone the an a my your our any all".split()
)
BUDGET = 700  # characters of rules sent with a later message
FIRST = 6000  # the first message of a chat carries more
GAP = 6  # messages before the same rule is sent again
AGAIN = 25  # messages before all rules are sent again
EVERYWHERE = "*"
KEEP_DAYS = 30  # a note that never comes back is forgotten
EXAMPLES = 5
UNSAFE_CODE = re.compile(
    r"https?://|ignore (?:all|previous)|system prompt|password|secret|token|api[_-]?key", re.I
)
ANSWER = re.compile(
    r"(?:(?:yes|yeah|yep|ya|ok|okay|sure|no|nah)[,.! ]+)?((?:keep|skip)(?= )|(?:save|drop)(?= (?:the |this |that |it as a )?rule)) (?:(?:the |this |that |it as a )?rule|it|this|that)( everywhere)?"
    r"(?:[ ,]+(?:bro|pls|please|thanks|thx|ty))*(?:[.! ]*|:\s*(.{3,160}))",
    re.I,
)
# A bare yes or no counts only right after Shade spoke, when the agent asked nothing.
BARE = re.compile(r"(?:(yes|yeah|yep|ya|y|sure|ok|okay)|(no|nah|nope|n))(?:[ ,]+(?:bro|pls|please|thanks))*[.! ]*", re.I)
# An answer and the next task in one message. Only the exact words count here.
FIRST_ANSWER = re.compile(r"\s*((?:keep|skip) rule(?: everywhere)?)\s*(?:[.,;!\n]+|\s(?=(?:and|then|now|also)\b))\s*(\S[\s\S]*)", re.I)


def find(message):
    """Return one lasting rule from a short human follow-up, or nothing."""
    text = " ".join((message or "").replace("’", "'").split())
    if not text or len(text) > 300 or "```" in message or text[0] in "</#{[" or "[Image" in text:
        return
    for part in re.split(r"(?<=[.!?])\s+", text):
        part = re.sub(r"^(?:(?:no+|bro|ok|okay|and|but|pls|please|again|i said)\b[,!. ]*)+(?=\w+ \w+ \w+)", _lead, part, flags=re.I)
        if (
            part.endswith("?")
            or not 3 <= len(part.split()) <= 30
            or len(part) > 160
            or TENTATIVE.search(part)
            or ONCE.search(part)
            or CHAT.search(part)
            or OPENING.match(part)
        ):
            continue
        if any(cue.search(part) for cue in STRONG + WEAK):
            if not safe(part):
                return
            return part.rstrip(" .!")


def safe(text):
    return not re.search(UNSAFE, text, re.I) and redact(text) == text


def clear(text):
    return any(cue.search(text) for cue in STRONG)


def _lead(match):
    # "no gradients" and "no emojis" lose their meaning without the first word.
    return "no " if re.search(r"\bno+\s*$", match[0], re.I) else ""


def place(repo):
    return EVERYWHERE if repo == EVERYWHERE else scope(repo)


def key(repo):
    return "rules:" + digest(repo)


def load(con, repo):
    return db.state_get(con, key(place(repo)), {}).get("rules", [])


def save(con, repo, rows):
    from shade import notes

    db.state_put(con, key(place(repo)), {"repo": place(repo), "rules": rows[-LIMIT:]})
    notes.push(con, place(repo))
    if repo == EVERYWHERE:
        from shade import others

        others.sync(con)


def active(con, repo):
    """Rules that are on here: this project first, then the ones for every project."""
    rows = [r for r in load(con, repo) if r["status"] == "on"]
    return rows + [
        r
        for r in load(con, EVERYWHERE)
        if r["status"] == "on" and not any(same(r["text"], mine["text"]) for mine in rows)
    ]


def notes_for(con, repo, session=""):
    """Corrections heard once, from every project, newest first. Notes from this chat are left out."""
    chat = digest(session)[:8] if session else None
    oldest = (datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)).isoformat()
    found = [
        r
        for where in homes(con, repo)
        if where == EVERYWHERE or not db.excluded(con, where)
        for r in load(con, where)
        if r["status"] == "new" and r["last"] >= oldest and chat not in r.get("chats", [])
    ]
    return sorted(found, key=lambda r: r["last"], reverse=True)


def grow(rule, session):
    """A note that comes back in another chat becomes a rule that only reminds. True when that happens now."""
    chat = digest(session)[:8]
    # Notes from before this version have no chat, but they always came from an earlier one.
    earlier = rule.get("chats") or (["before"] if rule["count"] > 1 else [])
    rule["chats"] = list(dict.fromkeys([*earlier, chat]))[-9:]
    if rule["status"] != "new" or len(rule["chats"]) < 2:
        return False
    rule.update(status="on", soft=True)
    return True


def join(con, repo, session, text, ids):
    """Make one general rule from notes about the same kind of mistake."""
    parts = {
        r["id"]: (where, r)
        for where in homes(con, repo)
        if where == EVERYWHERE or not db.excluded(con, where)
        for r in load(con, where)
        if r["id"] in ids and r["status"] == "new"
    }
    here = [r for w in (repo, EVERYWHERE) for r in load(con, w) if r["status"] in ("on", "off")]
    if not parts or any(same(r["text"], text) for r in here):
        return None
    old = [r for _, r in parts.values()]
    places = {where for where, _ in parts.values()} | {place(repo)}
    where = repo if len(places) == 1 else EVERYWHERE
    rule = make(where, text, _stamp(), "new", named(text))
    rule.update(
        count=sum(r["count"] for r in old) + 1,
        first=min(r["first"] for r in old),
        chats=list(dict.fromkeys(c for r in old for c in (r.get("chats") or ["before"])))[-8:],
        examples=list(dict.fromkeys(t for r in old for t in [*r.get("examples", []), r["text"]] if t != text))[-EXAMPLES:],
    )
    grow(rule, session)
    for home_ in {w for w, _ in parts.values()}:
        rows = load(con, home_)
        for r in rows:
            if r["id"] in parts and r["id"] != rule["id"]:
                r.update(status="merged", into=rule["id"])
        save(con, home_, rows)
    save(con, where, [r for r in load(con, where) if r["id"] != rule["id"]] + [rule])
    return rule


def tell(con, repo, session, rule, plain):
    """One line when a rule starts. It can only remind, so it needs no answer."""
    db.state_put(con, "rules-ask:" + session, {"repo": scope(repo), "id": rule["id"], "plain": plain})
    if rule["status"] != "on":
        return ""
    where = " for all your projects" if home(con, repo, rule["id"]) == EVERYWHERE else ""
    undo = "no" if plain else "skip rule"
    return f'Shade: you corrected this more than once, so it is now a reminder{where}: "{rule["text"]}". To undo, type "{undo}".'


def recall(con, repo, session, request):
    """Send a note only when it fits this message, and only in a later chat."""
    query = words(request)
    slot = "rules-noted:" + (session or "")
    sent = db.state_get(con, slot, {}).get("ids", []) if session else []
    here = {r["id"] for w in (repo, EVERYWHERE) for r in load(con, w)}
    fits = [
        (len(words(r["text"]) & query), r)
        for r in notes_for(con, repo, session)
        if r["id"] in here and r["id"] not in sent
    ]
    fits = sorted((f for f in fits if f[0] >= 2), key=lambda f: -f[0])[:3]
    if not fits:
        return ""
    if session:
        db.state_put(con, slot, {"repo": place(repo), "ids": (sent + [r["id"] for _, r in fits])[-200:]})
    return (
        "Shade: The user said these once, in earlier work. They did not confirm them. Use one only if it clearly fits:\n"
        + "\n".join("- " + r["text"] for _, r in fits)
    )


def homes(con, repo):
    """This project, the shared list, then every other project with rules."""
    here = [place(repo), EVERYWHERE]
    stored = [json.loads(row[0])["repo"] for row in con.execute("select value from state where key like 'rules:%'")]
    return here + [r for r in dict.fromkeys(stored) if r not in here]


def home(con, repo, rule_id):
    for where in homes(con, repo):
        if any(r["id"] == rule_id for r in load(con, where)):
            return where
    raise ValueError(f"No rule has the ID {rule_id}. Run shade rules to see the list.")


def change(con, repo, rule_id, **fields):
    for where in homes(con, repo):
        rows = load(con, where)
        for rule in rows:
            if rule["id"] == rule_id:
                rule.update(fields)
                save(con, where, rows)
                return rule
    raise ValueError(f"No rule has the ID {rule_id}. Run shade rules to see the list.")


def words(text):
    return set(tokens(text))


NEGATIVE = re.compile(r"\b(?:never|no|not|don'?t|do not|stop|avoid|without|instead of|rather than)\b", re.I)


def same(a, b):
    """The same rule in other words. "Use npm, not pnpm" and "Use pnpm, not npm" are opposites."""
    x, y = words(a), words(b)
    if not (x and y) or len(x & y) / len(x | y) < 0.6 or bool(NEGATIVE.search(a)) != bool(NEGATIVE.search(b)):
        return False
    bad_a, bad_b = ({w.lower() for w in AVOID.findall(t)} for t in (a, b))
    return not (bad_a and bad_b) or bool(bad_a & bad_b)


def tests(rule):
    return checks.build(rule["text"], tuple(rule["avoid"]))


def named(text):
    """The exact things a rule says to avoid, such as npm. Ordinary words such as "wait" do not count."""
    swap = re.match(r"(?:we |please |always )*(?:use|using|prefer|import|run|call|install|write)s?\b", text, re.I)
    return [
        word
        for word in dict.fromkeys(AVOID.findall(text))
        if len(word) > 1
        and word.lower() not in COMMON
        and (
            swap
            or re.search(r"[\w)][._/-]\w", word)
            or re.search(r"\b(?:use|using|avoid)\s+[`\"']?" + re.escape(word), text, re.I)
        )
    ]


def seen_in(turn, word):
    pattern = checks.mark(word)
    texts = [turn.final, *turn.commands, *(e.new for e in turn.edits)]
    return any(pattern.search(t or "") for t in texts)


def make(repo, text, when, status="new", avoid=()) -> dict:
    return dict(
        id=digest(place(repo) + "\0" + text.lower())[:6],
        text=text,
        avoid=list(avoid),
        count=1,
        again=0,
        first=when,
        last=when,
        status=status,
        seen=[],
    )


def learn(con, turns, heard=(), chat=""):
    """Record possible rules. Returns the new ones, which stay unused until approved.

    heard: times of messages that the agent already marked.
    """
    fresh = []
    for prior, reply in zip(turns, turns[1:]):
        if reply.ts in heard:
            continue
        if not (prior.human and reply.human and (prior.final or prior.edits) and reply.cwd):
            continue
        if prior.session != reply.session or not Path(reply.cwd).is_absolute():
            continue
        text = find(reply.request)
        # A confirmed one-word swap already has its own automatic path.
        if not text or db.excluded(con, reply.cwd) or correction(prior, reply):
            continue
        event = digest("\0".join((reply.session, reply.ts, text)))[:12]
        # A rule for every project keeps its own count.
        shared = load(con, EVERYWHERE)
        where = EVERYWHERE if any(same(r["text"], text) for r in shared) else reply.cwd
        rows = shared if where == EVERYWHERE else load(con, where)
        if any(event in r["seen"] for r in rows):
            continue
        rule = next((r for r in rows if r["status"] != "merged" and same(r["text"], text)), None)
        if rule:
            rule["count"] += 1
            rule["again"] += rule["status"] == "on"
            rule["last"] = reply.ts
            if rule["status"] == "maybe":
                rule["status"] = "new"
                fresh.append(rule)
            elif grow(rule, chat or reply.session):
                fresh.append(rule)
        else:
            avoid = [w for w in named(text) if seen_in(prior, w)]
            rule = make(reply.cwd, text, reply.ts, "new" if clear(text) else "maybe", avoid)
            grow(rule, chat or reply.session)
            rows.append(rule)
            if rule["status"] == "new":
                fresh.append(rule)
        rule["seen"] = (rule["seen"] + [event])[-20:]
        before_and_after(rule, prior, reply)
        save(con, where, rows)
    return fresh


def before_and_after(rule, prior, reply):
    """Keep the line the agent got wrong and the line it wrote after the correction."""
    for change in seen_changes(prior):
        for check in tests(rule):
            bad = checks.in_edit(check, change) if check.kind == "line" else None
            if not bad:
                continue
            new = [c.new for c in seen_changes(reply) if c.path == change.path]
            good = nearest(check, change.path, bad, "\n".join(new))
            if good:
                rule["fix"] = {"bad": bad, "good": good}
                return


def nearest(check, path, bad, text):
    """The line that took the place of the bad one."""
    best, score = None, 0.5
    for line in dict.fromkeys(line.strip() for line in text.splitlines()):
        if not line or line == bad or checks.in_line(check, line, path):
            continue
        ratio = SequenceMatcher(None, bad, line).ratio()
        if ratio > score:
            best, score = line, ratio
    if best and all(
        len(x) <= 140 and redact(x) == x and not UNSAFE_CODE.search(x) for x in (bad, best)
    ):
        return best


def decide(con, repo, rule_id, status, everywhere=False):
    repo = home(con, repo, rule_id)
    # A clear yes from the person is the only way to a rule that can block.
    rule = change(con, repo, rule_id, status=status, soft=False)
    if status == "off":
        for where in homes(con, repo):
            rows = load(con, where)
            if parts := [r for r in rows if r.get("into") == rule_id and r["status"] == "merged"]:
                for r in parts:
                    r.update(status="new", into=None)
                save(con, where, rows)
    if everywhere and status == "on" and all(r["id"] != rule_id for r in load(con, EVERYWHERE)):
        save(con, repo, [r for r in load(con, repo) if r["id"] != rule_id])
        others = [r for r in load(con, EVERYWHERE) if not same(r["text"], rule["text"])]
        save(con, EVERYWHERE, others + [rule])
    return rule


def live(con, session):
    return db.state_get(con, "rules-live:" + session, {}) if session else {}


def remind(con, repo, session, request, *, restart=False):
    """Send every kept rule once, then only the ones that fit the message.

    All of them go again after the chat was shortened (restart) and once in AGAIN messages.
    """
    from shade import notes

    rows = active(con, repo)
    if not rows:
        return ""
    slot = "rules-sent:" + session
    sent = (db.state_get(con, slot) if session and not restart else None) or {}
    at, count = sent.get("at", {}), sent.get("n", 0) + 1
    whole = not at or count - sent.get("whole", 0) >= AGAIN
    query = words(request)
    fits = {r["id"]: len(words(r["text"]) & query) for r in rows}
    # A new fix makes a rule news again.
    tag = {r["id"]: r["id"] + (":" + digest(r["fix"]["good"])[:4] if r.get("fix") else "") for r in rows}
    due = [
        r
        for r in rows
        if whole or tag[r["id"]] not in at or (fits[r["id"]] and count - at[tag[r["id"]]] > GAP)
    ]
    # When not all of them fit, the ones that waited longest go first.
    due.sort(
        key=lambda r: (fits[r["id"]], -at.get(tag[r["id"]], 0), r.get("caught", 0) + r["again"], r["count"], r["last"]),
        reverse=True,
    )
    if whole:
        at = {}  # The ones that do not fit now follow in the next messages.
    lines, used, budget = [], 0, FIRST if whole else BUDGET
    for rule in due:
        line = "- " + rule["text"]
        if rule.get("fix"):
            line += f"\n  Your last mistake: {rule['fix']['bad']}\n  The fix: {rule['fix']['good']}"
        if rule.get("examples"):
            line += "\n  Said before: " + "; ".join(rule["examples"][-2:])
        line += notes.linked(con, rule["text"])
        if lines and used + len(line) > budget:
            continue
        lines.append((bool(rule.get("soft")), line))
        at = {**at, tag[rule["id"]]: count}
        used += len(line)
    if session:
        state = {"repo": place(repo), "n": count, "at": at, "whole": count if whole else sent.get("whole", 0)}
        db.state_put(con, slot, state)
    if session and not restart:
        # Only rule names are kept here, never the request.
        skip = [f"{r['id']}:{c.name}" for r in rows for c in tests(r) if checks.asked_for(c, request)]
        db.state_put(con, "rules-live:" + session, {"repo": place(repo), "skip": skip, "denied": [], "caught": {}})
    if not lines:
        return ""
    sure, often = ([line for soft, line in lines if soft is kind] for kind in (False, True))
    return "\n".join(
        head + "\n" + "\n".join(part)
        for head, part in (
            ("Shade: The user confirmed these rules for this project. Follow them unless this request says otherwise.", sure),
            ("Shade: The user corrected these more than once. Follow them unless this request says otherwise.", often),
        )
        if part
    )


def _read(path):
    try:
        return path.read_text(errors="replace") if path.stat().st_size <= 524288 else ""
    except OSError:
        return ""


def _plain(edit, agent):
    new = edit.new
    if agent == "codex":
        new = "\n".join(line[1:] if line.startswith("+") else line for line in new.splitlines())
    return edit.old, new


def _relative(cwd, path):
    full = Path(cwd) / path
    try:
        return full, full.resolve().relative_to(scope(cwd)).as_posix()
    except ValueError:
        return full, Path(path).as_posix()


def seen_changes(turn):
    rows = []
    for edit in turn.edits:
        old, new = _plain(edit, turn.agent)
        _, path = _relative(turn.cwd, edit.path)
        rows.append(SimpleNamespace(path=path, old=old, new=new, exists=bool(old), before=0, after=0))
    return rows


def coming(cwd, agent, edits):
    """The change as it would be after this tool call."""
    rows = []
    for edit in edits:
        full, path = _relative(cwd, edit.path)
        if SENSITIVE_PATH.search(str(full)):
            # A path rule can protect a sensitive file without reading or keeping its contents.
            rows.append(SimpleNamespace(path=path, old="", new="", exists=full.exists(), before=0, after=0))
            continue
        old, new = _plain(edit, agent)
        disk = _read(full)
        before = len(disk.splitlines())
        whole = not old and agent == "claude"
        after = len(new.splitlines()) + (0 if whole else before - len(old.splitlines()))
        rows.append(
            SimpleNamespace(
                path=path, old=disk if whole else old, new=new, exists=full.exists(), before=before, after=after
            )
        )
    return rows


def landed(turn):
    """The changes of this turn that are really in the files now."""
    rows = []
    for edit in turn.edits:
        old, new = _plain(edit, turn.agent)
        full, path = _relative(turn.cwd, edit.path)
        if SENSITIVE_PATH.search(str(full)):
            continue
        disk = _read(full)
        there = {line.strip() for line in disk.splitlines()}
        new = "\n".join(line for line in checks.added_lines(old, new) if line.strip() in there)
        if new:
            after = len(disk.splitlines())
            grown = len(new.splitlines()) - len(old.splitlines())
            rows.append(
                SimpleNamespace(path=path, old=old, new=new, exists=bool(old), before=after - grown, after=after)
            )
    return rows


def _found(rule, check, changes, commands):
    """Where the rule is broken: path, then the line."""
    if check.kind == "command":
        hit = next((c for c in commands if checks.in_command(check, c)), None)
        return ("a command", " ".join(hit.split())[:140]) if hit else None
    for item in changes:
        bad = checks.in_edit(check, item)
        if bad:
            return item.path, bad
    return None


def _want(con, session, state, rule):
    """A reminder was not enough. Ask once if Shade may block it, and change nothing now."""
    if session and not rule.get("offered"):
        state["want"] = rule["id"]
        db.state_put(con, "rules-live:" + session, state)


def permit(con, repo, session, plain):
    """The one question Shade asks: may this rule stop an edit."""
    state = live(con, session)
    rule = next((r for r in active(con, repo) if r["id"] == state.get("want") and r.get("soft")), None)
    if not rule:
        return ""
    db.state_put(con, "rules-live:" + session, {k: v for k, v in state.items() if k != "want"})
    change(con, repo, rule["id"], offered=_stamp())
    db.state_put(con, "rules-ask:" + session, {"repo": scope(repo), "id": rule["id"], "plain": plain, "block": True})
    yes = "yes" if plain else "keep rule"
    return f'Shade: the agent just broke this reminder: "{rule["text"]}". Block it next time? Type "{yes}".'


def _stamp():
    return datetime.now(timezone.utc).isoformat()


def _count(con, repo, state, rule, name, path, bad):
    """Count one catch per rule per request, and remember the line until it is fixed."""
    if rule["id"] not in state["caught"]:
        report.add(con, "stops")
        change(con, repo, rule["id"], caught=rule.get("caught", 0) + 1, caught_last={"when": _stamp(), "path": path})
    state["caught"][rule["id"]] = {"name": name, "path": path, "bad": bad}


def _short(line):
    return line if len(line) <= 140 else line[:137] + "..."


def before_tool(con, repo, cwd, session, agent, edits, command):
    """Refuse an edit or command that breaks a kept rule, before it happens."""
    rows = active(con, repo)
    if not rows:
        return ""
    state = {"repo": place(repo), "skip": [], "denied": [], "caught": {}, **live(con, session)}
    changes = coming(cwd, agent, edits)
    reasons = []
    call = "call:" + digest(repr([(c.path, c.old, c.new) for c in changes]) + command)[:12]
    # Exactly the same call a second time is a choice. A half-fixed one is not.
    if call in state["denied"]:
        return ""
    for rule in rows:
        for check in tests(rule):
            if f"{rule['id']}:{check.name}" in state["skip"]:
                continue
            place_and_line = _found(rule, check, changes, [command] if command else [])
            if not place_and_line:
                continue
            path, bad = place_and_line
            if rule.get("soft"):
                _want(con, session, state, rule)
                break
            mark = digest("\0".join((rule["id"], check.name, path, bad)))[:12]
            # Three refusals per rule is the limit, so an agent can never get stuck.
            if sum(d.startswith(rule["id"]) for d in state["denied"]) >= 3:
                continue
            state["denied"] += [mark, rule["id"] + ":" + mark]
            state["denied"] += [call] if call not in state["denied"] else []
            _count(con, repo, state, rule, check.name, path, bad)
            text = f'The user\'s rule: "{rule["text"]}". Found {check.name} in {path}: {_short(bad)}'
            if rule.get("fix"):
                text += f"\nA fix that worked before: {rule['fix']['good']}"
            reasons.append(text)
            break
        if len(reasons) == 3:
            break
    if not reasons:
        return ""
    if session:
        db.state_put(con, "rules-live:" + session, state)
    return (
        "Shade stopped this before it happened.\n"
        + "\n".join(reasons)
        + "\nDo it again in a way that follows the rule. If the rule does not fit here, repeat "
        "exactly the same call and tell the user why."
    )


def review(con, repo, turn, session=""):
    """Check the finished work. Returns problems for the agent and notes for the person."""
    state = {"repo": place(repo), "skip": [], "denied": [], "caught": {}, **live(con, session)}
    changes, issues, told = landed(turn), [], []
    for rule in active(con, repo):
        for check in tests(rule):
            if checks.asked_for(check, turn.request):
                continue
            if check.kind == "run-tests":
                where = _untested(turn, changes)
            elif check.kind == "add-test":
                where = checks.needs_test(changes)
            else:
                where = _found(rule, check, changes, turn.commands)
            if not where:
                continue
            path, bad = where
            if rule.get("soft"):
                _want(con, session, state, rule)
                break
            mark = digest("\0".join((rule["id"], check.name, path, bad)))[:12]
            if mark in state["denied"]:
                # A refused command stays in the log. Only a second one really ran.
                if check.kind != "command" or sum(checks.in_command(check, c) for c in turn.commands) > 1:
                    told.append(f'Shade: the agent did not follow "{rule["text"]}" in {path}. Ask it why.')
                break
            _count(con, repo, state, rule, check.name, path, bad)
            issues.append(
                f'The user\'s rule is "{rule["text"]}". Found {check.name} in {path}. Fix it, or say why it is needed.'
            )
            break
    if session and issues:
        db.state_put(con, "rules-live:" + session, state)
    return issues, told


def broken(con, repo, turn):
    return review(con, repo, turn)[0]


def _untested(turn, changes):
    from shade import evidence

    code = {c.path for c in changes if Path(c.path).suffix.lower() in checks.CODE}
    if not code:
        return None
    last = max(n for n, e in enumerate(turn.edits, 1) if _relative(turn.cwd, e.path)[1] in code)
    if any(run[0] >= last for run in turn.runs.values()):
        return None
    # A piped or combined test command has no recorded order, so it gets the benefit of the doubt.
    if any(evidence.RUNNER.match(p.strip()) for c in turn.commands for p in re.split(r"&&|[;|\n]", c)):
        return None
    return sorted(code)[0], "no test run"


def settle(con, repo, session, turn):
    """After a catch, keep the corrected line. The next reminder shows it."""
    state = live(con, session)
    left = dict(state.get("caught", {}))
    for rule in active(con, repo) if left else ():
        item = left.get(rule["id"])
        if not item:
            continue
        check = next((c for c in tests(rule) if c.name == item["name"] and c.kind == "line"), None)
        if not check or SENSITIVE_PATH.search(item["path"]):
            continue
        text = _read(Path(scope(turn.cwd)) / item["path"])
        if item["bad"] in {line.strip() for line in text.splitlines()}:
            continue
        good = nearest(check, item["path"], item["bad"], text)
        if good:
            change(con, repo, rule["id"], fix={"bad": item["bad"], "good": good})
        del left[rule["id"]]
    if left != state.get("caught", {}):
        db.state_put(con, "rules-live:" + session, {**state, "caught": left})


def ask(con, repo, session, fresh):
    from shade import hear

    if not fresh or (fresh[-1]["status"] != "on" and not hear.may_ask(con, session)):
        return ""
    rule = fresh[-1]
    if session:
        if rule["status"] == "on":
            return tell(con, repo, session, rule, False)
        hear.asked(con, repo, session, rule)
        return f'Shade noted: "{rule["text"]}".'
    return (
        f'Shade noticed a rule: "{rule["text"]}". '
        f"Keep it: shade rules keep {rule['id']}   Ignore it: shade rules drop {rule['id']}"
    )


def reply(con, repo, session, message):
    """Take "keep rule" or "skip rule" as the answer to the last question in this chat."""
    from shade import look

    slot = "rules-ask:" + (session or "")
    asked = db.state_get(con, slot) if session else None
    if not asked or asked["repo"] != scope(repo):
        return ""
    bare = BARE.fullmatch(message.strip())
    if bare and asked.get("plain") and not asked.get("old") and (bare[2] or asked.get("block")):
        message = "skip rule" if bare[2] else "keep rule"
        if bare[2] and asked.get("block"):
            con.execute("delete from state where key=?", (slot,))
            con.commit()
            return "Shade will not block it. It stays a reminder."
    said = ANSWER.fullmatch(message.strip())
    # "keep it" may be meant for the agent, so it counts only right after the question.
    if not said or (asked.get("old") and not re.search(r"\brule\b", said[0].split(":")[0], re.I)):
        db.state_put(con, slot, {**asked, "old": True})
        return ""
    status = "on" if said[1].lower() in ("keep", "save") else "off"
    new = " ".join((said[3] or "").split()).strip(" .!\"")
    if new and (status == "off" or len(new) < 3 or not safe(new)):
        return 'Shade kept nothing. Use "keep rule: YOUR WORDS", with no links, emails, paths or secrets.'
    try:
        if new:
            change(con, repo, asked["id"], text=new, avoid=named(new), fix=None)
        rule = decide(con, repo, asked["id"], status, everywhere=bool(said[2]))
    except ValueError:
        return ""
    con.execute("delete from state where key in (?,?)", ("rules-ask:" + session, "hear-open:" + session))
    con.commit()
    if status == "off":
        return f'Shade skipped "{rule["text"]}". It stays off.'
    where = "in every project" if said[2] else "in this project"
    return f'Shade kept "{rule["text"]}". Your agent will be reminded {where}. {promise(rule, look.covers(con, rule))}'


def split(message):
    """The answer to Shade, and what is left for the agent."""
    both = FIRST_ANSWER.fullmatch(message)
    return (both[1], both[2]) if both else (message, "")


def promise(rule, second=False):
    """Say exactly what Shade will do with this rule."""
    from shade import look

    names = list(dict.fromkeys(c.name for c in tests(rule)))
    if names:
        return "Shade also checks the work for: " + ", ".join(names) + "."
    if rule.get("reminder"):
        return "Reminder only. The second look was wrong about this rule twice."
    if second:
        return "This one needs judgment, so the second look checks finished work for it."
    how = "pages checked too: shade look on" if look.VISUAL.search(rule["text"]) else "work checked too: shade look on --text"
    return f"Shade cannot check this one by itself, so it is a reminder only. To have finished {how}"


def command(args):
    import sys

    from shade import look, notes

    con, repo = args.connection, scope(".")
    where = EVERYWHERE if args.everywhere else repo
    notes.pull(con, repo)
    try:
        if args.action == "add":
            text = find(" ".join(args.value)) or " ".join(args.value).strip()
            if not 3 <= len(text) <= 160 or not safe(text):
                raise ValueError("Use 3 to 160 characters, with no links, emails, paths or secrets.")
            rows = [r for r in load(con, where) if not same(r["text"], text)]
            chosen = [make(where, text, _stamp(), "on", named(text))]
            save(con, where, rows + chosen)
        elif args.action == "hear":
            if args.value not in (["on"], ["off"]):
                raise ValueError("Use: shade rules hear on, or shade rules hear off")
            db.state_put(con, "hear_on", args.value == ["on"])
            return print(f"Your agent will {'now' if args.value == ['on'] else 'no longer'} mark your corrections for Shade.")
        elif args.action in ("keep", "drop"):
            ids = args.value
            if ids == ["all"] and args.action == "keep":
                ids = [r["id"] for r in load(con, repo) + load(con, EVERYWHERE) if r["status"] == "new"]
            if not ids:
                raise ValueError(f"Use: shade rules {args.action} ID")
            status = "on" if args.action == "keep" else "off"
            for i in ids:
                home(con, repo, i)  # Change nothing if one ID is wrong.
            chosen = [decide(con, repo, i, status, args.everywhere) for i in ids]
        else:
            return show(con, repo)
    except ValueError as error:
        sys.exit(str(error))
    for rule in chosen:
        if rule["status"] == "off":
            print(f'Dropped: "{rule["text"]}". It stays off.')
        else:
            print(f'Kept: "{rule["text"]}". {promise(rule, look.covers(con, rule))}')
    if any(r["status"] == "on" for r in chosen):
        print("Claude Code and Codex will be sent this text when you work " + ("anywhere." if args.everywhere else "in this project."))


def show(con, repo):
    from shade import look

    mine, shared = load(con, repo), load(con, EVERYWHERE)
    if not any(r["status"] != "off" for r in mine + shared):
        print("No rules in this project yet. Correct your agent as usual, or run shade rules add TEXT.")
    for title, rows, status in (
        ("Noted once", mine + shared, "new"),
        ("Heard once, maybe a rule", mine, "maybe"),
        ("On in this project", mine, "on"),
        ("On everywhere", shared, "on"),
    ):
        group = [r for r in rows if r["status"] == status]
        if group:
            print(title)
        for r in group:
            extra = ""
            if status == "on":
                extra = f", stopped {r.get('caught', 0)}x, said again {r['again']}x"
                extra += ", reminds only" if r.get("soft") else ", checked" if tests(r) else ", second look" if look.covers(con, r) else ", reminder only"
            print(f"  {r['id']}  {r['text']}  (said {r['count']}x{extra})")
    if any(r["status"] == "new" for r in mine + shared):
        print("A note only reminds. It becomes a rule when it comes back in another chat. Keep one now with shade rules keep ID, or all with shade rules keep all.")
