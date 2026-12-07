#!/usr/bin/env python3
"""Generate the app's Liquid Glass SVG icons and raster PNGs from palette tokens.

    python3 scripts/make-icons.py              write SVGs + render all PNGs via Playwright
    python3 scripts/make-icons.py --svg-only   write the SVG sources only (no browser)

The mark ("Prismatic Pavilion") is built directly from `web/src/shared/palette.css`:
`--neutral-1` and `--neutral-*-light` for the dark/light grounds, and
`--dining-9` -> `--kitchen-9` -> `--career-9` for the prismatic glass dispersion
(plus `--kitchen-9-light` / `--career-*-light` for high-contrast light-mode glass).

`server/tests/test_merged.py` calls `render_svgs()` and checks that the checked-in
SVGs match what `palette.css` produces, so changing a section accent fails the
suite until the icons are rebuilt.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PALETTE = os.path.join(ROOT, "web", "src", "shared", "palette.css")
OUT = os.path.join(ROOT, "web", "public")
RENDERER = os.path.join(ROOT, "web", "scripts", "render-icons.mjs")

# Launch images for the installed iPhone app (DESIGN.md §7). One per screen size,
# portrait, as (CSS width, CSS height, pixel ratio): iPhone 17 Pro Max, 15/16 Pro Max,
# 12/13 Pro Max and 14 Plus, 17 Air, 16/17 Pro and 17, 14 Pro to 16, 12 to 14,
# X to 13 mini, and SE.
LAUNCH_SCREENS = [
    (440, 956, 3), (430, 932, 3), (428, 926, 3), (420, 912, 3), (402, 874, 3),
    (393, 852, 3), (390, 844, 3), (375, 812, 3), (375, 667, 2),
]


def launch_name(w: int, h: int, dpr: int) -> str:
    return "launch-{}x{}.png".format(w * dpr, h * dpr)


def token(name: str, palette_text: str | None = None) -> str:
    """One palette step's literal hex value, read from `palette.css`."""
    text = palette_text if palette_text is not None else open(PALETTE, encoding="utf-8").read()
    match = re.search(r"--{}:\s*(#[0-9A-Fa-f]{{6}})\s*;".format(re.escape(name)), text)
    if not match:
        raise SystemExit(
            "no --{} with a literal value in {} — this reads the token "
            "directly, so a moved token has to be read from its new home".format(name, PALETTE))
    return match.group(1)


def palette_colors() -> dict[str, str]:
    """The palette tokens the icon mark uses."""
    text = open(PALETTE, encoding="utf-8").read()
    names = (
        "neutral-1",
        "neutral-2-light",
        "neutral-4-light",
        "dining-9",
        "kitchen-9",
        "career-9",
        "kitchen-9-light",
        "career-9-light",
        "career-10-light",
    )
    return {name: token(name, text) for name in names}


def _hex_rgba(hex_color: str, alpha: float) -> str:
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r},{g},{b},{alpha:.2f})"


