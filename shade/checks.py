"""Turn the plain words of a rule into exact checks. Local text rules, no model.

A rule with no exact check stays a reminder. Shade never guesses at taste.
"""

import colorsys
import math
import re
from fnmatch import fnmatch
from functools import lru_cache
from pathlib import PurePosixPath
from types import SimpleNamespace

PROSE = {".md", ".mdx", ".txt", ".rst"}
SCRIPT = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte"}
STYLE = {".css", ".scss", ".less", ".sass"}
OTHER = ".py .rb .go .rs .java .kt .swift .php .c .cc .cpp .h .cs .sh .html"
CODE = SCRIPT | STYLE | set(OTHER.split())
COMMENT = re.compile(r"\s*(?://|#(?![0-9a-f]{3,8}\b)|\*|/\*|--|<!--)", re.I)
DIRECTIVE = re.compile(
    r"#!|@ts-|eslint|prettier|biome|noqa|type:|pragma|region|copyright|license|coding[:=]", re.I
)

NOT = r"\b(?:never|no more|no|not|don'?t|do not|stop|avoid|without|instead of|rather than|over)\b"
# The part of the rule that names what to avoid.
BAD = re.compile(NOT + r"[ :]+(.+?)(?=[,;]|\.\s|\.?$|\s+(?:just |please )?use\b|\s+but\b)", re.I)
# "never remove the comments" protects comments. It does not forbid them.
SPARE = re.compile(
    r"(?:ever |to )?(?:remov|delet|skip|forget|chang|drop|touch|edit|modif|break|los|hid|miss|ignor"
    r"|renam|overwrit|updat|ship|commit)\w*\b",
    re.I,
)
# A narrower rule than Shade can check exactly, so it stays a reminder.
NARROW = re.compile(
    r"\b(?:unless|except|only|when|if|after|before|until|outside|inside|without|in|on|for|from|to)\b"
    r"(?!\s+(?:(?:the|our|this|any|my|all)\s+)*(?:app|code\w*|ui|project|repo|site|website|pages?|copy|text"
    r"|files?|css|styles?|jsx|tsx|ts|typescript|javascript|python|components?|production|prod|everything"
    r"|anything|here)\b)",
    re.I,
)
CALL = re.compile(NOT + r"\s+(?:ever\s+)?(?:run|call|execute|use)\s+((?:[^.`]|`[^`]*`)+)", re.I)
ORDER = re.compile(r"\b(?:without|before|after|until|except|when|if|in|on|from)\b", re.I)
PROGRAMS = set(
    "git npm npx pnpm yarn bun bunx node deno python python3 pip pip3 uv poetry pytest cargo go "
    "rails rake prisma terraform docker kubectl helm aws curl wget rm".split()
)
RUNNER = r"(?:bin/|(?:npx|bundle\s+exec|bunx|pnpm\s+(?:exec|dlx)|uv\s+run|poetry\s+run|python(?:3(?:\.\d+)?)?\s+-m)\s+)?"
EMOJI = "[\U0001f000-\U0001faff\u2705\u274c\u2728\u26a0\u2b50\u2764\u26a1\ufe0f]"
HEX = r"(?<![\w&/])#(?:[0-9a-f]{8}|[0-9a-f]{6}|[0-9a-f]{3})\b"
ANY_ASK = (
    r"^(?:use |using |the |ts |typescript )*[`'\":]*any[`'\"]*(?: types?| as a type| in (?:ts|typescript))?$"
    r"|[`'\"]any[`'\"]|\bany types?$"
)
ANY_LOOK = r":\s*any\b|\bas any\b|<any\b|\bany\[\]|,\s*any>"

