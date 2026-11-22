"""Map the last off-palette colours onto the black-and-gold design system.

The main re-skin handled the bulk of the palette; this pass fixes the few
hand-written gradients and accents that still used teal or blue.
"""

from __future__ import annotations

from pathlib import Path

CSS = Path(__file__).resolve().parent.parent / "static" / "css" / "style.css"

REPLACEMENTS = {
    # Primary button gradient: gold -> deep gold -> pale gold.
    "linear-gradient(135deg, var(--accent) 0%, #35e0b4 55%, #5be2c4 100%)":
        "linear-gradient(135deg, var(--accent) 0%, #b8942c 55%, #f5d76e 100%)",
    # Hero heading gradient.
    "linear-gradient(120deg, #5cf0b6 0%, #d4af37 100%)":
        "linear-gradient(120deg, #f5d76e 0%, #d4af37 100%)",
    # Active workspace tab.
    "linear-gradient(135deg, var(--accent), #55e9bd)":
        "linear-gradient(135deg, var(--accent), #f5d76e)",
    # Text accents on gold-tinted chips.
    "color: #86f0c8;": "color: #f5d76e;",
    "color: #93f3ce;": "color: #f5d76e;",
    "color: #9df5d4;": "color: #f5f0e3;",
    "color: #a8b8ff;": "color: #f5d76e;",
    # Neutral surfaces.
    "background: #374151;": "background: #2c2c2c;",
    # Tree legend dot for folders.
    ".legend-dot.folder { background: #8ea1ff; }":
        ".legend-dot.folder { background: #d4af37; }",
}


def main() -> None:
    css = CSS.read_text(encoding="utf-8")
    applied = 0
    for old, new in REPLACEMENTS.items():
        if old in css:
            css = css.replace(old, new)
            applied += 1
        else:
            print(f"  not found: {old}")
    CSS.write_text(css, encoding="utf-8")
    print(f"Applied {applied} replacements.")


if __name__ == "__main__":
    main()
