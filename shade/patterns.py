"""Find a repeated complaint and concrete rework. Neither establishes approval."""

import json
import re
from pathlib import Path

from shade.retrieve import tokens

TENTATIVE = re.compile(
    r"\b(?:maybe|perhaps|might|possibly|could try|what if|not sure|i wonder|can we try|i guess)\b", re.I
)
IGNORE = (
    r"\b(?:don'?t want|do not want|avoid|if|would|could|might|isn'?t|aren'?t|no longer|"
    r"(?:do not|don'?t) (?:think|feel|say)|(?:doesn'?t|didn'?t|never|not|don'?t) (?:look|feel|seem)|"
    r"(?:old|previous|example|original) \w+|"
    r"used to|rather than|instead of|he said|she said|they said|their|example|hypothetically)\b"
)
BACKREF = re.compile(
    r"^\s*(?:(?:no|but|and|okay|ok|bro)[, ]+)*(?:it|this|that|these|they|everything|all of this) "
    r"(?:still |keeps? )?(?:is|are|looks?|feels?|reads?|sounds?|resets?|disappears?|doesn'?t|fails?|won't|gets?)\b"
)

READ = "Text was hard to read. Check the smallest labels against their background at actual size on narrow and wide screens."
LAYOUT = "The layout felt generic. Compare the actual first view and the next state with an approved reference for this task. Keep approved elements."
DENSITY = "Too much competed for attention. Check the first action and whether real content stays readable at the narrowest width."
RESET = "A choice disappeared. Change the selection, leave and return, then reload and verify the saved value in a safe test."
BROKEN = "The original action still failed. Reproduce that action through the normal entry point, check the resulting state and try a second input."
LENGTH = (
    "Earlier drafts ran long. Keep this short and cut repeated explanation. Preserve required details."
)
VOICE = "The wording sounded artificial. Check the draft against an approved sample for this audience and preserve the writer's phrasing."
REASK = "Repeated permission requests caused friction. Check existing authorization before asking again. Keep every required approval."
METHOD = "A named procedure was missed. Check its required steps against the work, and say which steps were verified."
MISSED = (
    r"\b(?:you|u) (?:didn'?t|did not|forgot to|skipped|never) (?:even |actually )?"
    r"(?:use |follow |run |apply )?(?:the )?([a-z][\w-]*(?: [a-z][\w-]*){0,3})"
)

CHECKS = {
    METHOD: MISSED,
    READ: r"too (?:small|faint|muted) to read|(?:labels?|text|type|fonts?|captions?|titles?) (?:are|is|looks?) (?:still |way )?too (?:small|faint|muted|tiny)|(?:can'?t|cannot|hard to) read|illegible|unreadable",
    LAYOUT: r"(?:looks?|feels?|is|are) (?:(?:like|so|absolutely|really|very|too|still|just|genuine(?:ly)?|the epitome of) ){0,6}(?:ai slop|slop|generic|bland|unorganic|cookie.cutter|a template|bad[ -]looking|ugly|terrible|awful|trash)"
    r"|(?:looks?|(?:ui|design|layout|interface) is) (?:(?:so|very|really|genuinely|absolutely|still) ){0,5}bad(?! at\b)",
    DENSITY: r"too (?:crowded|cluttered|busy|much going on)|(?:can'?t|cannot) (?:comprehend|tell where to start)|everything competes",
    RESET: r"(?:still |keeps? )?(?:resets?|disappears?|gets? lost) (?:when|after|on|every)|(?:keeps? |still )reset(?:s|ting)?|doesn'?t (?:save|persist|remember)",
    BROKEN: r"still (?:broken|doesn'?t work|not (?:working|fixed)|fails?|won'?t open)|didn'?t fix|nothing (?:changed|happened)",
    LENGTH: r"(?:way |still )?too (?:long|wordy|much text)|make (?:this|it) shorter",
    VOICE: r"(?:sounds?|reads?) (?:like |so |too )*(?:an? )?(?:ai|robotic|fake)|doesn'?t sound like me|not how i write",
    REASK: r"why (?:are|do) (?:you|u) ask(?:ing)? (?:me )?again|stop asking (?:me )?(?:again|for permission)|already (?:gave (?:you |u )?(?:permission|approval)|said yes)",
}


def complaints(text):
    # Hide quoted examples before splitting, including sentences inside the quote.
    text = re.sub(r'"[^"]*"|“[^”]*”|\x60[^\x60]*\x60', '""', text.lower().replace("’", "'"))
    for clause in re.split(
        r"[.!;\n]+|(?<=\?)\s+|,\s*(?=maybe|perhaps|can you|could you|please|but |because )"
        r"|\s+(?:and )?(?=(?:maybe|perhaps) (?:try|use|you|we|add|needs?)\b)",
        text,
    ):
        if TENTATIVE.search(clause) or re.search(IGNORE, clause, re.I) or re.search(r'["“]', clause):
            continue
        for check, pattern in CHECKS.items():
            if "?" in clause and check != REASK:
                continue
            if re.search(r"\b(?:" + pattern + r")\b", clause):
                yield check, clause