def _defs_and_body(theme: str, colors: dict[str, str], uid: str, scale: float = 1.0) -> tuple[str, str]:
    """Return (<defs> inner XML, icon layer <g> XML) for `theme` ('dark' | 'light')."""
    dark = theme == "dark"
    bg_top = colors["neutral-1"] if dark else colors["neutral-2-light"]
    bg_bot = colors["neutral-1"] if dark else colors["neutral-4-light"]

    rose = colors["dining-9"]
    violet = colors["kitchen-9"]
    sky = colors["career-9"]

    outer_a = "rgba(255,255,255,0.18)" if dark else _hex_rgba(colors["career-9-light"], 0.86)
    outer_b = "rgba(255,255,255,0.06)" if dark else _hex_rgba(colors["career-10-light"], 0.94)
    inner_a = "rgba(255,255,255,0.28)" if dark else _hex_rgba(colors["kitchen-9-light"], 0.86)
    inner_b = "rgba(255,255,255,0.09)" if dark else _hex_rgba(colors["career-9-light"], 0.92)

    rim_a = "rgba(255,255,255,0.80)" if dark else "rgba(255,255,255,0.92)"
    rim_b = "rgba(196,178,255,0.34)" if dark else "rgba(255,255,255,0.34)"
    rim_c = "rgba(120,185,255,0.58)" if dark else "rgba(218,228,255,0.70)"

    drop_color = "#04060A" if dark else "#222B45"
    drop_opacity = "0.56" if dark else "0.26"
    amb_color = violet if dark else colors["kitchen-9-light"]
    amb_opacity = "0.24" if dark else "0.20"

    door_0 = rose if dark else "#FFFFFF"
    door_1 = violet if dark else "#DCE4FF"
    door_2 = sky

    defs = f"""    <linearGradient id="{uid}-bg" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="{bg_top}" />
      <stop offset="100%" stop-color="{bg_bot}" />
    </linearGradient>
    <radialGradient id="{uid}-amb" cx="50%" cy="52%" r="56%">
      <stop offset="0%" stop-color="{amb_color}" stop-opacity="{amb_opacity}" />
      <stop offset="100%" stop-color="{bg_bot}" stop-opacity="0" />
    </radialGradient>
    <linearGradient id="{uid}-prism" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="{rose}" />
      <stop offset="50%" stop-color="{violet}" />
      <stop offset="100%" stop-color="{sky}" />
    </linearGradient>
    <linearGradient id="{uid}-outer" x1="15%" y1="8%" x2="85%" y2="95%">
      <stop offset="0%" stop-color="{outer_a}" />
      <stop offset="100%" stop-color="{outer_b}" />
    </linearGradient>
    <linearGradient id="{uid}-inner" x1="18%" y1="0%" x2="82%" y2="100%">
      <stop offset="0%" stop-color="{inner_a}" />
      <stop offset="100%" stop-color="{inner_b}" />
    </linearGradient>
    <linearGradient id="{uid}-rim" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="{rim_a}" />
      <stop offset="50%" stop-color="{rim_b}" />
      <stop offset="100%" stop-color="{rim_c}" />
    </linearGradient>
    <linearGradient id="{uid}-door" x1="20%" y1="0%" x2="80%" y2="100%">
      <stop offset="0%" stop-color="{door_0}" stop-opacity="0.95" />
      <stop offset="52%" stop-color="{door_1}" stop-opacity="0.91" />
      <stop offset="100%" stop-color="{door_2}" stop-opacity="0.93" />
    </linearGradient>
    <filter id="{uid}-glow" x="-30%" y="-30%" width="160%" height="160%">
      <feGaussianBlur stdDeviation="10" />
    </filter>
    <filter id="{uid}-drop" x="-25%" y="-25%" width="150%" height="150%">
      <feDropShadow dx="0" dy="9" stdDeviation="9" flood-color="{drop_color}" flood-opacity="{drop_opacity}" />
    </filter>"""

    transform = ""
    if abs(scale - 1.0) > 1e-6:
        offset = 128.0 * (1.0 - scale)
        transform = f' transform="translate({offset:.2f} {offset:.2f}) scale({scale:.4f})"'

    aura_op = "0.45" if dark else "0.36"
    edge_op = "0.78" if dark else "0.72"
    body = f"""  <rect width="256" height="256" fill="url(#{uid}-bg)" />
  <g{transform}>
    <circle cx="128" cy="134" r="100" fill="url(#{uid}-amb)" />
    <path d="M56 178 V116 C56 106 60 98 68 92 L114 55 C122 48 134 48 142 55 L188 92 C196 98 200 106 200 116 V178 C200 194 188 206 172 206 H84 C68 206 56 194 56 178 Z"
      fill="none" stroke="url(#{uid}-prism)" stroke-width="7" opacity="{aura_op}" filter="url(#{uid}-glow)" />
    <g filter="url(#{uid}-drop)">
      <path d="M52 182 V114 C52 103 57 95 65 89 L113 51 C122 44 134 44 143 51 L191 89 C199 95 204 103 204 114 V182 C204 197 192 209 177 209 H79 C64 209 52 197 52 182 Z"
        fill="url(#{uid}-outer)" stroke="url(#{uid}-rim)" stroke-width="2.6" />
    </g>
    <path d="M56 138 V114 C56 105 60 97 68 91 L114 54 C122 47 134 47 142 54 L188 91 C196 97 200 105 200 114 V138"
      fill="none" stroke="url(#{uid}-prism)" stroke-width="2" opacity="{edge_op}" />
    <g filter="url(#{uid}-drop)">
      <path d="M84 189 V135 C84 128 87 122 93 117 L119 96 C124 92 132 92 137 96 L163 117 C169 122 172 128 172 135 V189 C172 200 163 208 152 208 H104 C93 208 84 200 84 189 Z"
        fill="url(#{uid}-inner)" stroke="url(#{uid}-rim)" stroke-width="2.2" />
    </g>
    <path d="M111 208 V160 C111 150.6 118.6 143 128 143 C137.4 143 145 150.6 145 160 V208 Z"
      fill="url(#{uid}-door)" />
    <path d="M114 190 V160 C114 152.3 120.3 146 128 146" fill="none" stroke="rgba(255,255,255,0.68)" stroke-width="2" stroke-linecap="round" />
  </g>"""
    return defs, body


