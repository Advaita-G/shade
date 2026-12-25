"""Exercise both live adapters with disposable chats. No network or agent process."""

import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path


def demo(root):
    env = dict(HOME=str(root), SHADE_HOME=str(root / "private"), PATH=os.environ["PATH"])

    def hook(host, name, sid, **fields):
        event = dict(cwd=str(root), session_id=sid, hook_event_name=name, **fields)
        result = subprocess.run(
            [sys.executable, "-I", "-m", "shade.cli", "hook", host, "--live"],
            cwd=root,
            env=env,
            input=json.dumps(event),
            capture_output=True,
            text=True,
            check=True,
        )
        assert not result.stderr, result.stderr
        response = json.loads(result.stdout or "{}")
        assert "decision" not in response
        return response.get("hookSpecificOutput", {}).get("additionalContext", "")

    def ask(task):
        return hook("codex", "UserPromptSubmit", "next", prompt=task)

    start = datetime.now(timezone.utc) - timedelta(minutes=5)
    query = "Fix the library filters on a new collection"
    for i, tab in enumerate(("authors", "titles")):
        assert not ask(query)
        sid = "chat-" + tab
        log = root / (sid + ".jsonl")
        rows = []
        for task, reply in (
            (
                f"Fix the library filters for {tab}",
                f"I updated the library filters to support searching by {tab}.",
            ),
            (
                "The library filters still reset after I leave. Maybe add a popup.",
                "I changed how the selection is saved.",
            ),
        ):
            hook("claude", "UserPromptSubmit", sid, prompt=task)
            ts = (start + timedelta(seconds=i * 30 + len(rows))).isoformat()
            rows.append(
                dict(type="user", sessionId=sid, cwd=str(root), timestamp=ts, message=dict(content=task))
            )
            rows.append(dict(type="assistant", message=dict(content=[dict(type="text", text=reply)])))
            log.write_text("\n".join(map(json.dumps, rows)))
            hook("claude", "Stop", sid, transcript_path=str(log), last_assistant_message=reply)
    hint = ask(query)
    assert "reload" in hint and "popup" not in hint.lower()
    print(query)
    print(hint)
    for task in ("Fix the search filters", "Change the library filters to reset intentionally"):
        assert not ask(task)
        print("Quiet for", task)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        demo(Path(tmp).resolve())