def words(text):
    text = re.sub(r"\b(?:landing page|home ?page|web ?site|web page)\b", "website", text, flags=re.I)
    text = re.sub(r"\bui\b", "interface", text, flags=re.I)
    text = re.sub(r"\b(?:animate|animated|moving|motion)\b", "animation", text, flags=re.I)
    return {
        w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w
        for w in tokens(text)
        if len(w) > 2
    }


# These are the only subjects that can be reviewed for transfer between projects.
SURFACES = set(
    "website interface sidebar dashboard label text screen background layout card button navigation hero font page animation design".split()
)
COMMON = SURFACES | set(
    "checkout selection setting filter form workflow email message paragraph note draft essay".split()
)
INTERNAL = re.compile(
    r"\b(?:api|endpoints?|quer(?:y|ies)|database|back[- ]?end|server|auth|schema|bug|tests?|"
    r"backups?|archive of|cache|validator|metadata)\b",
    re.I,
)


def focus(request):
    # An email about a database and a database query about email have different targets.
    return re.split(
        r"\b(?:about|regarding|concerning|behind|describing|explaining)\b",
        request,
        maxsplit=1,
        flags=re.I,
    )[0]


def shared(con, row):
    if row["quote"] in (METHOD, REASK) or not row["topic"] or not set(row["topic"].split()) <= COMMON:
        return False
    projects = {
        r[0]
        for r in con.execute(
            """select distinct p.repo
        from preferences p join preference_observations o using(id) left join preference_modes m using(id)
        where p.topic=? and p.quote=? and coalesce(m.mode,'')!='revoked' and o.example_hash is not null
        and not exists (
            select 1 from preferences q join preference_observations other using(id)
            where q.repo!=p.repo and q.quote=p.quote
            and (other.session=o.session or other.example_hash=o.example_hash)
        )""",
            (row["topic"], row["quote"]),
        )
    }
    return row["repo"] in projects and len(projects) >= 2


def method(text, clause):
    hit = re.search(MISSED, clause, re.I)
    if not hit:
        return
    parts = hit[1].split()
    while parts:
        name = " ".join(parts)
        if re.search(
            r"\b(?:use|using|apply|follow|run|with|via)\s+(?:the )?" + re.escape(name) + r"\b",
            text,
            re.I,
        ):
            if len(name) > 2 and name not in {
                "this",
                "that",
                "tool",
                "workflow",
                "thing",
                "what",
                "me",
                "all",
            }:
                return name
        parts.pop()


def rework(prior, reply):
    """Scope to the subject shared by the task and complaint, never the proposed solution."""
    for check, clause in complaints(reply.request):
        prompt = words(prior.request)
        target = (prompt & words(clause)) - set(
            "please make look still can could cannot work does not too now very really again fix change "
            "want get help here all new right same feel like use stop just think thing need should "
            "more don that page one give write draft design edit update create keep "
            "slop generic product plan has had was did nothing why every anything entire absolutely "
            "everything said told doing these bro sure save like gonna use please again".split()
        )
        if check == METHOD:
            name = method(prior.request, clause)
            if name and (prior.edits or len(prior.final.split()) >= 8):
                return name, check, False
            continue
        if check == REASK:
            if not re.search(
                r"\b(?:should i|can i|do you want|would you like|want me to|permission|approve)\b",
                prior.final,
                re.I,
            ):
                continue
            target = prompt - {"finish", "run", "please", "make", "update", "implement", "help", "let"}
            if len(target) < 2:
                continue
        if check in (LAYOUT, DENSITY, READ):
            anchors = SURFACES | {"caption", "title"} if check == READ else SURFACES
            visible = words(prior.final)
            if not (prompt | words(clause) | visible) & anchors:
                continue
            if not target & anchors:
                target = words(clause) & anchors & (visible | prompt) or prompt & anchors
                if not target and prior.edits:
                    target = words(clause) & anchors
                if not target and BACKREF.match(clause) and len(visible & anchors) == 1:
                    target = visible & anchors
            if target & {"website", "dashboard"}:
                target.discard("interface")
        elif (
            not target
            and BACKREF.match(clause)
            and not re.search(r"\b(?:and|or|also)\b", prior.request, re.I)
        ):
            target = prompt - set(
                "please draft write create edit fix repair make release change improve build update revise rewrite check new still help".split()
            )
            if len(target) < 2:
                continue
        if not target or len(target) > 5:
            continue
        if check in (RESET, BROKEN) and target & {"checkout", "selection", "filter", "setting", "form"}:
            target.discard("workflow")
        before = {Path(prior.cwd) / e.path: e.new.strip() for e in prior.edits if e.new and e.path}
        revised = any(
            e.new
            and e.path
            and (Path(reply.cwd) / e.path) in before
            and e.new.strip() != before[Path(reply.cwd) / e.path]
            for e in reply.edits
        )
        if check in (LENGTH, VOICE):
            a, b = prior.final, reply.final
            if len(a.split()) < 20 or len(b.split()) < 4 or a == b:
                continue
            revised = check == LENGTH and len(b.split()) * 3 <= len(a.split()) * 2
        elif (
            not prior.edits
            and check != REASK
            and not (
                len(prior.final.split()) >= 8
                and (target & words(prior.final) or (BACKREF.match(clause) and len(target) >= 2))
                and not re.search(r"\b(?:i['’]ll|i will|i plan|going to|should i)\b", prior.final, re.I)
            )
        ):
            continue
        return " ".join(sorted(target)), check, revised


