"""Show the context of the remaining off-palette colours."""

from __future__ import annotations

import re
from pathlib import Path

CSS = Path(__file__).resolve().parent.parent / "static" / "css" / "style.css"
TARGETS = [
    "#35e0b4", "#5be2c4", "#5cf0b6", "#86f0c8", "#a8b8ff",
    "#374151", "#93f3ce", "#55e9bd", "#9df5d4", "#8ea1ff",
]


def main() -> None:
    lines = CSS.read_text(encoding="utf-8").split("\n")
    for index, line in enumerate(lines, start=1):
        for target in TARGETS:
            if target in line.lower():
                start = max(0, index - 4)
                end = min(len(lines), index + 2)
                print(f"--- {target} at line {index} ---")
                for number in range(start, end):
                    print(f"  {number}: {lines[number - 1]}")
                print()


if __name__ == "__main__":
    main()
