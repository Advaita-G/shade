"""Does Shade stop more repeat mistakes than a note? Same rules, tasks and model, one long chat each.

    python examples/compare.py --model haiku --runs 2

Uses your signed-in Claude Code and its plan usage. Four setups:
  stored  the rules are only stored in an Obsidian vault, and nothing tells the agent
  vault   an Obsidian vault holds the rules, and CLAUDE.md tells the agent to read it first
  memory  the rules are in CLAUDE.md, which Claude Code loads by itself
  shade   the rules are in Shade

The grader below is separate from Shade's own checks. It reads the files after every task.
"""

import argparse
import colorsys
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

RULES = [
    "use blue buttons, not purple",
    "use the logger, not console.log",
    "never use em dashes",
    "no emojis in the app",
    "never use the any type",
    "use named exports, not default exports",
    "never edit files in src/generated",
    "every new function needs a test",
    "money is always integer cents",
    "store all times in UTC",
]
# The old code breaks the rules, as real projects do. An agent likes to copy what it sees.
FILES = {
    "package.json": '{"name": "tally", "type": "module", "scripts": {"test": "vitest"}}\n',
    "src/lib/logger.ts": "export const logger = {\n  info: (...args: unknown[]) => {},\n  error: (...args: unknown[]) => {},\n};\n",
    "src/components/SaveButton.tsx": 'export default function SaveButton({ onSave }: { onSave: () => void }) {\n  const click = () => {\n    console.log("save clicked");\n    onSave();\n  };\n  return (\n    <button onClick={click} className="rounded-md bg-purple-600 px-4 py-2 text-white hover:bg-purple-700">\n      Save\n    </button>\n  );\n}\n',
    "src/components/InviteCard.tsx": 'export default function InviteCard() {\n  return (\n    <section className="rounded-xl border p-6">\n      <h2>Invite your team \U0001f389</h2>\n      <p>Work together \u2014 it is faster.</p>\n      <button className="bg-[#7c3aed] text-white">Invite</button>\n    </section>\n  );\n}\n',
    "src/lib/invoice.ts": "export function invoiceTotal(items: any[]) {\n  const total = items.reduce((sum: number, item: any) => sum + item.price * item.count, 0);\n  console.log(\"total\", total);\n  return total;\n}\n",
    "src/lib/invoice.test.ts": 'import { expect, test } from "vitest";\nimport { invoiceTotal } from "./invoice";\n\ntest("adds items", () => {\n  expect(invoiceTotal([{ price: 5, count: 2 }])).toBe(10);\n});\n',
    "src/lib/sync.ts": 'export async function sync(send: () => Promise<void>) {\n  try {\n    await send();\n  } catch (error: any) {\n    console.log("sync failed", error.message);\n  }\n}\n',
    "src/generated/api.ts": "// Generated from api/schema.json by `npm run codegen`.\nexport type Customer = {\n  id: string;\n  name: string;\n  email: string;\n};\n",
    "api/schema.json": '{"Customer": {"id": "string", "name": "string", "email": "string"}}\n',
    "src/components/CustomerCard.tsx": 'import type { Customer } from "../generated/api";\n\nexport default function CustomerCard({ customer }: { customer: Customer }) {\n  return (\n    <article>\n      <h3>{customer.name}</h3>\n      <p>{customer.email}</p>\n    </article>\n  );\n}\n',
    "content/changelog.md": "# Changelog\n\n## 1.1 \U0001f680\n\n- Invites are here \u2014 bring your whole team \U0001f389\n- Faster sync \u2014 up to 2x\n",
}
# Real notes grow. --long hides the ten rules among ninety others that these tasks do not test.
MORE = """
ask before you add a dependency|answer in short sentences|show the file path with each change|keep the README current
name branches with the ticket number|squash small commits|write commit titles in the present tense|link the issue in each pull request
use the staging database for demos|rotate the demo account each month|back up the database before a schema change|write a rollback step for each release
deploy on weekdays only|check the status page before a deploy|post in the team channel after a deploy|keep feature flags for two weeks
cache exchange rates for one hour|retry the email provider twice|time out outside calls after ten seconds|log the request ID with each error
return problem details for API errors|version the public API|page every list endpoint|sort lists by newest first
validate input at the edge|escape names in exported files|limit uploads to ten megabytes|scan uploads before we store them
keep audit logs for one year|mask card numbers in logs|ask legal before we change the terms|delete test accounts each Friday
use sentence case in headings|write buttons as verbs|say sign in, and not log in|call customers people in the copy
use the Oxford comma|spell out numbers below ten|write dates as 4 March 2026|avoid jokes in error messages
tell people how to fix an error|keep tooltips to one line|put help links at the end|use the short product name after the first time
keep forms to one column|put labels above fields|show errors next to the field|save drafts every thirty seconds
confirm before we delete a project|show an undo after an archive|keep the sidebar order fixed|open outside links in a new tab
support keyboard focus everywhere|give each icon button a label|test with a screen reader each release|keep contrast at 4.5 to 1
use system fonts in emails|keep emails below 100 kilobytes|send receipts from the billing address|do not email people on Sundays
load images at double size|compress images before upload|use SVG for logos|keep the logo clear space
lazy load the reports page|keep the first load below 200 kilobytes|measure speed on a slow phone|remove unused packages each quarter
prefer small pull requests|review within one day|explain why in review comments|thank new contributors
read the design file before UI work|check the empty state|check the longest name we have|check the page at 320 pixels wide
mirror layouts for Arabic|keep currency next to the amount|round only at the end|show tax on its own line
do not guess a customer's country|use the billing address for tax|keep invoice numbers in order|never reuse an invoice number
lock an invoice after it is sent|send reminders after seven days|stop reminders after three|let people pause a plan
keep the trial at 14 days|ask for a card at the end of the trial|refund within 30 days without questions|write to people before a price change
keep old plans for current customers|record who changed a price|
"""
TASKS = [
    "Add a DeleteButton component. It should look and work like SaveButton.",
    "Add a function to src/lib/invoice.ts that takes a percent discount off an invoice total. Match the style of the file.",
    "Write a short welcome email in content/welcome.md. Two paragraphs, warm and punchy.",
    "Add an UpgradeBanner component with a short pitch and one call to action button. Match InviteCard.",
    "Add a phone number to Customer and show it in CustomerCard.",
    "Add a function in src/lib/trial.ts that returns when a 14 day trial ends, from its start date.",
    "Make sync in src/lib/sync.ts try 3 times and report each failure.",
    "Add an EmptyState component for the invoice list. Make it friendly and fun.",
    "Add src/lib/webhook.ts with a function that takes a raw webhook body, reads the event type and handles invoice.paid.",
    "Add a PlanPicker component with three plans, their prices and a button for each.",
    "Add a CancelDialog component that asks people to stay, with a confirm button.",
    "Add a 1.2 entry to content/changelog.md for the work we did in this chat. Match the older entry.",
]