# name, words that ask for it, what it looks like, file types, also in prose
CONCEPTS = [
    ("an em dash", r"\b(?:em|long)[ -]?dash(?:es)?\b|^(?:use |using )?[`'\"]?\u2014[`'\"]?$", r"\u2014|&mdash;|\\u2014", None, True),
    ("an en dash", r"\ben[ -]?dash(?:es)?\b|^(?:use |using )?[`'\"]?\u2013[`'\"]?$", r"\u2013|&ndash;|\\u2013", None, True),
    ("an emoji", r"\bemojis?\b", EMOJI, None, True),
    ("console.log", r"\bconsole[. ]?logs?\b", r"\bconsole\.log\b", SCRIPT, False),
    ("print()", r"\bprint(?:\(\)| statements?| calls?)|^(?:use |using )?prints?$", r"^\s*print\(", {".py"}, False),
    ("the any type", ANY_ASK, ANY_LOOK, {".ts", ".tsx", ".vue", ".svelte"}, False),
    (
        "a default export",
        r"\bdefault exports?\b|\bexport default\b",
        r"^\s*export default\b|\bas default\b",
        SCRIPT,
        False,
    ),
    ("a gradient", r"\bgradients?\b", r"gradient|\bbg-(?:linear|radial|conic)\b", None, False),
    (
        "an inline style",
        r"\binline (?:styles?|css)\b",
        r"style=\{\{|\bstyle=[\"'](?!--)",
        SCRIPT | {".html"},
        False,
    ),
    ("!important", r"!important", r"!important", None, False),
    ("a TODO", r"\btodos?\b", r"\b(?:TODO|FIXME)\b", CODE, False),
    ("a comment", r"^(?!.*\b(?:review|pr)\b)(?:\w+ ){0,3}comments?$", None, CODE, False),
    ("var", r"^(?:use |using )?[`'\"]?var[`'\"]?$", r"^\s*(?:export )?var\s", SCRIPT, False),
    (
        "a class component",
        r"\bclass components?\b",
        r"\bextends\s+(?:React\.)?(?:Pure)?Component\b",
        SCRIPT,
        False,
    ),
    (
        "a pixel size",
        r"^(?:use |using )?(?:px|pixels?)(?: values?| units?)?$",
        r"\b\d+px\b",
        STYLE | SCRIPT,
        False,
    ),
    ("a semicolon", r"\bsemi-?colons?\b", r";\s*$", SCRIPT, False),
    ("a tab indent", r"^(?:use |using )?tabs?$", r"^\t", CODE - {".go"}, False),
    ("a space indent", r"^(?:use |using )?spaces$", r"^ {2,}\S", CODE, False),
    (
        "a hex color",
        r"\bhex(?: codes?| colou?rs?| values?)?\b|\bhard-?cod\w* colou?rs?\b",
        HEX,
        STYLE | SCRIPT | {".html"},
        False,
    ),
    ("placeholder text", r"\blorem(?: ipsum)?\b|\bplaceholder text\b", r"\blorem ipsum\b", None, True),
]
# Commands that put code live on common hosts.
SHIPS = (
    r"|(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?deploy\b|(?:firebase|wrangler|fly|flyctl|railway|cdk|sls|serverless)\s+deploy\b"
    r"|railway\s+up\b|git\s+push\s+(?:heroku|production|prod)\b"
)
# Build output and temporary files are made again, so removing them deletes nobody's work.
SPARE_PATH = (
    r"(?:(?:\./)?(?:node_modules|dist|build|coverage|__pycache__|\.next|\.cache|\.pytest_cache)/?(?=\s|$)"
    r"|(?:/private)?/(?:tmp|var/folders)/(?!\S*\.\.)\S+)"
)
# name, words in the rule, the command, words in a request that allow it
COMMANDS = [
    (
        "a force push",
        r"\bforce[- ]?push\w*\b",
        r"git\s+(?:-\S+\s+)*push\b.*\s(?:--force\b|-f\b|--force-with-lease\b)",
        r"\bforce\b",
    ),
    (
        "a push to main",
        r"\bpush\w*\b.*\b(?:main|master)\b",
        r"git\s+push\b.*\b(?:main|master)\b",
        r"\bpush\b",
    ),
    (
        "git push",
        r"^(?:ever )?(?:git )?push(?:ing)?\b(?!.*\b(?:to|main|master|force)\b)",
        r"git\s+(?:-\S+\s+)*push\b",
        r"\bpush\b",
    ),
    ("rm -rf", r"\brm -rf\b", r"(?:sudo\s+)?rm\s+(?:-\w*r\w*f|-\w*f\w*r|-r\s+-f|-f\s+-r)", r"\brm -rf\b"),
    (
        "--no-verify",
        r"--no-verify|\bskip\w*\b.*\bhooks?\b",
        r"git\s.*--no-verify\b",
        r"--no-verify|\bskip\b.*\bhooks?\b",
    ),
    (
        "a production deploy",
        r"^(?:ever )?(?:run |do )?(?:a |any )?(?:auto[- ]?)?deploy\w*(?: \w+){0,2}? (?:to|on|in) (?:the )?prod(?:uction)?\b"
        r"|^(?:ever )?(?:run |do )?(?:a |any )?prod(?:uction)? deploy",
        RUNNER + r"(?:(?:vercel|netlify)\b.*\s--prod(?:uction)?(?=\s|$)|vercel\s+(?:promote|redeploy)\b" + SHIPS + ")",
        r"\bdeploy|\bgo live\b|\bprod(?:uction)?\b|\bship\b",
    ),
    (
        "a deploy",
        r"^(?:ever )?(?:run |use |do )?(?:a |any )?(?:auto[- ]?)?"
        r"(?:(?:vercel|netlify|firebase|wrangler|fly|flyctl) )?deploy(?:s|ing|ments?)?"
        r"(?=$| (?:anything|it|this|the (?:app|site|website)|without|unless|until|before|by|on your own)\b)",
        RUNNER
        + r"(?:(?:vercel|netlify)\s+(?:deploy|--prod)\b|vercel(?:\s+--?\S+)*\s*$|vercel\s+(?:promote|redeploy)\b"
        + SHIPS
        + ")",
        r"\bdeploy|\bgo live\b|\bpublish|\bship\b",
    ),
    (
        "deleting files",
        r"^(?:ever )?(?:delet|remov|eras)\w* (?:(?:any|my|our|the|existing|user) )*(?:files?|folders?|director(?:y|ies))"
        r"(?=$| (?:without|unless|until|before|on your own)\b)",
        r"(?:sudo\s+)?(?:(?:rm|unlink|rmdir|trash)\s+(?!(?:-\S+\s+)*(?:" + SPARE_PATH + r"\s*)+$)\S"
        r"|git\s+rm\s+(?!.*--cached)|find\s.*\s-delete\b)",
        r"\b(?:delet|remov|eras|clean|rm\b|get rid)",
    ),
    (
        "dropping a table",
        r"^(?:ever )?drop\w* (?:(?:any|my|our|the|existing|database|db|production|prod) )*(?:tables?|databases?)\b",
        r"(?is:.*\b(?:psql|mysql|mariadb|sqlite3|duckdb|supabase|wrangler)\b[^|&]*\bdrop\s+(?:table|database)\b)|dropdb\b",
        r"\bdrop",
    ),
]

