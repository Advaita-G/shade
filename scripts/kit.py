"""Make the private beta kit: one wheel, one guide, one offline demo and their checksums."""

import hashlib
import subprocess
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRIVATE = (".db", ".log", ".jsonl", ".env")


def build_wheel(folder):
    subprocess.run(["uv", "build", "-q", "--wheel", "--out-dir", folder, str(ROOT)], check=True)
    wheel = next(Path(folder).glob("*.whl"))
    names = zipfile.ZipFile(wheel).namelist()
    sources = {f"shade/{p.relative_to(ROOT / 'shade')}" for p in (ROOT / "shade").rglob("*.py")}
    if {n for n in names if n.endswith(".py")} != sources:
        raise SystemExit("The wheel does not match the source files.")
    if any(n.endswith(PRIVATE) for n in names):
        raise SystemExit("A private file is in the wheel.")
    return wheel


def main():
    with tempfile.TemporaryDirectory() as folder:
        wheel = build_wheel(folder)
        files = [wheel, ROOT / "docs" / "START.md", ROOT / "examples" / "feedback.py"]
        sums = "".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in files)
        out = ROOT / "dist" / f"Shade-{wheel.name.split('-')[1]}-private-beta.zip"
        out.parent.mkdir(exist_ok=True)
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as kit:
            for path in files:
                kit.write(path, path.name)
            kit.writestr("SHA256SUMS", sums)
    out.chmod(0o600)
    print(out)


if __name__ == "__main__":
    main()