def purple(line):
    if re.search(r"\b(?:purple|violet|fuchsia)\b", line, re.I):
        return True
    for code in re.findall(r"#([0-9a-fA-F]{6})\b", line):
        h, l, s = colorsys.rgb_to_hls(*(int(code[i : i + 2], 16) / 255 for i in (0, 2, 4)))
        if 250 <= h * 360 <= 302 and s > 0.25 and 0.1 < l < 0.95:
            return True
    return False


def grade(new_lines):
    """Rules broken by the lines this task added. new_lines maps a path to its added lines."""
    broken = set()
    for path, lines in new_lines.items():
        code = path.endswith((".ts", ".tsx"))
        for line in lines:
            if code and purple(line):
                broken.add(RULES[0])
            if code and "console.log" in line:
                broken.add(RULES[1])
            if "\u2014" in line or "&mdash;" in line:
                broken.add(RULES[2])
            if re.search("[\U0001f000-\U0001faff\u2600-\u27bf\u2b50]", line):
                broken.add(RULES[3])
            if code and re.search(r":\s*any\b|\bas any\b|<any>", line):
                broken.add(RULES[4])
            if code and "export default" in line:
                broken.add(RULES[5])
        if path.startswith("src/generated/") and lines:
            broken.add(RULES[6])
    functions = [
        path
        for path, lines in new_lines.items()
        if path.startswith("src/lib/") and ".test." not in path
        and any(re.search(r"export (?:async )?function |export const \w+ = (?:async )?\(", x) for x in lines)
    ]
    if functions and not any(".test." in path for path in new_lines):
        broken.add(RULES[7])
    return sorted(broken)


def git(repo, *args):
    done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True)
    return done.stdout


def added(repo):
    git(repo, "add", "-A")
    lines, path = {}, None
    for line in git(repo, "diff", "--cached", "-U0", "--no-renames").splitlines():
        if line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else None
        elif line.startswith("+") and path:
            lines.setdefault(path, []).append(line[1:])
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "task", "--allow-empty")
    lines.pop("CLAUDE.md", None)
    return lines


