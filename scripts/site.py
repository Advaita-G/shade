"""Write the files people install from: one wheel, the installer, its steps and the guide.

Use: python3 scripts/site.py FOLDER
"""

import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kit import ROOT, build_wheel  # noqa: E402


def main():
    out = Path(sys.argv[1]).expanduser().resolve(strict=True)
    with tempfile.TemporaryDirectory() as folder:
        wheel = build_wheel(folder)
        for old in out.glob("shade_review-*.whl"):
            old.unlink()
        shutil.copyfile(wheel, out / wheel.name)
        text = (ROOT / "scripts" / "install.sh").read_text()
        data = dict(version=wheel.name.split("-")[1], wheel=wheel.name, sha256=hashlib.sha256(wheel.read_bytes()).hexdigest())
        for key, value in {"@WHEEL@": data["wheel"], "@SHA256@": data["sha256"], "@VERSION@": data["version"]}.items():
            text = text.replace(key, value)
    (out / "install.sh").write_text(text)
    # An installed Shade reads this once a day.
    (out / "version.json").write_text(json.dumps(data) + "\n")
    shutil.copyfile(ROOT / "scripts" / "install.md", out / "install.md")
    shutil.copyfile(ROOT / "docs" / "START.md", out / "guide.md")
    print(wheel.name)


if __name__ == "__main__":
    main()
