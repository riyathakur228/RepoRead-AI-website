"""Audit the stylesheet for colours that are outside the black-and-gold palette."""

from __future__ import annotations

import collections
import re
from pathlib import Path

CSS = Path(__file__).resolve().parent.parent / "static" / "css" / "style.css"

GOLDISH = {"#f5d76e", "#d4af37", "#a88932", "#f5d76e"}
NEUTRAL = {
    "#090909", "#0a0a0a", "#0d0d0d", "#141414", "#1c1c1c", "#242424", "#2c2c2c",
    "#111111", "#191408", "#221b0a", "#1c1808", "#f5f0e3", "#f5f5f5", "#d9d3c1",
    "#a5a5a5", "#8a8375", "#e3a5a2", "#6f9e5f", "#e0a030", "#d9534f", "#ffffff",
    "#000000", "#fff", "#000", "#eee", "#ddd", "#ccc", "#bbb", "#aaa", "#999",
}


def is_gold(hex_code: str) -> bool:
    value = hex_code.lstrip("#")
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    if len(value) < 6:
        return False
    r, g, b = int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)
    return r > 120 and g > 90 and b < 130 and (r - b) > 60


def main() -> None:
    css = CSS.read_text(encoding="utf-8")
    hexes = collections.Counter(re.findall(r"#[0-9a-fA-F]{3,8}\b", css))
    print("OFF-PALETTE HEX:")
    for hex_code, count in hexes.most_common():
        low = hex_code.lower()
        if low in NEUTRAL or is_gold(low):
            continue
        print(f"   {hex_code}  x{count}")

    print("OFF-PALETTE RGBA (green/teal/blue dominant):")
    for rgba, count in sorted(
        collections.Counter(re.findall(r"rgba?\([^)]*\)", css)).items(), key=lambda x: -x[1]
    ):
        parts = re.findall(r"[\d.]+", rgba)
        if len(parts) < 3:
            continue
        r, g, b = int(float(parts[0])), int(float(parts[1])), int(float(parts[2]))
        if g > r + 12 and g > b + 12:
            print(f"   {rgba}  x{count}")


if __name__ == "__main__":
    main()
