"""Make Shade.dmg, the Mac download. It holds the app, and inside the app the same wheel and installer as the website.

Use: python3 scripts/mac/dmg.py FOLDER     FOLDER already holds the files from scripts/site.py
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent))
from shade import app  # noqa: E402

LOOK = """
files, symlinks, format = [{app!r}], {{"Applications": "/Applications"}}, "UDZO"
icon, background = {icon!r}, {back!r}
window_rect, default_view, icon_size, text_size = ((200, 160), (640, 420)), "icon-view", 116, 14
icon_locations = {{"Shade.app": (170, 210), "Applications": (470, 210)}}
show_status_bar = show_tab_view = show_toolbar = show_pathbar = show_sidebar = False
"""


def main():
    out = Path(sys.argv[1]).expanduser().resolve(strict=True)
    wheel = out / json.loads((out / "version.json").read_text())["wheel"]
    extra = [(wheel.name, wheel.read_bytes()), ("install.sh", (out / "install.sh").read_bytes())]
    with tempfile.TemporaryDirectory() as folder:
        made = app.bundle(Path(folder) / "Shade.app", (HERE / "first.sh").read_text(), wheel.name, extra)
        subprocess.run(["/usr/bin/codesign", "--verify", "--strict", str(made)], check=True)
        look = Path(folder) / "look.py"
        look.write_text(LOOK.format(app=str(made), icon=str(app.WEB / "Shade.icns"), back=str(HERE / "dmg.png")))
        # dmgbuild sets the window without opening Finder.
        subprocess.run(["uvx", "dmgbuild", "-s", str(look), "Shade", str(out / "Shade.dmg")], check=True)
    print(out / "Shade.dmg", (out / "Shade.dmg").stat().st_size)


if __name__ == "__main__":
    main()
