"""Try Shade in a throwaway repository with a separate case library. No model calls."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def demo(base):
    store = base / "store"
    store.mkdir()
    env = dict(
        os.environ,
        SHADE_HOME=str(base / "library"),
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
    )

    def run(*command, data=None):
        p = subprocess.run(
            command, cwd=store, env=env, text=True, input=data, stdout=subprocess.PIPE, check=True
        )
        return p.stdout.strip()

    def shade(*args, data=None):
        return run(sys.executable, "-m", "shade.cli", *args, data=data)

    run("git", "init", "-q")
    run("git", "config", "user.name", "Local demo")
    run("git", "config", "user.email", "demo@example.org")
    file = store / "shipping.py"
    file.write_text("limit = 0\n")
    run("git", "add", "shipping.py")
    run("git", "commit", "-qm", "Base price")
    print("Six sample changes. The developer stores limits in cents.")
    for region, amount, correct in [
        ("west", 50, False),
        ("east", 70, True),
        ("north", 85, False),
        ("local", 30, True),
        ("south", 60, False),
        ("remote", 90, True),
    ]:
        file.write_text(f"{region}_limit = {amount * 100 if correct else amount}\n")
        shade("capture", f"Set {region} shipping limit to ${amount}")
        file.write_text(f"{region}_limit = {amount * 100}\n")
        run("git", "commit", "-qam", region)
        assert shade("settle").endswith("1")
    print(shade("practice", "--edits", "shipping limit"))
    print(shade("adopt", "shipping-limit"))
    task = "Set city shipping limit to $42"
    print("New request:", task)
    for agent in ("claude", "codex"):
        event = {"hook_event_name": "UserPromptSubmit", "prompt": task, "cwd": str(store)}
        response = json.loads(shade("hook", agent, data=json.dumps(event)))
        hint = response["hookSpecificOutput"]["additionalContext"]
        assert "city_limit = 4200" in hint
        print(agent, hint)
    assert not shade("brief", "Improve the navigation")
    print("Unrelated request received no suggestion.")
    print(shade("revoke", "shipping-limit"))
    assert not shade("brief", task)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        demo(Path(temp))