# hue range in degrees, then the names a stylesheet uses for that family
COLORS = {
    "purple": ((250, 302), "purple violet fuchsia"),
    "violet": ((250, 302), "purple violet"),
    "pink": ((303, 344), "pink fuchsia"),
    "red": ((345, 372), "red rose crimson"),
    "orange": ((14, 40), "orange"),
    "yellow": ((41, 66), "yellow amber"),
    "green": ((75, 168), "green emerald lime"),
    "teal": ((169, 189), "teal cyan"),
    "blue": ((190, 249), "blue sky indigo"),
}
PAINTED = SCRIPT | STYLE | {".html", ".svg", ".swift", ".kt", ".dart", ".php"}
PAINT = re.compile(
    r"colou?r|background|\bbg\b|fill|stroke|border|shadow|theme|tint|accent|variant|class|gradient|-\d{2,3}\b", re.I
)
GRAYS = "gray grey slate zinc neutral stone"
LITERAL = re.compile(
    r"(?<![\w&/])#([0-9a-f]{6}|[0-9a-f]{3})(?:[0-9a-f]{2})?\b"
    r"|\brgba?\(\s*(\d+)[,\s]+(\d+)[,\s]+(\d+)"
    r"|\bhsla?\(\s*([\d.]+)(?:deg)?[,\s]+([\d.]+)%[,\s]+([\d.]+)%"
    r"|\boklch\(\s*([\d.]+)(%?)\s+([\d.]+)\s+([\d.]+)",
    re.I,
)

