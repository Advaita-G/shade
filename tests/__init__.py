"""Keep tests away from a real agent profile, even when its variable is set."""

import atexit
import os
import shutil
import tempfile

for name in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "SHADE_HOME"):
    os.environ.pop(name, None)
# No test may start the daily look on the real website.
os.environ["SHADE_UPDATES"] = "off"
# No test may put an icon, a setting or a file in the real home folder.
os.environ["HOME"] = tempfile.mkdtemp(prefix="shade-tests-")
atexit.register(shutil.rmtree, os.environ["HOME"], True)
os.environ["SHADE_NO_OPEN"] = "1"