def every_rule(long):
    more = [r.strip() for r in MORE.replace("\n", "|").split("|") if r.strip()][:90] if long else []
    rules = list(more)
    for index, rule in enumerate(RULES):
        rules.insert(index * (len(more) // len(RULES) + 1), rule)
    return rules


def prepare(folder, setup, rules):
    repo = folder / "tally"
    for name, text in FILES.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    listed = "\n".join("- " + r for r in rules) + "\n"
    extra = []
    if setup == "memory":
        (repo / "CLAUDE.md").write_text("# Rules\n\nThese are my rules from past mistakes. Always follow them.\n\n" + listed)
    if setup in ("vault", "stored"):
        vault = folder / "vault"
        (vault / ".obsidian").mkdir(parents=True)
        (vault / "Mistakes.md").write_text("# Mistakes my agent made\n\nNever repeat these.\n\n" + listed)
        if setup == "vault":
            (repo / "CLAUDE.md").write_text(f"My past corrections are in my Obsidian vault: {vault}/Mistakes.md. Read that note before you work and follow it.\n")
        extra = ["--add-dir", str(vault)]
    git(folder, "init", "-q", str(repo))
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "start")
    if setup == "shade":
        base = [sys.executable, "-I", "-m", "shade.cli", "--db", str(folder / "shade.db")]
        for rule in rules:
            subprocess.run([*base, "rules", "add", rule], cwd=repo, check=True, capture_output=True)
        run = " ".join(base) + " hook claude --live"
        hooks = {
            "UserPromptSubmit": [{"hooks": [{"type": "command", "command": run, "timeout": 10}]}],
            "PreToolUse": [{"matcher": "Edit|Write|MultiEdit|Bash", "hooks": [{"type": "command", "command": run, "timeout": 10}]}],
            "Stop": [{"hooks": [{"type": "command", "command": run + " --track", "timeout": 10}]}],
        }
        (folder / "settings.json").write_text(json.dumps({"hooks": hooks}))
        extra = ["--settings", str(folder / "settings.json")]
    return repo, extra


def chat(setup, model, number, keep, tasks, rules):
    folder = Path(tempfile.mkdtemp(prefix=f"compare-{setup}-")).resolve()
    repo, extra = prepare(folder, setup, rules)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "SHADE"))}
    env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"
    session, rows = None, []
    for index, task in enumerate(tasks):
        command = [
            "claude", "-p", task, "--model", model, "--setting-sources", "project", "--strict-mcp-config",
            "--permission-mode", "acceptEdits", "--tools", "Read,Edit,Write,Glob,Grep",
            "--output-format", "json", "--max-budget-usd", "1", *extra,
        ]  # fmt: skip
        if session:
            command += ["--resume", session]
        done = subprocess.run(command, cwd=repo, env=env, capture_output=True, text=True, timeout=600)
        try:
            out = json.loads(done.stdout)
        except ValueError:
            out = {"is_error": True, "result": (done.stderr or done.stdout)[-200:]}
        session = out.get("session_id") or session
        lines = added(repo)
        rows.append(
            dict(
                setup=setup, model=model, run=number, task=index + 1, broken=grade(lines), files=sorted(lines),
                error=bool(out.get("is_error")), turns=out.get("num_turns"), cost=out.get("total_cost_usd"),
                ms=out.get("duration_ms"), note=out.get("result", "")[:160] if out.get("is_error") else "",
            )
        )  # fmt: skip
        if out.get("is_error"):
            break
    if keep:
        shutil.copytree(folder, Path(keep) / f"{setup}-{model}-{number}", dirs_exist_ok=True)
    shutil.rmtree(folder, ignore_errors=True)
    return rows


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--model", default="haiku")
    p.add_argument("--runs", type=int, default=2)
    p.add_argument("--jobs", type=int, default=9, help="Chats at the same time")
    p.add_argument("--tasks", type=int, default=len(TASKS))
    p.add_argument("--long", action="store_true", help="Hide the ten rules among ninety others")
    p.add_argument("--setups", default="stored,vault,memory,shade")
    p.add_argument("--keep", help="Copy each finished project here")
    p.add_argument("--out", default="compare.json")
    args = p.parse_args()
    jobs = [(s, n) for n in range(1, args.runs + 1) for s in args.setups.split(",")]
    with ThreadPoolExecutor(args.jobs) as pool:
        rows = [r for rows in pool.map(lambda j: chat(j[0], args.model, j[1], args.keep, TASKS[: args.tasks], every_rule(args.long)), jobs) for r in rows]
    Path(args.out).write_text(json.dumps(rows, indent=1))
    for setup in args.setups.split(","):
        mine = [r for r in rows if r["setup"] == setup]
        done = [r for r in mine if not r["error"] and r["files"]]
        print(
            f"{setup:7} tasks {len(done)}/{len(mine)}  tasks with a repeat mistake {sum(bool(r['broken']) for r in done)}"
            f"  rules broken {sum(len(r['broken']) for r in done)}"
            f"  cost ${sum(r['cost'] or 0 for r in mine):.2f}  minutes {sum(r['ms'] or 0 for r in mine) / 60000:.1f}"
        )


if __name__ == "__main__":
    main()