PROTECT = re.compile(
    r"\b(?:never|don'?t|do not|stop|avoid)\s+(?:ever\s+)?(?:directly\s+|manually\s+)?"
    r"(?:edit|touch|chang|modif|overwrit|updat|delet)\w*\s+"
    r"(.+?)(?=[,;]|\.\s|\.?$|\s+(?:unless|without|when|if|by)\b)",
    re.I,
)
LOCKS = (
    "package-lock.json pnpm-lock.yaml yarn.lock bun.lockb poetry.lock uv.lock Cargo.lock "
    "Gemfile.lock composer.lock go.sum"
).split()
SIZE = re.compile(
    r"\b(?:files?|components?|modules?)\b.*?\b(?:under|below|less than|max(?:imum)?(?: of)?|at most"
    r"|(?:no |not |never )?(?:over|longer than|more than|above))\s+(\d{2,4})\s+lines?\b",
    re.I,
)
RUN_TESTS = re.compile(
    r"\b(?:always|every time|didn'?t|did not|forgot to|must|make sure|before|after|without)\b.*"
    r"\b(?:run|ran|running)\b.{0,20}\btests?\b"
    r"|\brun\b.{0,20}\btests?\b.*\b(?:before|after|every|always)\b",
    re.I,
)
ADD_TEST = re.compile(
    r"\b(?:every|each|all|always|any)\b.*\b(?:add|needs?|write|has|have|gets?|must|should|with|include)\b"
    r".{0,20}\btests?\b",
    re.I,
)
NO_TESTS = re.compile(r"\b(?:never|don'?t|do not|stop|avoid)\s+(?:\w+\s+)?(?:run|add|writ|includ)\w*\b", re.I)
SKIP_TESTS = re.compile(
    r"\b(?:no|skip|without|don'?t (?:run|add|write))\s+(?:the\s+|any\s+|a\s+)?tests?\b", re.I
)
FUNCTION = re.compile(
    r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s+\w+"
    r"|^\s*(?:export\s+)?const\s+\w+\s*=\s*(?:async\s*)?(?:\([^)]*\)|\w+)\s*(?::[^=]+)?=>"
    r"|^\s*(?:async\s+)?def\s+(?!_)\w+|^\s*(?:pub\s+)?fn\s+\w+|^func\s"
)
TEST_FILE = re.compile(
    r"(?:^|/)(?:tests?|__tests__|specs?)/|[._-](?:test|spec)s?\.|(?:^|/)test_|(?:^|/)conftest", re.I
)
ABSENT = re.compile(r"\.not\b|assertNot|doesNot|refute|\bnot in\b|\bnot_to\b")
# These files only work with a default export.
DEFAULT_NEEDED = re.compile(
    r"(?:^|/)(?:pages/|(?:page|layout|template|loading|error|not-found|default|route|middleware|sitemap"
    r"|robots|manifest)\.[jt]sx?$)|\.(?:config|stories)\.\w+$|\.(?:vue|svelte)$"
)
NEGATED = re.compile(
    NOT + r"[^.;,]{0,30}$|\b(?:remove|replace|swap|get rid of|drop)\b[^.;,]{0,30}$", re.I
)


def mark(word):
    """The exact word, or the word inside a style name such as bg-purple-600."""
    word = re.escape(word)
    return re.compile(rf"(?<![\w.-]){word}(?![\w-])|(?<=\w)-{word}-\d+(?![\w-])", re.I)


def rgb(match):
    """Read any CSS color as red, green and blue from 0 to 1."""
    if match[1]:
        text = match[1] if len(match[1]) == 6 else "".join(c * 2 for c in match[1])
        return tuple(int(text[i : i + 2], 16) / 255 for i in (0, 2, 4))
    if match[2]:
        return tuple(min(int(match[i]), 255) / 255 for i in (2, 3, 4))
    if match[5]:
        hue = float(match[5]) % 360 / 360
        return colorsys.hls_to_rgb(hue, min(float(match[7]), 100) / 100, min(float(match[6]), 100) / 100)
    light, chroma = float(match[8]) / (100 if match[9] else 1), float(match[10])
    angle = math.radians(float(match[11]))
    a, b = chroma * math.cos(angle), chroma * math.sin(angle)
    x = (light + 0.3963377774 * a + 0.2158037573 * b) ** 3
    y = (light - 0.1055613458 * a - 0.0638541728 * b) ** 3
    z = (light - 0.0894841775 * a - 1.2914855480 * b) ** 3
    linear = (
        4.0767416621 * x - 3.3077115913 * y + 0.2309699292 * z,
        -1.2684380046 * x + 2.6097574011 * y - 0.3413193965 * z,
        -0.0041960863 * x - 0.7034186147 * y + 1.7076147010 * z,
    )
    return tuple(
        min(1.0, 12.92 * max(c, 0) if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055) for c in linear
    )