def render_svg(theme: str, colors: dict[str, str] | None = None, scale: float = 1.0) -> str:
    """Single-theme SVG icon (`dark` or `light`) built from `palette.css`."""
    c = colors or palette_colors()
    defs, body = _defs_and_body(theme, c, f"b1-{theme}", scale=scale)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256">\n'
        "  <defs>\n"
        f"{defs}\n"
        "  </defs>\n"
        f"{body}\n"
        "</svg>\n"
    )


def render_adaptive_favicon_svg(colors: dict[str, str] | None = None) -> str:
    """Adaptive SVG favicon: switches between dark and light via `prefers-color-scheme`."""
    c = colors or palette_colors()
    d_defs, d_body = _defs_and_body("dark", c, "fav-dark", scale=1.12)
    l_defs, l_body = _defs_and_body("light", c, "fav-light", scale=1.12)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256">\n'
        "  <style>\n"
        "    .fav-light { display: none; }\n"
        "    @media (prefers-color-scheme: light) {\n"
        "      .fav-dark { display: none; }\n"
        "      .fav-light { display: inline; }\n"
        "    }\n"
        "  </style>\n"
        "  <defs>\n"
        f"{d_defs}\n"
        f"{l_defs}\n"
        "  </defs>\n"
        '  <g class="fav-dark">\n'
        f"{d_body}\n"
        "  </g>\n"
        '  <g class="fav-light">\n'
        f"{l_body}\n"
        "  </g>\n"
        "</svg>\n"
    )


def render_svgs(write: bool = True) -> dict[str, str]:
    """Build the three SVG source files and optionally write them to `web/public/`."""
    colors = palette_colors()
    outputs = {
        "icon-dark.svg": render_svg("dark", colors),
        "icon-light.svg": render_svg("light", colors),
        "favicon.svg": render_adaptive_favicon_svg(colors),
    }
    if write:
        os.makedirs(OUT, exist_ok=True)
        for name, content in outputs.items():
            path = os.path.join(OUT, name)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(content)
            print("  {:<24} {:>6} bytes".format(name, len(content.encode("utf-8"))))
    return outputs


def render_pngs() -> None:
    """Rasterize the generated SVGs into every PWA icon and iOS launch image."""
    subprocess.run(["node", RENDERER], cwd=os.path.join(ROOT, "web"), check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Regenerate SuperApp SVG and PNG icons.")
    parser.add_argument("--svg-only", action="store_true", help="Write SVG sources without running Playwright.")
    args = parser.parse_args()

    render_svgs(write=True)
    if not args.svg_only:
        render_pngs()


if __name__ == "__main__":
    main()
