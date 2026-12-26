# Shade

A local tool that turns corrections into rules for Claude Code and Codex. Plain Python 3.9+, no packages, SQLite in `~/.shade`.

- Test: `python3 -m unittest`. Also run it with `/usr/bin/python3` on a Mac, because 3.9 must work.
- See it work: `python3 examples/demo.py --fast`
- Lint: `uvx ruff check --select F shade scripts tests examples`
- Version: change `__version__` in `shade/__init__.py` and add its lines to `shade/news.py`. People see those lines after Shade updates itself.
- Release order: GitHub release first, with the wheel and `version.json` from `scripts/site.py`. Then the website. Shade installs only when both agree.
- Website files: `python3 scripts/site.py FOLDER` writes the wheel, installer, guide and `version.json`.
- README demo: `scripts/demo_svg.py`. Its pink words come from the real engine, so never type them by hand.
- The hook must start fast and must never break a chat. Errors skip the event.
- Never commit chat logs, databases or secrets. Never send data out without a clear yes from the person.
