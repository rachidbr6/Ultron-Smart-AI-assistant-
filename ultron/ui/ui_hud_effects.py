"""Premium HUD canvas effects for the ULTRON desktop UI."""

from __future__ import annotations

import math

import customtkinter as ctk


def draw_background_depth(canvas, *, palette: dict) -> None:
    """Draw subtle glow, scanlines, and HUD depth behind the main stage."""

    canvas.delete("all")
    # Handle canvas width/height which may include unit suffixes like '10c'
    width_val = canvas["width"] or canvas.winfo_width() or 1400
    height_val = canvas["height"] or canvas.winfo_height() or 760
    
    # Strip non-numeric suffixes (e.g., '10c' -> 10)
    if isinstance(width_val, str):
        width_val = ''.join(c for c in width_val if c.isdigit() or c == '.')
        width = int(float(width_val)) if width_val else 1400
    else:
        width = int(width_val)
        
    if isinstance(height_val, str):
        height_val = ''.join(c for c in height_val if c.isdigit() or c == '.')
        height = int(float(height_val)) if height_val else 760
    else:
        height = int(height_val)
    bg = palette["bg"]
    accent = palette["cyan"]
    line = palette["line"]
    soft = palette["line_soft"]

    canvas.create_rectangle(0, 0, width, height, fill=bg, outline="")
    cx = int(width * 0.60)
    cy = int(height * 0.31)
    for radius, color in [(360, "#12051a"), (300, "#170621"), (240, "#1f092c"), (180, "#150a1c")]:
        canvas.create_oval(cx - radius, cy - radius, cx + radius, cy + radius, outline=color, width=1)
    for y in range(14, height, 28):
        canvas.create_line(0, y, width, y, fill="#12051a", width=1)
    for y in range(0, height, 5):
        canvas.create_line(0, y, width, y, fill="#100615", width=1)
    for index in range(36):
        x = (index * 137) % max(width, 1)
        y = (index * 89) % max(height, 1)
        canvas.create_rectangle(x, y, x + 1, y + 1, fill=soft if index % 4 == 0 else line, outline="")
    for side in range(5):
        alpha_color = ["#0E0612", "#0f0614", "#110717", "#14071b", "#16071e"][side]
        canvas.create_rectangle(side, side, width - side, side + 1, fill=alpha_color, outline="")
        canvas.create_rectangle(side, height - side - 2, width - side, height - side - 1, fill=alpha_color, outline="")
    canvas.create_line(width * 0.18, height * 0.04, width * 0.82, height * 0.04, fill=line, width=1)
    canvas.create_line(width * 0.22, height * 0.78, width * 0.78, height * 0.78, fill=line, width=1)
    canvas.create_line(width * 0.42, height * 0.04, width * 0.58, height * 0.04, fill=accent, width=1)


def add_terminal_corners(parent, *, accent: str) -> None:
    """Place compact HUD corner accents on a terminal frame."""

    for x, y, sx, sy in [(0, 0, 1, 1), (1, 0, -1, 1), (0, 1, 1, -1), (1, 1, -1, -1)]:
        corner = ctk.CTkFrame(parent, fg_color="transparent", width=24, height=16)
        corner.place(relx=x, rely=y, x=0 if sx > 0 else -24, y=0 if sy > 0 else -16)
        ctk.CTkFrame(corner, fg_color=accent, width=20, height=2).place(x=0 if sx > 0 else 4, y=0 if sy > 0 else 14)
        ctk.CTkFrame(corner, fg_color=accent, width=2, height=14).place(x=0 if sx > 0 else 22, y=0 if sy > 0 else 2)


def draw_active_sidebar_icon(canvas, *, palette: dict) -> None:
    """Draw the active sidebar reactor icon with a restrained outer glow."""

    accent = palette["cyan"]
    glow = palette["cyan_soft"]
    panel = palette["surface"]
    canvas.delete("all")
    canvas.create_rectangle(2, 2, 58, 58, outline="#42165c", width=3)
    canvas.create_rectangle(6, 6, 54, 54, fill=panel, outline=accent, width=1)
    canvas.create_oval(16, 16, 44, 44, outline="#530f7a", width=5)
    canvas.create_oval(18, 18, 42, 42, outline=accent, width=3)
    canvas.create_oval(25, 25, 35, 35, outline=glow, width=1)


