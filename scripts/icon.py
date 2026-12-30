"""Draw the Shade icon in code: python3 scripts/icon.py. On a Mac it writes shade/web/Shade.icns and icon.png."""

import math
import struct
import subprocess
import tempfile
import zlib
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "shade" / "web"
N, R, BEAD = 1024, 250, -0.8


def edge(d):
    return max(0.0, min(1.0, 0.5 - d))


def pixel(x, y, bx, by):
    # A rounded square with the usual margin of a Mac icon.
    qx, qy = max(abs(x) - 412 + 186, 0), max(abs(y) - 412 + 186, 0)
    alpha = edge(math.hypot(qx, qy) - 186)
    if not alpha:
        return b"\0\0\0\0"
    s = math.hypot(x, y)
    d, b = max(0.0, s - R), math.hypot(x - bx, y - by)
    out = 1 - edge(s - R)
    near, far, rim = math.exp(-d / 42), math.exp(-d / 150), math.exp(-d / 12)
    halo, spot = math.exp(-b / 58) * out, math.exp(-((b / 24) ** 2))
    line = max(0.0, 1 - abs(s - R) / 5)
    base = (10, 6, 16)
    light = ((92, 34, 54), (215, 112, 82), (90, 84, 74), (150, 118, 92))
    color = [min(255, base[i] + out * (far * light[0][i] + near * light[1][i] + rim * light[2][i]) + halo * light[3][i]
                 + (line * 200 + spot * 255) * (1, 0.96, 0.9)[i]) for i in range(3)]
    return bytes((*map(int, color), int(alpha * 255)))


def draw():
    bx, by, half = math.cos(BEAD) * R, math.sin(BEAD) * R, (N - 1) / 2
    rows = b"".join(b"\0" + b"".join(pixel(x - half, y - half, bx, by) for x in range(N)) for y in range(N))

    def part(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    return (b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", N, N, 8, 6, 0, 0, 0))
            + part(b"IDAT", zlib.compress(rows, 9)) + part(b"IEND", b""))


def main():
    with tempfile.TemporaryDirectory() as folder:
        full, icons = Path(folder) / "full.png", Path(folder) / "Shade.iconset"
        full.write_bytes(draw())
        icons.mkdir()

        def size(n, out):
            subprocess.run(["sips", "-z", str(n), str(n), str(full), "--out", str(out)], check=True, capture_output=True)

        for n in (16, 32, 128, 256, 512):
            size(n, icons / f"icon_{n}x{n}.png")
            size(n * 2, icons / f"icon_{n}x{n}@2x.png")
        subprocess.run(["iconutil", "-c", "icns", str(icons), "-o", str(WEB / "Shade.icns")], check=True)
        size(256, WEB / "icon.png")


if __name__ == "__main__":
    main()
