"""Measure actual one-line generations on fresh inputs with and without a Git lesson.

Requires local Ollama. Uses only synthetic examples and a temporary project.
"""

import subprocess
import tempfile
from pathlib import Path

from shade import db, edits, integration, local, practice

# Six demonstrations, then four new inputs for each project convention.
TASKS = [
    (
        "shipping",
        "Set shipping cap to ${}",
        "cap = {}",
        "cap = {}",
        ["3.50", "7", "12.15", "30", "4.25", "8", "9.09", "100.03", "12.90", "40.75"],
        [350, 700, 1215, 3000, 425, 800, 909, 10003, 1290, 4075],
    ),
    (
        "events",
        "Register application event for {}",
        'register("{}")',
        'register("app.{0}", topic="{0}", version=2)',
        "signup billing renewal cancel refund delivery payout reservation pause resume".split(),
        None,
    ),
    (
        "flags",
        "Enable {} mode",
        "{} = True",
        'FLAG_{} = "enabled"',
        "debug sync preview fast safe quiet turbo locked compact light".split(),
        str.upper,
    ),
]


def benchmark(folder, complete=local.complete):
    repo = folder / "project"
    repo.mkdir()

    def git(*args):
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Example",
                "-c",
                "user.email=test@example.org",
                "-c",
                "commit.gpgSign=false",
                "-c",
                "core.hooksPath=/dev/null",
                *args,
            ],
            cwd=repo,
            check=True,
        )

    git("init", "-q")
    source = repo / "settings.py"
    source.write_text("pending = True\n")
    git("add", source.name)
    git("commit", "-qm", "start")
    con = db.connect(folder / "library.db")
    adopted = set()
    try:
        for name, request, draft, template, inputs, convert in TASKS:
            for i, value in enumerate(inputs):
                output = (
                    convert[i] if isinstance(convert, list) else convert(value) if convert else value
                )
                wanted = template.format(output)
                task = request.format(value)
                if i < 6:
                    source.write_text((wanted if i % 2 else draft.format(value)) + "\n")
                    edits.capture(con, repo, task)
                    source.write_text(wanted + "\n")
                    git("commit", "-qam", task)
                    if edits.settle(con, repo) != 1:
                        raise RuntimeError(f"{name}: commit not captured")
                    continue
                if i == 6:
                    keys = [
                        k[6:]
                        for (k,) in con.execute("select key from state where key like 'trial:auto-%'")
                    ]
                    pending = set(keys) - adopted
                    if len(pending) != 1:
                        raise RuntimeError(f"{name}: expected one learned rule")
                    practice.adopt(con, pending.pop())
                    adopted.update(keys)
                    before, after = [], []
                event = {"hook_event_name": "UserPromptSubmit", "prompt": task, "cwd": str(repo)}
                result = integration.handle(con, event, "codex")
                hint = result["hookSpecificOutput"]["additionalContext"] if result else ""
                for context, outcomes in (("", before), (hint, after)):
                    answer = complete(
                        f"Return only one Python source line, without Markdown or comments.\n{context}\nTask: {task}"
                    )
                    if not answer or not answer.strip():
                        raise RuntimeError("Incomplete generation. Check local Ollama.")
                    outcomes.append(answer.strip() == wanted)
                    if context and not outcomes[-1]:
                        print(f"{name} task {i - 5}: expected {wanted!r}, received {answer.strip()!r}")
            yield name, practice.delta(before, after)
    finally:
        con.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        print(local.MODEL, "exact line matches on four new inputs per convention")
        for domain, result in benchmark(Path(temp)):
            print(domain, result, flush=True)