def draw_sidebar_icon(canvas, icon: str, *, palette: dict, clear: bool = True, small: bool = False) -> None:
    """Draw compact line icons matching the reference HUD sidebar.

    Coordinates are authored for a 46x46 canvas; `small` scales them down
    for the tighter 32x32 icons used in the labeled sidebar rows.
    """

    accent = palette["cyan"]
    if clear:
        canvas.delete("all")

    scale = (32 / 46) if small else 1.0

    def pt(x: float, y: float) -> tuple[float, float]:
        return (x * scale, y * scale)

    def line(*coords: float, width: float = 1) -> None:
        canvas.create_line(*[c * scale for c in coords], fill=accent, width=max(1, round(width * scale)))

    if icon == "core":
        canvas.create_oval(*pt(15, 15), *pt(31, 31), outline=accent, width=max(1, round(2 * scale)))
        canvas.create_oval(*pt(20, 20), *pt(26, 26), outline=palette["cyan_soft"], width=1)
    elif icon == "pulse":
        line(7, 24, 17, 24, 21, 13, 26, 33, 30, 24, 39, 24, width=2)
    elif icon == "cube":
        canvas.create_polygon(
            *pt(23, 8), *pt(35, 15), *pt(35, 30), *pt(23, 38), *pt(11, 30), *pt(11, 15), outline=accent, fill="", width=1
        )
        line(23, 8, 23, 23)
        line(35, 15, 23, 23, 11, 15)
        line(23, 23, 23, 38)
    elif icon == "nodes":
        for coords in [(23, 13, 13, 31), (23, 13, 33, 31), (15, 34, 31, 34)]:
            line(*coords)
        radius = max(1.5, 3 * scale)
        for x, y in [(23, 9), (11, 34), (35, 34)]:
            cx, cy = pt(x, y)
            canvas.create_oval(cx - radius, cy - radius, cx + radius, cy + radius, outline=accent, width=1)
    elif icon == "news":
        canvas.create_rectangle(*pt(10, 12), *pt(36, 34), outline=accent, width=max(1, round(2 * scale)))
        canvas.create_rectangle(*pt(14, 16), *pt(22, 23), outline=palette["cyan_soft"], width=1)
        line(25, 17, 32, 17)
        line(25, 21, 32, 21)
        line(14, 27, 32, 27)
        line(14, 30, 28, 30)
    elif icon == "shield":
        canvas.create_polygon(
            *pt(23, 8), *pt(34, 14), *pt(32, 29), *pt(23, 38), *pt(14, 29), *pt(12, 14), outline=accent, fill="", width=max(1, round(2 * scale))
        )
        line(23, 13, 23, 33)
    else:
        canvas.create_oval(*pt(17, 17), *pt(29, 29), outline=accent, width=max(1, round(2 * scale)))
        for angle in range(0, 360, 45):
            x1 = 23 + 8 * math.cos(math.radians(angle))
            y1 = 23 + 8 * math.sin(math.radians(angle))
            x2 = 23 + 15 * math.cos(math.radians(angle))
            y2 = 23 + 15 * math.sin(math.radians(angle))
            line(x1, y1, x2, y2, width=2)


def draw_sidebar_nav_icon(canvas, icon: str, *, palette: dict, active: bool = False, hover: bool = False) -> None:
    """Draw one clickable sidebar navigation icon."""

    canvas.delete("all")
    if active or hover:
        outer = palette["cyan_soft"] if hover else "#42165c"
        inner = palette["cyan_hot"] if hover else palette["cyan"]
        canvas.create_rectangle(2, 2, int(canvas["width"]) - 2, int(canvas["height"]) - 2, outline=outer, width=3)
        canvas.create_rectangle(6, 6, int(canvas["width"]) - 6, int(canvas["height"]) - 6, fill=palette["surface"], outline=inner, width=1)
    if icon == "core":
        accent = palette["cyan"]
        offset = 7 if active else 0
        canvas.create_oval(13 + offset, 13 + offset, 33 + offset, 33 + offset, outline=accent, width=2)
        canvas.create_oval(19 + offset, 19 + offset, 27 + offset, 27 + offset, outline=palette["cyan_soft"], width=1)
        return
    draw_sidebar_icon(canvas, icon, palette=palette, clear=False)


def draw_sidebar_dots(canvas, phase: float, *, palette: dict) -> None:
    """Draw a subtle pulsing dot matrix in the lower sidebar."""

    accent = palette["cyan"]
    glow = palette["cyan_soft"]
    canvas.delete("all")
    for row in range(3):
        for col in range(3):
            pulse = (math.sin(phase + row * 0.6 + col * 0.4) + 1) / 2
            color = glow if pulse > 0.72 else accent
            size = 2 + pulse
            x = 10 + col * 13
            y = 12 + row * 13
            canvas.create_oval(x - size, y - size, x + size, y + size, fill=color, outline="")


