"""Draw the README demo from the real output of examples/demo.py. The wrong color is the sun, and Shade is the moon.

Use: python3 scripts/demo_svg.py WIDE.jpg TALL.jpg GEIST.woff2 GEIST_MONO.woff2
The two pictures show the eclipse of the website without its text, at 1280 by 640 and 620 by 1000.
The fonts are subsets of Geist (OFL).
Writes assets/demo.svg and assets/demo-phone.svg.
"""

import base64
import sys
import tempfile
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "examples"))
from demo import story  # noqa: E402

LONG = 19.0  # seconds for one loop
LAYOUTS = {
    # Canvas, then the scene: its size, its moon and how large it is drawn. Then the text.
    "demo.svg": dict(w=1200, h=640, scene=(1280, 640), moon=(640, 347, 269), scale=1, cx=890, cy=347,
                     x=56, y=96, size=28, step=39, wrap=39, fade=(300, 720)),
    "demo-phone.svg": dict(w=640, h=1150, scene=(620, 1000), moon=(307, 403, 303), scale=1.04, cx=320, cy=214,
                           x=40, y=650, size=31, step=43, wrap=39, fade=None),
}
PURPLE, BLUE = "#7c3aed", "#2563eb"


def real(lines):
    """Take the words from the engine, so the picture cannot promise something Shade does not say."""
    said = [text for who, text in lines if who in ("shade", "stop")]
    ask = said[0].split(" For all your projects")[0]
    kept = said[1].split(" Your agent")[0]
    stop = said[2].split("\n")[0]
    assert ask.startswith("Shade: keep this as a rule?") and kept.startswith("Shade kept") and "stopped" in stop
    return ask, kept, stop


def wrap(text, width):
    rows = [""]
    for word in text.split():
        if rows[-1] and len(rows[-1]) + 1 + len(word) > width:
            rows.append(word)
        else:
            rows[-1] = (rows[-1] + " " + word).strip()
    return rows


class Film:
    def __init__(self, layout):
        self.at, self.css, self.body, self.count = layout, [], [], 0

    def frames(self, steps, ease="cubic-bezier(.23,1,.32,1)"):
        """steps: (second, css) pairs. Each state holds until the next pair."""
        name = f"k{self.count}"
        self.count += 1
        rows = "".join(f"{100 * t / LONG:.2f}%{{{css}}}" for t, css in steps)
        self.css.append(f"@keyframes {name}{{{rows}}}.{name}{{animation:{name} {LONG}s {ease} infinite}}")
        return name

    def show(self, start, end, rise=8):
        """Fade in at start and out at end."""
        off, on = f"opacity:0;transform:translateY({rise}px)", "opacity:1;transform:none"
        steps = [(0, on)] if start == 0 else [(0, off), (start, off), (start + 0.45, on)]
        steps += [(end, on), (min(end + 0.3, LONG), "opacity:0;transform:none")]
        if end + 0.3 < LONG:
            steps.append((LONG, off))
        return self.frames(steps)

    def text(self, rows, y, kind, start, end, still=False):
        a = self.at
        spans = "".join(f'<tspan x="{a["x"]}" y="{y + i * a["step"]}">{escape(row)}</tspan>' for i, row in enumerate(rows))
        self.body.append(f'<text class="{kind} {self.show(start, end)}{" still" if still else ""}">{spans}</text>')
        return y + len(rows) * a["step"]


