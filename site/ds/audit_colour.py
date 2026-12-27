#!/usr/bin/env python3
"""Measure the 60/30/10 split on a rendered page.

    python3 audit_colour.py page.png --paper "#F7E5C7" --ink "#064E3B" --accent "#C81B2B"

Every pixel is assigned to the nearest of the three roles, and the result is the
share of area each role actually covers. Nearest-colour assignment is used rather
than exact matching so hairlines, tints and anti-aliased type still count.

The point is to keep the split a measurement instead of a claim: run it after a
change and compare against the target of 60/30/10.
"""

import argparse
import sys

try:
    from PIL import Image
except ImportError:
    sys.exit("needs pillow: pip install pillow")


def rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("image")
    ap.add_argument("--paper", default="#F7E5C7")
    ap.add_argument("--ink", default="#064E3B")
    ap.add_argument("--accent", default="#C81B2B")
    ap.add_argument("--target", default="60/30/10")
    a = ap.parse_args()

    roles = {"ground": rgb(a.paper), "ink": rgb(a.ink), "accent": rgb(a.accent)}
    im = Image.open(a.image).convert("RGB")
    im = im.resize((max(1, im.width // 2), max(1, im.height // 2)))
    counts = {k: 0 for k in roles}
    for px in im.getdata():
        best, dist = None, None
        for name, ref in roles.items():
            d = (px[0] - ref[0]) ** 2 + (px[1] - ref[1]) ** 2 + (px[2] - ref[2]) ** 2
            if dist is None or d < dist:
                best, dist = name, d
        counts[best] += 1

    total = sum(counts.values())
    pct = {k: 100.0 * v / total for k, v in counts.items()}
    target = [float(x) for x in a.target.split("/")]
    names = ["ground", "ink", "accent"]

    print(f"{a.image}  ({im.width}x{im.height} sampled)")
    for name, want in zip(names, target):
        got = pct[name]
        delta = got - want
        flag = "" if abs(delta) <= 6 else ("  high" if delta > 0 else "  low")
        print(f"  {name:<7} {got:5.1f}%   target {want:4.1f}%   {delta:+5.1f}{flag}")
    verdict = "within tolerance" if all(abs(pct[n] - w) <= 6 for n, w in zip(names, target)) else "outside tolerance"
    print(f"  {verdict}")
    return 0 if verdict == "within tolerance" else 1


if __name__ == "__main__":
    sys.exit(main())