def in_family(line, family):
    for match in LITERAL.finditer(line):
        # An issue number such as #123 is not a color.
        if (
            match[1]
            and len(match[1]) == 3
            and match[1].isdigit()
            and not re.search(r"[:\"'(\[]\s*$", line[: match.start()])
        ):
            continue
        color = rgb(match)
        hue, light, _ = colorsys.rgb_to_hls(*color)
        # A pale or almost black tint reads as a neutral, so it does not count.
        strong = max(color) - min(color)
        if family == "gray":
            if strong < 0.08 and 0.12 < light < 0.97:
                return True
        elif family == "black":
            if light < 0.06:
                return True
        elif strong >= 0.22:
            low, high = COLORS[family][0]
            if low <= hue * 360 <= high or low <= hue * 360 + 360 <= high:
                return True
    return False


def _line(name, hit, ask, exts=None, prose=False, comments=False):
    return SimpleNamespace(
        kind="line", name=name, hit=hit, ask=ask, exts=exts, prose=prose, comments=comments
    )


def _color(family, names):
    words = [mark(n) for n in names.split()]

    def hit(line, path):
        # "purple pipe" in a sentence is not a color choice.
        return in_family(line, family) or bool(PAINT.search(line)) and any(w.search(line) for w in words)

    ask = re.compile(rf"\b(?:{'|'.join(names.split())})\b|#[0-9a-f]{{6}}\b", re.I)
    return _line(family, hit, ask, PAINTED)


def _concept(name, ask, look, exts, prose):
    if look is None:

        def hit(line, path):
            return bool(COMMENT.match(line)) and not DIRECTIVE.search(line)

    else:
        pattern = re.compile(look, re.I if exts is None or name == "a hex color" else 0)

        def hit(line, path):
            if name == "a default export" and DEFAULT_NEEDED.search(path):
                return False
            return bool(pattern.search(line))

    if name == "the any type":
        ask = r"[`'\"]any[`'\"]|\bany types?\b"
    elif name == "a comment":
        ask = r"\bcomments?\b"
    ask = re.compile(ask.replace("^", "").replace("$", r"\b"), re.I)
    return _line(name, hit, ask, exts, prose, comments=look is None or name == "a TODO" or prose)


# A rule about writing to people says nothing about code, so it is checked only in files that can hold a letter.
LETTERS = re.compile(
    r"\b(?:e-?mails?|outreach|cover letters?|essays?|captions?|tweets?|(?:blog|social) posts?|messages? to|dms?)\b", re.I
)
ABOUT_CODE = re.compile(
    r"\b(?:code|scripts?|javascript|typescript|js|ts|python|css|functions?|files?|templates?)\b"
    r"|\b(?:in|on|or|and)\s+(?:(?:the|our|my|this)\s+)?(?:apps?|ui|sites?|websites?|pages?|components?|project|repo)\b",
    re.I,
)
LETTER_FILES = PROSE | {".html", ".eml"}


