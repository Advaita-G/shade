"""Watch Shade learn one correction and stop the repeat. Nothing to install, no model and no account.

Use: python3 examples/demo.py          (add --fast to skip the pauses, or --json for the lines as data)

The lines from the agent are a script. Every line from Shade comes from the real hooks, running on a temporary folder.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INK, DIM, PINK, OFF = "\033[1m", "\033[2m", "\033[38;5;211m", "\033[0m"


def story(base):
    """Yield (who, text) for each line of the demo."""
    shop = base / "shop"
    shop.mkdir()
    subprocess.run(["git", "init", "-q", str(shop)], check=True)
    env = {**os.environ, "HOME": str(base), "SHADE_HOME": str(base), "SHADE_UPDATES": "off", "PYTHONPATH": str(ROOT)}
    env.pop("SHADE_INNER", None)

    def hook(chat, kind, **event):
        event.update(session_id=chat, cwd=str(shop), hook_event_name=kind)
        done = subprocess.run([sys.executable, "-m", "shade.cli", "hook", "claude", "--live"], env=env, cwd=ROOT,
                              input=json.dumps(event), capture_output=True, text=True, check=True)
        return json.loads(done.stdout) if done.stdout.strip() else {}

    def finish(chat, asked, said):
        """The agent ends its turn, and Shade reads the chat log like it does in Claude Code."""
        log = base / f"{chat}.jsonl"
        same = dict(sessionId=chat, cwd=str(shop), entrypoint="cli", userType="external", isSidechain=False)
        first = dict(same, type="user", uuid="1", timestamp="2026-01-05T10:00:00.000Z", turnOrigin="human", promptSource="typed",
                     message=dict(role="user", content="Make the buttons for the shop"))
        reply = dict(same, type="assistant", uuid="2", timestamp="2026-01-05T10:00:05.000Z",
                     message=dict(role="assistant", content=[dict(type="text", text="Done. The buttons are purple.")]))
        lines = [first, reply,
                 {**first, "uuid": "3", "timestamp": "2026-01-05T10:01:00.000Z", "message": dict(role="user", content=asked)},
                 {**reply, "uuid": "4", "timestamp": "2026-01-05T10:01:05.000Z",
                  "message": dict(role="assistant", content=[dict(type="text", text=said)])}]
        log.write_text("\n".join(map(json.dumps, lines)) + "\n")
        return hook(chat, "Stop", transcript_path=str(log), stop_hook_active=False, last_assistant_message=said)

    def save(color):
        text = f".button {{ background: {color}; }}\n"
        got = hook("chat-2", "PreToolUse", tool_name="Write", tool_input=dict(file_path=str(shop / "pricing.css"), content=text))
        return got.get("hookSpecificOutput", {}).get("permissionDecisionReason", "")

    yield "day", "Monday"
    asked, said = "use blue buttons, not purple", "Changed. The buttons are blue now."
    yield "you", asked
    hook("chat-1", "UserPromptSubmit", prompt=asked)
    yield "agent", said
    yield "shade", finish("chat-1", asked, said)["systemMessage"]
    yield "you", "keep rule"
    yield "shade", hook("chat-1", "UserPromptSubmit", prompt="keep rule")["reason"]
    yield "day", "Thursday, a new chat"
    yield "you", "add a pricing page"
    hook("chat-2", "UserPromptSubmit", prompt="add a pricing page")
    yield "write", "pricing.css  background: #7c3aed"
    stopped = save("#7c3aed")
    assert stopped, "Shade must stop purple."
    yield "stop", stopped
    assert not save("#2563eb"), "Shade must allow blue."
    yield "write", "pricing.css  background: #2563eb"
    yield "saved", "Saved. The button is blue, and you did not say it again."


def show(lines, pause):
    look = {
        "day": lambda t: f"\n{DIM}{t}{OFF}\n", "you": lambda t: f"{INK}> {t}{OFF}", "agent": lambda t: f"  {t}",
        "shade": lambda t: f"{PINK}  {t}{OFF}", "write": lambda t: f"{DIM}  Write {t}{OFF}",
        "stop": lambda t: f"{PINK}  {t}{OFF}", "saved": lambda t: f"  {t}\n",
    }
    for who, text in lines:
        print(look[who](text), flush=True)
        time.sleep(pause)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        lines = story(Path(folder).resolve())
        if "--json" in sys.argv:
            print(json.dumps(list(lines), indent=1))
        else:
            show(lines, 0 if "--fast" in sys.argv else 1.2)
