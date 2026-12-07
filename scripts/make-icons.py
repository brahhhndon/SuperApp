#!/usr/bin/env python3
"""Generate the app icons, so they are reproducible rather than found objects.

    python3 scripts/make-icons.py

An icon committed as a binary blob is a file nobody can change: the next size
someone needs means opening a design tool and matching a color by eye. This is
forty lines of pixel maths and no dependencies — Pillow is not installed in any
of the five virtualenvs here, and adding it to draw four squares is not a trade
worth making.

**The mark is the four sections.** Four rounded tiles, each in that section's
own accent (step 9) from `web/src/shared/palette.css`: magenta for Date Night, purple
for Recipe Box, ember for NYC Today, slate for Career. It is not decoration —
the app is four things behind one hostname, and the icon says so. The colors
are read from that file rather than restated here, so a section that changes
its accent changes its quarter of the icon.

Anti-aliasing is analytic rather than supersampled: the signed distance to a
rounded rectangle is cheap and exact, and a 512px icon is a quarter of a
million pixels, which is enough for pure Python to care.
"""

import os
import re
import struct
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
# The generated scales (web/scripts/palette.mjs). tokens.css names steps of
# them and holds no color literals of its own any more.
PALETTE = os.path.join(ROOT, "web", "src", "shared", "palette.css")
OUT = os.path.join(ROOT, "web", "public")

SECTIONS = ("dining", "kitchen", "city", "career")


def token(name):
    """One palette step's dark value, read from the stylesheet that defines it."""
    text = open(PALETTE, encoding="utf-8").read()
    match = re.search(r"--{}:\s*(#[0-9A-Fa-f]{{6}})\s*;".format(re.escape(name)), text)
    if not match:
        raise SystemExit(
            "no --{} with a literal value in {} — this reads the token "
            "directly, so a token that becomes an alias has to be read from "
            "wherever its value moved to".format(name, PALETTE))
    return match.group(1)


def accents():
    """The four section accents, read from the stylesheet that defines them.

    This used to match `--accent: #RRGGBB;` inside each section's block and take
    the section name out of the *comment* beside it. Two things then happened at
    once: the four accents moved onto `:root` as `--accent-<section>` so that
    `/today` could read all four, and the section blocks became aliases — so
    there was no hex left to find, and the icons stopped regenerating. Keying on
    the token name rather than on a comment is the version that cannot break
    that way.
    """
    return [token(s + "-9") for s in SECTIONS]


def rgb(value):
    value = value.lstrip("#")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def rounded_coverage(px, py, cx, cy, half, radius):
    """How much of this pixel is inside the rounded square. 0..1.

    The signed distance to a rounded box, turned into alpha across one pixel.
    Exact where supersampling would be approximate, and far cheaper.
    """
    dx = abs(px - cx) - (half - radius)
    dy = abs(py - cy) - (half - radius)
    dx = max(dx, 0.0)
    dy = max(dy, 0.0)
    distance = (dx * dx + dy * dy) ** 0.5 - radius
    return min(max(0.5 - distance, 0.0), 1.0)


def render(size, inset, transparent=False):
    """A square icon: four tiles on the app's own ground.

    `inset` is how far the mark sits from the edge, as a fraction. A maskable
    icon may be cropped to a circle by the platform, so its mark has to live
    well inside the safe zone; an ordinary one can breathe closer to the edge.
    """
    # The icon spans every section and has none of its own, so it sits on the
    # frame's ground: the neutral scale's step 1.
    ground = rgb(token("neutral-1"))
    colors = [rgb(c) for c in accents()]

    tile_span = size * (1 - 2 * inset)
    gap = tile_span * 0.085
    tile = (tile_span - gap) / 2
    radius = tile * 0.28
    origin = size * inset

    rows = []
    for y in range(size):
        py = y + 0.5
        row = []
        for x in range(size):
            px = x + 0.5
            r, g, b = ground
            a = 0 if transparent else 255
            for index, color in enumerate(colors):
                cx = origin + (tile / 2) + (index % 2) * (tile + gap)
                cy = origin + (tile / 2) + (index // 2) * (tile + gap)
                cover = rounded_coverage(px, py, cx, cy, tile / 2, radius)
                if cover > 0:
                    r = round(r + (color[0] - r) * cover)
                    g = round(g + (color[1] - g) * cover)
                    b = round(b + (color[2] - b) * cover)
                    a = max(a, round(255 * cover))
            row.append((r, g, b, a))
        rows.append(row)
    return rows


def write_png(path, rows):
    height = len(rows)
    width = len(rows[0])
    raw = b"".join(
        b"\x00" + bytes(channel for pixel in row for channel in pixel) for row in rows
    )

    def chunk(kind, payload):
        return (struct.pack(">I", len(payload)) + kind + payload
                + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF))

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 9))
           + chunk(b"IEND", b""))
    with open(path, "wb") as handle:
        handle.write(png)
    return len(png)


