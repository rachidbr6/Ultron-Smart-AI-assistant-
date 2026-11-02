"""Premium visual design tokens for the ULTRON desktop UI."""

from __future__ import annotations

PALETTE = {
    "bg": "#07040D",
    "bg_elevated": "#0F0919",
    "surface": "#110A1E",
    "surface_soft": "#1B1030",
    "surface_glass": "#0B0716",
    "line": "#2A1A48",
    "line_soft": "#4A2C80",
    "line_hot": "#B026FF",
    # Historical key names: "cyan*" is the primary accent family, which is
    # now the neon-purple glow.
    "cyan": "#B026FF",
    "cyan_soft": "#C77DFF",
    "cyan_hot": "#E6B8FF",
    "blue": "#5A189A",
    "magenta": "#FF3DF0",
    "indigo": "#6C5CFF",
    "amber": "#FFC857",
    "green": "#3DFFB8",
    "red": "#FF3D8B",
    "text": "#F3EAFF",
    "text_muted": "#A897CC",
    "text_faint": "#5E4E85",
    "ink": "#0B0716",
}

FONTS = {
    "display": "Orbitron",
    "ui": "Bahnschrift",
    "mono": "Cascadia Mono",
}

RADIUS = {
    "card": 8,
    "button": 8,
    "pill": 999,
}


def build_design_tokens() -> dict:
    """Return stable design tokens for tests, docs, and UI modules."""

    return {
        "name": "Neon Plasma",
        "palette": dict(PALETTE),
        "fonts": dict(FONTS),
        "radius": dict(RADIUS),
        "spacing": {"xs": 6, "sm": 10, "md": 16, "lg": 24, "xl": 34},
    }


def font(kind: str, size: int, weight: str | None = None) -> tuple:
    """Build a CustomTkinter font tuple from theme tokens."""

    family = FONTS.get(kind, FONTS["ui"])
    return (family, size, weight) if weight else (family, size)
