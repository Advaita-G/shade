"""Demonstrate learning from two corrections, a new task and a changed convention."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def demo(repo):
    env = dict(
        os.environ,
        HOME=str(repo),
        SHADE_HOME=str(repo / "private"),
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
    )

    def run(*args, data=None):
        return subprocess.run(
            args, cwd=repo, env=env, check=True, capture_output=True, text=True, input=data
        ).stdout.strip()

    def shade(*args, data=None):
        return run(sys.executable, "-m", "shade.cli", *args, data=data)

    run("git", "init", "-q")
    run("git", "config", "user.name", "Example")
    run("git", "config", "user.email", "demo@example.org")
    file = repo / "orders.py"
    file.write_text("pending = True\n")
    run("git", "add", "orders.py")
    run("git", "commit", "-qm", "base")
    for arg in ("invoice", "refund"):
        file.write_text(f"queue.put({arg})\n")
        shade("capture", f"Queue the {arg}")
        file.write_text(f"queue.put({arg}, block=False)\n")
        run("git", "commit", "-qam", "user correction")
        shade("settle")
    print(shade("check"))
    new = repo / "alerts.py"
    log = repo / "chat.jsonl"
    event = dict(hook_event_name="Stop", cwd=str(repo), transcript_path=str(log))

    def stop(line, *, recheck=False):
        new.write_text(line + "\n")
        items = [
            dict(type="session_meta", payload=dict(cwd=str(repo), id="demo")),
            dict(
                type="response_item",
                payload=dict(type="message", role="user", content="Queue an urgent alert"),
            ),
            dict(
                type="response_item",
                payload=dict(
                    type="custom_tool_call",
                    name="apply_patch",
                    input=f"*** Add File: alerts.py\n+{line}\n*** End Patch",
                ),
            ),
        ]
        log.write_text("\n".join(map(json.dumps, items)))
        return shade("hook", "codex", "--coach", data=json.dumps(dict(event, stop_hook_active=recheck)))

    warning = json.loads(stop("queue.put((account, alert))"))
    assert warning["decision"] == "block" and "block=False" in warning["reason"]
    print(warning["reason"])
    assert not stop("queue.put((account, alert), block=False)", recheck=True)
    state = shade("status")
    assert "1 no longer flagged" in state
    print(state)
    file.write_text("queue.put(batch)\n")
    shade("capture", "Queue the batch")
    run("git", "commit", "-qam", "keep default")
    shade("settle")
    assert "block=False" not in shade("check")
    print("The later commit kept the default. Shade retired the check.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        demo(Path(tmp).resolve())