# Launch images for the installed iPhone app (DESIGN.md §7). iOS shows one
# while the app starts and reads them only at install; without them the launch
# is a white flash. One per screen size, portrait, as (CSS width, CSS height,
# pixel ratio): iPhone 17 Pro Max, 15/16 Pro Max, 12/13 Pro Max and 14 Plus,
# 17 Air, 16/17 Pro and 17, 14 Pro to 16, 12 to 14, X to 13 mini, and SE.
LAUNCH_SCREENS = [
    (440, 956, 3), (430, 932, 3), (428, 926, 3), (420, 912, 3), (402, 874, 3),
    (393, 852, 3), (390, 844, 3), (375, 812, 3), (375, 667, 2),
]


def launch_name(w, h, dpr):
    return "launch-{}x{}.png".format(w * dpr, h * dpr)


def render_launch(width, height):
    """The frame's ground with the mark centered, as the app opens.

    Dark only: the app is dark-first, and iOS has no documented way to pick a
    launch image by appearance. The mark is rendered once at its own size and
    the rest of each row is the ground, so a 1320 x 2868 image takes a moment
    rather than the minutes per-pixel coverage over the whole screen would.
    """
    ground = rgb(token("neutral-1"))
    mark = max(96, round(width * 0.22))
    tile_rows = render(mark, 0.0, False)
    left = (width - mark) // 2
    top = (height - mark) // 2
    bg = bytes(ground) + b"\xff"
    blank = b"\x00" + bg * width
    rows = []
    for y in range(height):
        if top <= y < top + mark:
            row = tile_rows[y - top]
            rows.append(b"\x00" + bg * left
                        + bytes(c for px in row for c in px)
                        + bg * (width - left - mark))
        else:
            rows.append(blank)
    return rows


def write_png_rows(path, raw_rows, width, height):
    """write_png for rows that are already PNG scanlines (filter byte first)."""
    def chunk(kind, payload):
        return (struct.pack(">I", len(payload)) + kind + payload
                + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF))

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(b"".join(raw_rows), 9))
           + chunk(b"IEND", b""))
    with open(path, "wb") as handle:
        handle.write(png)
    return len(png)


def main():
    os.makedirs(OUT, exist_ok=True)
    # `any` icons keep the ground so the mark never sits on whatever color the
    # launcher happens to use. The maskable one is cropped by the platform, so
    # its mark is pulled well inside the safe zone. apple-touch is opaque and
    # square — iOS rounds it itself, and a transparent one comes out black.
    wanted = [
        ("icon-192.png", 192, 0.16, False),
        ("icon-512.png", 512, 0.16, False),
        ("icon-maskable-512.png", 512, 0.26, False),
        ("apple-touch-icon.png", 180, 0.14, False),
        ("favicon-32.png", 32, 0.10, False),
    ]
    for name, size, inset, transparent in wanted:
        path = os.path.join(OUT, name)
        written = write_png(path, render(size, inset, transparent))
        print("  {:<24} {:>4}px  {:>6} bytes".format(name, size, written))

    launch_dir = os.path.join(OUT, "launch")
    os.makedirs(launch_dir, exist_ok=True)
    for w, h, dpr in LAUNCH_SCREENS:
        name = launch_name(w, h, dpr)
        written = write_png_rows(os.path.join(launch_dir, name),
                                 render_launch(w * dpr, h * dpr), w * dpr, h * dpr)
        print("  launch/{:<21} {:>4}x{:<4} {:>6} bytes".format(name, w * dpr, h * dpr, written))


if __name__ == "__main__":
    main()