@lru_cache(maxsize=512)
def build(text, avoid=()):
    """Every exact check in this rule. None means it can only be a reminder."""
    text = " ".join(text.replace("\u2019", "'").split())
    found, only_letters = [], bool(LETTERS.search(text)) and not ABOUT_CODE.search(text)
    narrowed = set()
    for part in BAD.findall(text):
        part = part.strip(" .")
        narrow = NARROW.search(part)
        if narrow:
            narrowed.update(word for word in avoid if mark(word).search(part, 0, narrow.start()))
        for name, words, look, ask in COMMANDS:
            if re.search(words, part, re.I):
                found.append(
                    SimpleNamespace(
                        kind="command", name=name, hit=re.compile(look), ask=re.compile(ask, re.I)
                    )
                )
                break
        else:
            if not narrow and (command := _plain_command(part)) and command not in avoid:
                found.append(_command(command, text))
                continue
        if SPARE.match(part) or narrow:
            continue
        for concept in CONCEPTS:
            wanted = re.search(concept[1], part, re.I)
            if concept[0] == "a default export" and re.match(r"(?:use |using )?default$", part, re.I):
                wanted = re.search(r"\bexports?\b", text, re.I)
            if wanted:
                found.append(_concept(*concept))
        for family, (_, names) in COLORS.items():
            if re.search(rf"\b{family}s?\b", part, re.I):
                found.append(_color(family, names))
        if re.search(r"\bgr[ae]ys?\b", part, re.I):
            found.append(_color("gray", GRAYS))
        if re.search(r"\bblack\b", part, re.I):
            found.append(_color("black", "black"))
    named = " ".join(c.name for c in found).lower().split()
    for word in avoid:
        if word.lower() in named or word in narrowed:
            continue
        found.append(_line(word, lambda line, path, p=mark(word): bool(p.search(line)), mark(word)))
        found.append(_command(word, text))
    if only_letters:
        # A check made just for code, such as a semicolon at the end of a line, has no meaning in a letter.
        found = [c for c in found if c.kind != "line" or not c.exts or not c.exts <= CODE]
        for check in found:
            if check.kind == "line":
                check.exts = LETTER_FILES & (check.exts or LETTER_FILES)
    found += _shell(text)
    protected = PROTECT.search(text)
    targets = _targets(protected[1]) if protected else []
    if targets:
        words = "|".join(re.escape(t.strip("*/")) for t in targets)
        found.append(
            SimpleNamespace(
                kind="path",
                name=" or ".join(targets[:3]),
                targets=targets,
                existing=bool(re.search(r"\b(?:old|existing|applied|past|migrations?)\b", protected[1], re.I)),
                ask=re.compile(words, re.I),
            )
        )
    size = SIZE.search(text)
    if size:
        found.append(
            SimpleNamespace(kind="size", name=f"more than {size[1]} lines", most=int(size[1]), ask=None)
        )
    if not NO_TESTS.search(text):
        if ADD_TEST.search(text) and not re.search(r"\b(?:run|ran|running)\b", text, re.I):
            found.append(
                SimpleNamespace(kind="add-test", name="a new function with no test", ask=SKIP_TESTS)
            )
        elif RUN_TESTS.search(text):
            found.append(
                SimpleNamespace(kind="run-tests", name="no test run after the last edit", ask=SKIP_TESTS)
            )
    return tuple(found)


def _plain_command(part):
    """Without code marks, require a known program or an explicit command with a flag."""
    command = re.sub(r"^(?:ever )?(?:run|call|execute|use) ", "", part, flags=re.I)
    if not re.fullmatch(r"\w[\w.-]*(?: [\w@./:=+-]+)*", command):
        return
    program = command.partition(" ")[0]
    if program in PROGRAMS or (command != part and re.search(r" --?[a-zA-Z]", command)):
        return command


def _command(command, text):
    look, ask = r"\s+".join(re.escape(w) for w in command.split()), mark(command)
    if re.match(r"pip(?!\w)", command) and "pip3" not in text:
        # pip3 is the same program under another name, unless the rule tells the two apart.
        look = r"pip(?:3(?:\.\d+)?)?" + look[3:]
        ask = re.compile(ask.pattern + r"|(?<![\w.-])" + look + r"(?![\w-])", re.I)
    return SimpleNamespace(kind="command", name=command, hit=re.compile(RUNNER + look + r"(?=\s|$)"), ask=ask)


def _shell(text):
    """Commands a rule names in code marks, such as "never run `terraform apply`"."""
    found = []
    for part in CALL.findall(text):
        if ORDER.search(re.sub(r"`[^`]*`", "", part)):
            continue
        for command in re.findall(r"`([^`]+)`", part):
            words = command.split()
            if len(words) < 2:
                continue
            look = r"\s(?:.*\s)?".join(re.escape(w) for w in words)
            names = [w for w in words if not w.startswith("-")] or words
            found.append(
                SimpleNamespace(
                    kind="command",
                    name=command,
                    hit=re.compile(rf"(?!(?:echo|printf|grep|rg|man|which)\s)(?:.*\s)?{look}(?=\s|$)"),
                    ask=re.compile("|".join(rf"(?<!\w){re.escape(w)}(?!\w)" for w in names[-1:]), re.I),
                )
            )
    return found


