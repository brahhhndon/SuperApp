#!/usr/bin/env python3
"""Subset the self-hosted Geist faces to the characters this app shows.

    .venv/bin/python scripts/subset-fonts.py

Vercel's variable Geist (web/fonts-source/, v1.7.2, OFL) carries every
script it supports: 70 kB for the text face. Lighthouse's mobile run showed it
downloading alongside the entry bundle and pushing the first paint of content
past 2 s, so the app ships a subset: Latin, Latin-1, Latin Extended A, B and
Additional (Spanish, French, Polish, Turkish, Vietnamese restaurant and place
names), punctuation, currency, arrows, maths and the symbols the interface
draws. Every OpenType feature is kept (tabular figures among them) and the
weight axis is untouched. A character outside the set falls back to the
system face, one glyph at a time.

Output goes to web/src/shared/fonts/, which tokens.css and the preload in
index.html name. Re-run after replacing a source file.
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE = os.path.join(ROOT, "web", "fonts-source")
OUT = os.path.join(ROOT, "web", "src", "shared", "fonts")

UNICODES = ",".join([
    "U+0020-007E",  # Basic Latin
    "U+00A0-024F",  # Latin-1, Latin Extended A and B
    "U+02C6-02DC",  # spacing modifiers (circumflex, tilde, ring)
    "U+1E00-1EFF",  # Latin Extended Additional (Vietnamese)
    "U+2000-206F",  # punctuation: dashes, quotes, ellipsis, thin spaces
    "U+20A0-20CF",  # currency (€, ₱, ₩, peso)
    "U+2100-214F",  # letterlike (™, №)
    "U+2190-21FF",  # arrows
    "U+2200-22FF",  # maths (−, ≈, ≤, ≥, ×)
    "U+25A0-27BF",  # shapes, dingbats (◐, ✓, ✕, ★) where the face has them
])

FACES = [("Geist-Variable.woff2", "Geist-Latin.woff2"),
         ("GeistMono-Variable.woff2", "GeistMono-Latin.woff2")]


def main():
    os.makedirs(OUT, exist_ok=True)
    tool = os.path.join(os.path.dirname(sys.executable), "pyftsubset")
    for src, dst in FACES:
        subprocess.run([tool, os.path.join(SOURCE, src), "--unicodes=" + UNICODES,
                        "--layout-features=*", "--flavor=woff2",
                        "--output-file=" + os.path.join(OUT, dst)], check=True)
        before = os.path.getsize(os.path.join(SOURCE, src))
        after = os.path.getsize(os.path.join(OUT, dst))
        print("{:<26} {:>6} -> {:>6} bytes".format(dst, before, after))


if __name__ == "__main__":
    main()