def draw(layout, lines, picture, sans, mono):
    a, f = layout, Film(layout)
    ask, kept, stop = real(lines)
    w, h, cx, cy, r = a["w"], a["h"], a["cx"], a["cy"], a["moon"][2] * a["scale"]
    gap = a["step"] * 0.55
    end1, end2 = 8.3, 18.4

    # The first chat.
    y = f.text(["Monday"], a["y"], "dim", 0, end1) + gap
    y = f.text(["\u203a use blue buttons, not purple"], y, "you", 1.0, end1) + gap * 0.3
    y = f.text(["Changed. The buttons are blue now."], y, "dim", 2.1, end1) + gap
    y = f.text(wrap(ask, a["wrap"]), y, "shade", 3.2, end1) + gap
    y = f.text(["\u203a keep rule"], y, "you", 5.2, end1) + gap * 0.3
    f.text(wrap(kept, a["wrap"]), y, "shade", 6.1, end1)

    # The next chat.
    y = f.text(["Thursday, a new chat"], a["y"], "dim", 8.8, end2, True) + gap
    y = f.text(["\u203a add a pricing page"], y, "you", 9.5, end2, True) + gap
    y = f.text(["pricing.css"], y, "dim", 10.5, end2, True)
    bad = y
    y = f.text([f"background: {PURPLE}"], y, "code", 10.5, end2, True) + gap * 0.3
    long = a["size"] * 0.6 * 19
    cut = f.frames([(0, "transform:scaleX(0)"), (12.4, "transform:scaleX(0)"), (12.9, "transform:none"), (LONG, "transform:none")])
    hide = f.show(12.3, end2, 0)
    f.body.append(f'<g class="{hide} still"><rect class="cut {cut} still" x="{a["x"]}" y="{bad - a["size"] * 0.34:.1f}" '
                  f'width="{long:.0f}" height="2.5" fill="#ff7a8e"/></g>')
    y = f.text(wrap(stop, a["wrap"]), y, "shade", 12.6, end2, True) + gap
    y = f.text(["pricing.css"], y, "dim", 15.0, end2, True)
    y = f.text([f"background: {BLUE}"], y, "code", 15.0, end2, True) + gap
    f.text(["You did not say it again."], y, "you", 16.3, end2, True)
    words = "".join(f.body)

    # The sun has the color that the agent uses.
    none, full = "opacity:0", "opacity:1"
    purple = f.frames([(0, full), (2.1, full), (2.8, none), (10.4, none), (11.0, full), (13.3, full), (13.4, none), (18.4, none), (LONG, full)])
    blue = f.frames([(0, none), (2.1, none), (2.8, full), (end1, full), (end1 + 0.4, none), (13.3, none), (13.4, full), (end2, full), (18.8, none), (LONG, none)])
    label1 = f.frames([(0, full), (2.1, full), (2.4, none), (10.5, none), (11.0, full), (11.9, full), (12.3, none), (18.6, none), (LONG, full)])
    label2 = f.frames([(0, none), (2.4, none), (2.9, full), (end1, full), (end1 + 0.3, none), (15.3, none), (15.8, full), (end2, full), (18.7, none), (LONG, none)])
    away, over = f"transform:translateX({w - cx + r + 20}px)", "transform:none"
    leave = f"transform:translateX(-{r * 2 + 40}px)" if a["fade"] is None else f"transform:translate(-90px,-{cy + r + 20}px)"
    moon = f.frames([(0, away), (11.5, away), (12.5, over), (14.9, over), (15.8, leave), (15.81, away), (LONG, away)], "cubic-bezier(.65,0,.35,1)")
    corona = f.frames([(0, none), (12.3, none), (12.9, full), (14.7, full), (15.1, none), (LONG, none)])
    ox, oy = cx - a["moon"][0] * a["scale"], cy - a["moon"][1] * a["scale"]
    place = f'transform="translate({ox:.1f} {oy:.1f}) scale({a["scale"]})"'

    def sun(color, kind, code, name, label):
        # The same light as the eclipse, in this color. So a wrong color shines until Shade covers it.
        red, green, blue_ = (int(color[i:i + 2], 16) / 255 for i in (1, 3, 5))
        tint = "".join(f"{v * 0.5:.3f} {v * 0.6:.3f} {v * 0.2:.3f} 0 0 " for v in (red, green, blue_)) + "0 0 0 1 0"
        return (f'<filter id="t{name}" color-interpolation-filters="sRGB"><feColorMatrix values="{tint}"/></filter>'
                f'<g class="{kind}"><g mask="url(#k)"><use href="#e" {place} filter="url(#t{name})"/></g>'
                f'<circle cx="{cx}" cy="{cy}" r="{r + 4:.0f}" fill="{color}"/><circle cx="{cx}" cy="{cy}" r="{r + 4:.0f}" fill="url(#limb)"/></g>'
                f'<g class="{label}" text-anchor="middle"><text class="big" x="{cx}" y="{cy + 4}">{name}</text>'
                f'<text class="hex" x="{cx}" y="{cy + 50}">{code}</text></g>')

    if a["fade"]:
        x1, x2 = a["fade"]
        mask = f'<linearGradient id="m" gradientUnits="userSpaceOnUse" x1="{x1}" y1="0" x2="{x2}" y2="0">'
        side = "".join(f'<stop offset="{o}" stop-color="#fff" stop-opacity="{s}"/>' for o, s in ((0, 0), (0.5, 0.28), (1, 1)))
    else:
        mask = f'<linearGradient id="m" gradientUnits="userSpaceOnUse" x1="0" y1="{cy + r - 20:.0f}" x2="0" y2="{cy + r + 260:.0f}">'
        side = '<stop offset="0" stop-color="#fff"/><stop offset=".45" stop-color="#fff" stop-opacity=".34"/><stop offset="1" stop-color="#fff" stop-opacity="0"/>'
    size = a["size"]
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="On Monday you tell your agent: use blue buttons, not purple. Shade asks to keep it as a rule. On Thursday, in a new chat, the agent writes purple. Shade stops it, and the agent writes blue.">
<style>
@font-face{{font-family:G;src:url(data:font/woff2;base64,{sans}) format("woff2");font-weight:100 900}}
@font-face{{font-family:M;src:url(data:font/woff2;base64,{mono}) format("woff2");font-weight:100 900}}
text{{font-family:G,system-ui,sans-serif;font-size:{size}px;fill:#f4efe6}}
.dim{{fill:#b3aca9}}.you{{font-weight:600}}.shade{{fill:#ff93a3}}.code,.hex{{font-family:M,ui-monospace,monospace}}.code{{font-size:{size}px}}
.big{{font-size:60px;font-weight:650;letter-spacing:-1.5px}}.hex{{font-size:26px;fill-opacity:.86}}
.cut{{transform-box:fill-box;transform-origin:left}}
{"".join(f.css)}
@media (prefers-reduced-motion:reduce){{*{{animation:none!important}}text,g[class]{{opacity:0}}.still,.end,.end *{{opacity:1!important}}}}
</style>
<defs>
<clipPath id="f"><rect width="{w}" height="{h}" rx="20"/></clipPath>
<clipPath id="c"><circle cx="{cx}" cy="{cy}" r="{r}"/></clipPath>
<radialGradient id="limb"><stop offset="0" stop-color="#fff" stop-opacity=".1"/><stop offset=".8" stop-color="#fff" stop-opacity="0"/><stop offset="1" stop-color="#fff" stop-opacity=".12"/></radialGradient>
{mask}{side}</linearGradient><mask id="k" maskUnits="userSpaceOnUse" x="0" y="0" width="{w}" height="{h}"><rect width="{w}" height="{h}" fill="url(#m)"/></mask>
<image id="e" width="{a["scene"][0]}" height="{a["scene"][1]}" href="data:image/jpeg;base64,{picture}"/>
</defs>
<g clip-path="url(#f)">
<rect width="{w}" height="{h}" fill="#0b0710"/>
{sun(PURPLE, purple, PURPLE, "Purple", label1)}
{sun(BLUE, blue + " end", BLUE, "Blue", label2 + " end")}
<g class="{corona}"><g mask="url(#k)"><use href="#e" {place}/></g></g>
<g class="{moon}"><g clip-path="url(#c)"><use href="#e" {place}/></g></g>
{words}
</g>
</svg>
'''


def main():
    wide, tall, sans, mono = (base64.b64encode(Path(p).read_bytes()).decode() for p in sys.argv[1:5])
    with tempfile.TemporaryDirectory() as folder:
        lines = list(story(Path(folder).resolve()))
    (ROOT / "assets").mkdir(exist_ok=True)
    for name, layout in LAYOUTS.items():
        text = draw(layout, lines, wide if layout["fade"] else tall, sans, mono)
        (ROOT / "assets" / name).write_text(text)
        print(name, len(text) // 1024, "KB")


if __name__ == "__main__":
    main()