def _targets(text):
    found = []
    for raw in text.split():
        word = raw.strip("`'\",()").rstrip(".")
        if not word.strip("/"):
            continue
        if "/" in word or word.startswith("*.") or re.search(r"^\.\w[\w.-]*$|\w\.[a-z]\w{0,7}$", word):
            found.append(word)
        elif re.fullmatch(r"lock-?files?", word, re.I):
            found.extend(LOCKS)
        elif re.fullmatch(r"migrations?|vendor|generated|node_modules", word, re.I):
            found.append(word.lower())
    folder = re.search(r"\b([\w.-]+)\s+(?:folder|directory|dir)\b", text)
    if folder and not found and folder[1].lower() not in ("the", "this", "that", "any", "whole"):
        found.append(folder[1])
    return list(dict.fromkeys(found))


def protects(check, path):
    path = path.replace("\\", "/")
    parts = PurePosixPath(path).parts
    for target in check.targets:
        clean = target.strip("/")
        if "*" in clean:
            if fnmatch(path, clean) or fnmatch(parts[-1] if parts else "", clean):
                return True
        elif "/" in clean:
            if ("/" + path).endswith("/" + clean) or f"/{clean}/" in "/" + path:
                return True
        elif clean == "generated":
            if any("generated" in p.lower() or ".gen." in p for p in parts):
                return True
        elif clean.rstrip("s") == "migration":
            if any(p.lower() in ("migrations", "migration", "migrate") for p in parts[:-1]):
                return True
        elif clean == ".env" and parts and parts[-1].startswith(".env."):
            if not parts[-1].endswith((".example", ".sample", ".template")):
                return True
        elif clean in parts:
            return True
    return False


def asked_for(check, request):
    """The person can always ask for the thing. "not purple" does not ask for purple."""
    if not check.ask:
        return False
    if check.kind in ("add-test", "run-tests"):
        return bool(check.ask.search(request))
    return any(not NEGATED.search(request[: m.start()]) for m in check.ask.finditer(request))


def added_lines(old, new):
    before = {line.strip() for line in old.splitlines()}
    return [line for line in new.splitlines() if line.strip() and line.strip() not in before]


def in_line(check, line, path):
    kind = PurePosixPath(path).suffix.lower()
    if check.exts is not None and kind not in check.exts:
        return False
    if kind in PROSE and not check.prose:
        return False
    if not check.comments and COMMENT.match(line):
        return False
    # A test that proves the bad thing is absent has to name it.
    if TEST_FILE.search(path) and ABSENT.search(line):
        return False
    return check.hit(line, path)


def in_command(check, command):
    """Compare the program that ran, so a search for the word is fine."""
    if check.name == "dropping a table":
        # The SQL sits inside the quotes, so read them. A search for the words is still fine.
        search = r"\s*(?:sudo\s+)?(?:grep|rg|echo|printf|cat|git)\s"
        parts = re.split(r"&&|\|\||[|]", command)
        return any(check.hit.match(part.strip()) and not re.match(search, part) for part in parts)
    # A "|" inside quotes is part of a search, not a new command.
    bare = re.sub(r"'[^']*'|\"(?:\\.|[^\"\\])*\"", "''", command)
    for part in re.split(r"&&|\|\||[;|\n]", bare):
        if check.hit.match(re.sub(r"^(?:\w+=\S+\s+)+", "", part.strip())):
            return True
    return False


def in_edit(check, change):
    """The line or path that breaks the rule, or nothing."""
    if check.kind == "line":
        lines = added_lines(change.old, change.new)
        return next((line.strip() for line in lines if in_line(check, line, change.path)), None)
    if check.kind == "path":
        return change.path if protects(check, change.path) and (change.exists or not check.existing) else None
    if check.kind == "size" and change.after and PurePosixPath(change.path).suffix.lower() in CODE:
        # A file that was already too long is not this edit's mistake.
        return f"{change.after} lines" if change.after > check.most >= change.before else None


def needs_test(changes):
    """A new function, with no test file touched in the same work."""
    if any(TEST_FILE.search(c.path) for c in changes):
        return None
    skip = STYLE | {".tsx", ".jsx", ".sh", ".html"}
    for change in changes:
        if PurePosixPath(change.path).suffix.lower() not in CODE - skip:
            continue
        for line in added_lines(change.old, change.new):
            if FUNCTION.search(line):
                return change.path, line.strip()
    return None
