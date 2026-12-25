# Help with Shade

Shade is plain Python 3.9 or newer. It needs no packages.

```sh
git clone https://github.com/Advaita-G/shade
cd shade
python3 -m unittest          # under a minute, no account needed
python3 examples/demo.py     # the real engine in a temporary folder
```

What makes a change easy to accept:

- **A test that failed before your change.** The tests use real hook events, so copy one that is close to your case.
- **No new packages.** The hook runs before every edit, so it must start fast.
- **Quiet by default.** Shade asks before it keeps a rule. If a new check can be wrong, say how often, and show how you measured it.
- **Nothing leaves the computer** unless the person said yes to exactly that.

Where things are:

| File | What it does |
| --- | --- |
| `shade/integration.py` | Gets the events from Claude Code and Codex |
| `shade/rules.py`, `shade/checks.py` | Keep rules, and check edits and commands |
| `shade/hear.py` | Notices a correction in a chat |
| `shade/look.py`, `shade/screen.py` | The second look at finished pages, replies and code |
| `shade/learn.py`, `shade/lookback.py` | Learn from old chats |
| `shade/update.py` | Finds and installs a new version |

Never put real chat logs in an issue, a test or a pull request.