SETTING = re.compile(
    r"(?<![\w.-])(font-?size|line-?height|padding|gap|opacity|timeout|retries|delay|duration|volume)"
    r"""\s*[:=]\s*["']?(\d{1,5}(?:\.\d{1,3})?)(px|ms|s|rem|em|%)?(?![\w.%])""",
    re.I,
)


def measure(prior, reply, check):
    if check == LENGTH:
        return json.dumps(["word count", "", len(prior.final.split()), len(reply.final.split())])
    if len(reply.edits) != 1:
        return
    edit = reply.edits[0]
    old = edit.old.strip()
    new = edit.new.removeprefix("+").strip()
    if not old or "\n" in old or len(old) > 512:
        return
    if not any(
        e.path == edit.path
        and sum(line.removeprefix("+").strip() == old for line in e.new.splitlines()) == 1
        for e in prior.edits
    ):
        return
    for a in SETTING.finditer(old):
        b = SETTING.match(new, a.start())
        if (
            b
            and (old[: a.start(2)], old[a.end(2) :]) == (new[: b.start(2)], new[b.end(2) :])
            and float(a[2]) != float(b[2])
        ):
            prop = re.sub(r"([a-z])([A-Z])", r"\1 \2", a[1]).replace("-", " ").lower()
            return json.dumps([prop, a[3] or "", float(a[2]), float(b[2])])


def changes(con, key):
    rows = con.execute(
        """select example_hash,measurement from preference_observations
        where id=? and measurement is not null order by ts desc,example_hash""",
        (key,),
    )
    samples = list({h: json.loads(m) for h, m in rows}.values())
    if len(samples) < 2 or len({(name, unit, x < y) for name, unit, x, y in samples}) != 1:
        return ""
    name, unit, _, _ = samples[0]
    examples = ", ".join(f"{a:g}{unit} to {b:g}{unit}" for _, _, a, b in sorted(samples[:2]))
    return f"Earlier revisions changed {name} ({examples}). "


def applies(row, request):
    if re.search(
        r"^\s*plan(?:ning)?\b|\b(?:please|let['’]?s|you) plan\b|\bplan (?:for|to)\b|"
        r"\b(?:plan only|explain|explanation|discuss|why|advice|ideas?|unchanged|preserve|keep|"
        r"intentionally|deliberately|how (?:do|can)|do you think|instead)\b",
        request,
        re.I,
    ):
        return False
    if row["quote"] == METHOD:
        return bool(
            re.search(
                r"\b(?:use|using|apply|follow|run|with|via)\s+(?:the )?"
                + re.escape(row["topic"])
                + r"\b",
                request,
                re.I,
            )
        )
    if not set(row["topic"].split()) <= words(focus(request)):
        return False
    if row["quote"] in (RESET, BROKEN, READ, LAYOUT, DENSITY) and re.search(
        r"\b(?:write|compose|draft|prepare|create)\b.{0,44}\b(?:blog|post|article|docs?|documentation|guide|newsletter|e-?mail|summary|description|memo)\b",
        request,
        re.I,
    ):
        return False
    if row["quote"] == RESET and re.search(
        r"\b(?:make|set|to|should|must|let|have|allow|ensure|force)\b[^.!?]{0,70}\b(?:reset|clear|forget|discard|drop)\b"
        r"|\b(?:reset|clear|discard|forget)[ -](?:all )?(?:button|control|action|option|link|command|shortcut)\b",
        request,
        re.I,
    ):
        return False
    if row["quote"] == LENGTH and re.search(
        r"\b(?:long|detailed|expand|comprehensive|in depth)\b", request, re.I
    ):
        return False
    if row["quote"] == READ and re.search(
        r"\b(?:smaller|fainter|subtle|muted|tiny)\b"
        r"(?!\s+(?:(?:mobile|phone|tablet)\s+)?(?:screens?|devices?|windows?|viewports?|phones?|tablets?|displays?))",
        request,
        re.I,
    ):
        return False
    if row["quote"] == REASK:
        return bool(
            re.search(r"\b(?:run|finish|continue|execute|complete|implement)\b", request, re.I)
            and not re.search(r"\b(?:ask|wait|before|permission|confirm|approval)\b", request, re.I)
        )
    if row["quote"] in (LAYOUT, DENSITY, READ) and (
        INTERNAL.search(request)
        or re.search(
            r"\b(?:deploy|assignment|sql|schema|spreadsheet|export|parser|migration)\b",
            focus(request),
            re.I,
        )
    ):
        return False
    return bool(
        re.search(
            r"\b(?:build|design|redesign|implement|revise|refresh|edit|change|adjust|rework|"
            r"make|update|improve|fix|create|finish|rewrite|draft|write|prepare|add|repair)\b",
            request,
            re.I,
        )
    )
