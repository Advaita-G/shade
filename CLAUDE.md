# Shade

A local tool that turns corrections into rules for Claude Code and Codex. Plain Python 3.9+, no packages, SQLite in `~/.shade`.

- Test: `python3 -m unittest`. Also run it with `/usr/bin/python3` on a Mac, because 3.9 must work.
- See it work: `python3 examples/demo.py --fast`
- Lint: `uvx ruff check --select F shade scripts tests examples`
- Version: change only `__version__` in `shade/__init__.py`.
- Website files: `python3 scripts/site.py FOLDER` writes the wheel, installer, guide and `version.json`.
- README demo: `scripts/demo_svg.py`. Its pink words come from the real engine, so never type them by hand.
- The hook must start fast and must never break a chat. Errors skip the event.
- Never commit chat logs, databases or secrets. Never send data out without a clear yes from the person.
