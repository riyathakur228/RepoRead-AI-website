"""Re-skin the RepoRead AI stylesheet to the mandated black-and-gold identity.

Run once from the project root:
    .venv\\Scripts\\python.exe tools/reskin_gold.py

The previous build used a navy/green palette. This script maps every hard
coded surface, border and accent colour onto the black-and-gold design
system from the project brief, then rewrites the :root design tokens.
"""

from __future__ import annotations

import re
from pathlib import Path

CSS_PATH = Path(__file__).resolve().parent.parent / "static" / "css" / "style.css"

# --- surfaces ---------------------------------------------------------------
SURFACE_MAP = {
    "rgba(10, 15, 25,": "rgba(20, 20, 20,",
    "rgba(11, 17, 28,": "rgba(20, 20, 20,",
    "rgba(12, 12, 20,": "rgba(15, 15, 15,",
    "rgba(14, 21, 34,": "rgba(28, 28, 28,",
    "rgba(18, 27, 44,": "rgba(28, 28, 28,",
    "rgba(7, 10, 17,": "rgba(9, 9, 9,",
    "rgba(8, 12, 20,": "rgba(10, 10, 10,",
    "rgba(9, 14, 23,": "rgba(12, 12, 12,",
    "rgba(6, 9, 15,": "rgba(9, 9, 9,",
    "rgba(40, 20, 28,": "rgba(48, 20, 20,",
}

# --- accents ---------------------------------------------------------------
ACCENT_MAP = {
    "rgba(61, 220, 151,": "rgba(212, 175, 55,",
    "rgba(109, 141, 255,": "rgba(245, 215, 110,",
    "rgba(99, 199, 255,": "rgba(168, 137, 50,",
    "rgba(247, 185, 85,": "rgba(224, 160, 48,",
    "rgba(255, 107, 129,": "rgba(217, 83, 79,",
}

HEX_MAP = {
    "#070a11": "#090909",
    "#080c14": "#0d0d0d",
    "#060912": "#0a0a0a",
    "#0a0f19": "#141414",
    "#0e1522": "#1c1c1c",
    "#111c2d": "#1c1c1c",
    "#121b2c": "#242424",
    "#162135": "#2c2c2c",
    "#0d1524": "#181818",
    "#3ddc97": "#d4af37",
    "#24c483": "#a88932",
    "#6d8dff": "#d4af37",
    "#aab9ff": "#e9cf9d",
    "#dbe6f4": "#f5f5f5",
    "#e8eefb": "#f5f5f5",
    "#c2cee2": "#d9d3c1",
    "#93a2ba": "#a5a5a5",
    "#6b7a91": "#8a8375",
    "#58667d": "#8a8375",
    "#f7b955": "#e0a030",
    "#ffd591": "#f5d76e",
    "#63c7ff": "#d4af37",
    "#ff6b81": "#d9534f",
    "#ffb0bc": "#e3a5a2",
    "#04130c": "#191408",
    "#062217": "#221b0a",
    "#03150d": "#1c1808",
    "#d8f7e9": "#f5f0e3",
    "#e9cf9d": "#f5d76e",
}

# Alphas that are used for borders rather than flat overlays: these become
# gold-tinted so the whole interface reads as black and gold.
BORDER_ALPHAS = {"0.12", "0.14", "0.16", "0.2", "0.22", "0.25", "0.26", "0.32", "0.4"}

ROOT_TOKENS = """  --bg: #090909;
  --bg-soft: #141414;
  --surface: #1c1c1c;
  --surface-2: #242424;
  --surface-3: #2c2c2c;
  --border: rgba(212, 175, 55, 0.16);
  --border-strong: rgba(212, 175, 55, 0.32);
  --text: #f5f5f5;
  --text-soft: #d9d3c1;
  --muted: #a5a5a5;
  --muted-dim: #8a8375;
  --accent: #d4af37;
  --accent-strong: #f5d76e;
  --accent-soft: rgba(212, 175, 55, 0.12);
  --accent-2: #f5d76e;
  --accent-2-soft: rgba(245, 215, 110, 0.14);
  --gold-muted: #a88932;
  --gold-muted-soft: rgba(168, 137, 50, 0.12);
  --surface-light: #f5f0e3;
  --text-on-light: #111111;
  --success: #6f9e5f;
  --success-soft: rgba(111, 158, 95, 0.14);
  --warn: #e0a030;
  --warn-soft: rgba(224, 160, 48, 0.12);
  --danger: #d9534f;
  --danger-soft: rgba(217, 83, 79, 0.12);
  --info: #f5d76e;
  --info-soft: rgba(245, 215, 110, 0.12);
"""


def remap_neutral_overlays(css: str) -> str:
    """Turn neutral slate overlays into white or gold depending on use."""
    pattern = re.compile(r"rgba\(148, 163, 184, ([0-9.]+)\)")

    def replace(match: re.Match[str]) -> str:
        alpha = match.group(1)
        if alpha in BORDER_ALPHAS:
            return f"rgba(212, 175, 55, {alpha})"
        return f"rgba(255, 255, 255, {alpha})"

    return pattern.sub(replace, css)


def reskin(css: str) -> str:
    for old, new in SURFACE_MAP.items():
        css = css.replace(old, new)
    for old, new in ACCENT_MAP.items():
        css = css.replace(old, new)
    css = remap_neutral_overlays(css)
    for old, new in HEX_MAP.items():
        css = re.sub(re.escape(old) + r"(?![0-9a-fA-F])", new, css, flags=re.IGNORECASE)

    # Replace the design token block with the black-and-gold palette.
    css = re.sub(
        r"(:root\s*\{\s*)(.*?)(\n\s*--radius-xs:)",
        lambda m: m.group(1) + ROOT_TOKENS + m.group(3),
        css,
        count=1,
        flags=re.DOTALL,
    )
    return css


def main() -> None:
    original = CSS_PATH.read_text(encoding="utf-8")
    updated = reskin(original)
    CSS_PATH.write_text(updated, encoding="utf-8")
    changed = sum(1 for a, b in zip(original.splitlines(), updated.splitlines()) if a != b)
    print(f"Reskinned {CSS_PATH} — {changed} lines changed.")


if __name__ == "__main__":
    main()
