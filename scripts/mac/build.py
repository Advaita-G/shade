"""Build the Shade window for both kinds of Mac into shade/web/Shade.mac. It needs Apple's command line tools.

Use: python3 scripts/mac/build.py [--snap FILE]     --snap makes a test build that never shows on the screen
"""

import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent.parent / "shade" / "web" / "Shade.mac"


def main():
    snap = len(sys.argv) == 3 and sys.argv[1] == "--snap"
    out = Path(sys.argv[2]).resolve() if snap else OUT
    with tempfile.TemporaryDirectory() as folder:
        made = []
        for chip in ("arm64", "x86_64"):
            made.append(f"{folder}/{chip}")
            subprocess.run(["swiftc", "-O", "-target", f"{chip}-apple-macos12.0", "-runtime-compatibility-version", "none", *(["-D", "SNAP"] if snap else []),
                            str(HERE / "Shade.swift"), "-o", made[-1]], check=True)
            subprocess.run(["strip", "-x", made[-1]], check=True, stderr=subprocess.DEVNULL)
        subprocess.run(["lipo", "-create", *made, "-output", str(out)], check=True)
    subprocess.run(["codesign", "--force", "--sign", "-", "--identifier", "app.shade.local", str(out)], check=True)
    print(out, out.stat().st_size)


if __name__ == "__main__":
    main()
