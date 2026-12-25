"""Keep tests away from a real agent profile, even when its variable is set."""

import os

for name in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "SHADE_HOME"):
    os.environ.pop(name, None)
# No test may start the daily look on the real website.
os.environ["SHADE_UPDATES"] = "off"