def draw_mini_orb(canvas, size: int, *, palette: dict, phase: float = 0.0) -> None:
    """Draw a small animated reactor/radar detail."""

    canvas.delete("all")
    center = size // 2
    accent = palette["cyan"]
    glow = palette["cyan_soft"]
    line = palette["line"]
    pulse = 2 * math.sin(phase)
    canvas.create_oval(3, 3, size - 3, size - 3, outline=line, width=1)
    canvas.create_oval(8, 8, size - 8, size - 8, outline="#33064d", width=1)
    canvas.create_oval(center - 8 - pulse, center - 8 - pulse, center + 8 + pulse, center + 8 + pulse, outline=accent, width=2)
    canvas.create_oval(center - 3, center - 3, center + 3, center + 3, fill=glow, outline="")
    for angle in [phase * 30, phase * 30 + 90, phase * 30 + 180, phase * 30 + 270]:
        x1 = center + (center - 9) * math.cos(math.radians(angle))
        y1 = center + (center - 9) * math.sin(math.radians(angle))
        x2 = center + (center - 2) * math.cos(math.radians(angle))
        y2 = center + (center - 2) * math.sin(math.radians(angle))
        canvas.create_line(x1, y1, x2, y2, fill=accent, width=1)


def _bands_at(bands, count: int) -> list[float] | None:
    """Resample live spectrum bands to ``count`` bars (mirrored from the center)."""

    if not bands:
        return None
    values = list(bands)
    half = (count + 1) // 2
    sampled = []
    for i in range(half):
        pos = i / max(half - 1, 1) * (len(values) - 1)
        lo = int(pos)
        hi = min(lo + 1, len(values) - 1)
        sampled.append(values[lo] + (values[hi] - values[lo]) * (pos - lo))
    # Low frequencies in the middle, highs toward both edges.
    left = list(reversed(sampled))
    return (left + sampled[1:] if count % 2 else left + sampled)[:count]


def draw_equalizer(canvas, phase: float, *, palette: dict, activity: float = 1.0, bands=None) -> None:
    """Draw a natural audio spectrum with controlled glow.

    With live ``bands`` the bars show the real microphone spectrum; otherwise
    they fall back to a gentle idle animation scaled by ``activity``.
    """

    canvas.delete("all")
    accent = palette["cyan"]
    glow = palette["cyan_soft"]
    hot = palette.get("magenta", glow)
    live = _bands_at(bands, 18) if bands is not None and max(bands, default=0.0) > 0.02 else None
    for index in range(18):
        center_weight = 1 - min(abs(index - 9) / 9, 1)
        if live is not None:
            value = 4 + int(live[index] * 56)
        else:
            wave = math.sin(phase + index * 0.72)
            secondary = math.sin(phase * 1.7 + index * 0.31)
            value = 6 + int((center_weight * 36 + (wave + 1) * 8 + (secondary + 1) * 4) * activity)
        value = min(value, 62)
        x = 8 + index * 10
        color = hot if value > 44 else glow if center_weight > 0.75 or value > 28 else accent
        canvas.create_rectangle(x - 1, 64 - value - 2, x + 4, 64, fill=palette.get("blue", "#2B0A4A"), outline="")
        canvas.create_rectangle(x, 64 - value, x + 3, 64, fill=color, outline="")
        canvas.create_rectangle(x, 64 - value - 4, x + 3, 64 - value - 3, fill=palette.get("cyan_hot", glow), outline="")


def draw_waveform(canvas, phase: float, *, palette: dict, activity: float = 1.0, bands=None) -> None:
    """Draw the bottom telemetry waveform with grid and glow."""

    canvas.delete("all")
    width = int(canvas["width"])
    height = int(canvas["height"])
    for x in range(16, width, 24):
        canvas.create_line(x, 5, x, height - 5, fill="#250b34", width=1)
    for y in range(12, height, 12):
        canvas.create_line(5, y, width - 5, y, fill="#250b34", width=1)
    points = []
    baseline = height // 2
    for index in range(36):
        x = 8 + index * ((width - 16) / 35)
        carrier = math.sin(phase * 1.4 + index * 0.8)
        detail = math.sin(phase * 2.2 + index * 1.9)
        envelope = 0.45 + 0.55 * math.sin(phase * 0.6 + index * 0.16) ** 2
        if bands:
            band = bands[min(len(bands) - 1, int(index / 36 * len(bands)))]
            envelope = 0.25 + 1.6 * band
        y = baseline + (carrier * 7 + detail * 3) * envelope * activity
        points.extend([x, y])
    canvas.create_line(points, fill="#440767", width=4, smooth=True)
    canvas.create_line(points, fill=palette["cyan"], width=1, smooth=True)
    for index in range(0, len(points), 8):
        canvas.create_oval(points[index] - 1, points[index + 1] - 1, points[index] + 1, points[index + 1] + 1, fill=palette["cyan"], outline="")
