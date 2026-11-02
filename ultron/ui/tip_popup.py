"""AI-tip popup card shown on the dashboard while ULTRON reads a tip.

Lives inside the main window (so it moves, minimizes and hides with it).
Tk has no per-widget transparency, so fading is done by blending every
colour of the card toward the background behind it, combined with a short
slide. Timeline:

* appears (fade + slide in) as soon as ULTRON starts reading the tip,
* stays while the tip is spoken,
* a thin bar then counts down the reading time (default 6 s, configurable
  with JARVIS_TIP_POPUP_SECONDS) and the card fades out slowly,
* hovering the card pauses the countdown; the X closes it immediately.
"""

from __future__ import annotations

import os
import re
import time

import customtkinter as ctk

from ultron.ui.ui_theme import PALETTE, font

FRAME_MS = 16
FADE_IN_MS = 380
FADE_OUT_MS = 1400
SAFETY_TIMEOUT_MS = 60_000  # start the countdown even if "done speaking" never arrives

_TIP_PREFIX = re.compile(r"^\s*an ai tip,?\s*sir\s*[-:,]\s*", re.IGNORECASE)


def clean_tip_text(line: str) -> str:
    """'An AI tip, sir - caching ...' -> 'Caching ...'."""

    text = _TIP_PREFIX.sub("", (line or "").strip())
    return text[:1].upper() + text[1:] if text else ""


def blend(color: str, toward: str, amount: float) -> str:
    """Mix ``color`` toward ``toward`` by ``amount`` (0 = color, 1 = toward)."""

    amount = max(0.0, min(1.0, amount))
    a = [int(color[i : i + 2], 16) for i in (1, 3, 5)]
    b = [int(toward[i : i + 2], 16) for i in (1, 3, 5)]
    r, g, b_ = (round(x + (y - x) * amount) for x, y in zip(a, b, strict=True))
    return f"#{r:02X}{g:02X}{b_:02X}"


def ease_out(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


def popup_seconds() -> float:
    try:
        return max(1.0, float(os.getenv("JARVIS_TIP_POPUP_SECONDS", "6")))
    except ValueError:
        return 6.0


class TipPopup:
    WIDTH = 540

    def __init__(self, parent, *, background: str, y: int = 30):
        self.parent = parent
        self.background = background
        self.y = y
        self.card = None
        self._jobs: list[str] = []
        self._state = "hidden"  # hidden | in | speaking | countdown | out
        self._remaining_ms = 0.0
        self._total_ms = 0.0
        self._hovered = False
        self._colors: list[tuple] = []

    # -------------------------------------------------------------- api ---
    @property
    def visible(self) -> bool:
        return self._state != "hidden"

    @property
    def state(self) -> str:
        return self._state

    def show(self, line: str) -> None:
        text = clean_tip_text(line)
        if not text:
            return
        self._destroy_card()
        self._build(text)
        self._state = "in"
        self._animate_in(time.monotonic())
        self._later(SAFETY_TIMEOUT_MS, self.speaking_done)

    def speaking_done(self) -> None:
        if self._state not in ("in", "speaking"):
            return
        self._total_ms = self._remaining_ms = popup_seconds() * 1000
        self._state = "countdown"
        self._last_tick = time.monotonic()
        self._tick_countdown()

    def dismiss(self) -> None:
        if self._state in ("hidden", "out"):
            return
        self._state = "out"
        self._animate_out(time.monotonic())

    def close_now(self) -> None:
        self._destroy_card()

    # ----------------------------------------------------------- layout ---
    def _build(self, text: str) -> None:
        P = PALETTE
        card = ctk.CTkFrame(
            self.parent, width=self.WIDTH, corner_radius=14, fg_color=P["surface"], border_width=1, border_color=P["cyan"],
        )
        self.card = card
        header = ctk.CTkFrame(card, fg_color="transparent")
        header.pack(fill="x", padx=16, pady=(12, 4))
        badge = ctk.CTkLabel(header, text="✦", font=font("ui", 16), text_color=P["magenta"], width=20)
        badge.pack(side="left")
        title = ctk.CTkLabel(header, text="AI TIP", font=font("display", 12, "bold"), text_color=P["text"])
        title.pack(side="left", padx=(8, 6))
        source = ctk.CTkLabel(header, text="FROM ULTRON", font=font("mono", 8, "bold"), text_color=P["text_faint"])
        source.pack(side="left")
        close = ctk.CTkButton(
            header, text="✕", width=26, height=24, corner_radius=12, fg_color="transparent",
            hover_color=P["surface_soft"], text_color=P["text_muted"], font=font("ui", 12), command=self.close_now,
        )
        close.pack(side="right")
        body = ctk.CTkLabel(
            card, text=text, font=font("ui", 13), text_color=P["text"], wraplength=self.WIDTH - 44, justify="left", anchor="w",
        )
        body.pack(fill="x", padx=18, pady=(2, 12))
        bar_track = ctk.CTkFrame(card, height=3, corner_radius=2, fg_color=P["line"])
        bar_track.pack(fill="x", padx=18, pady=(0, 12))
        bar_track.pack_propagate(False)
        bar = ctk.CTkFrame(bar_track, height=3, corner_radius=2, fg_color=P["magenta"])
        bar.place(relx=0, rely=0, relwidth=1, relheight=1)
        self._bar = bar

        # (widget, option, full colour) - everything that fades.
        self._colors = [
            (card, "fg_color", P["surface"]), (card, "border_color", P["cyan"]),
            (badge, "text_color", P["magenta"]), (title, "text_color", P["text"]), (source, "text_color", P["text_faint"]),
            (close, "text_color", P["text_muted"]), (body, "text_color", P["text"]),
            (bar_track, "fg_color", P["line"]), (bar, "fg_color", P["magenta"]),
        ]
        for widget in (card, header, badge, title, source, body, bar_track, bar):
            widget.bind("<Enter>", lambda _e: self._set_hover(True), add="+")
            widget.bind("<Leave>", lambda _e: self._set_hover(False), add="+")
        self._apply(1.0, -14)
        card.lift()

    def _apply(self, fade: float, dy: int) -> None:
        """fade 0 = fully visible, 1 = blended into the background."""

        if self.card is None:
            return
        for widget, option, color in self._colors:
            try:
                widget.configure(**{option: blend(color, self.background, fade)})
            except Exception:  # noqa: BLE001 - widget may be mid-destroy
                pass
        self.card.place(relx=0.5, y=self.y + dy, anchor="n")
        self.card.lift()

    # -------------------------------------------------------- animation ---
    def _animate_in(self, started: float) -> None:
        if self._state != "in":
            return
        progress = (time.monotonic() - started) * 1000 / FADE_IN_MS
        t = ease_out(progress)
        self._apply(1 - t, round(-14 * (1 - t)))
        if progress < 1:
            self._later(FRAME_MS, lambda: self._animate_in(started))
        else:
            self._state = "speaking"

    def _tick_countdown(self) -> None:
        if self._state != "countdown":
            return
        now = time.monotonic()
        if not self._hovered:
            self._remaining_ms -= (now - self._last_tick) * 1000
        self._last_tick = now
        share = max(0.0, self._remaining_ms / self._total_ms) if self._total_ms else 0.0
        try:
            self._bar.place_configure(relwidth=share)
        except Exception:  # noqa: BLE001
            pass
        if self._remaining_ms <= 0:
            self.dismiss()
        else:
            self._later(50, self._tick_countdown)

    def _animate_out(self, started: float) -> None:
        if self._state != "out":
            return
        t = min(1.0, (time.monotonic() - started) * 1000 / FADE_OUT_MS)
        self._apply(t * t * (3 - 2 * t), round(-10 * t))  # smoothstep: slow start, slow end
        if t < 1:
            self._later(FRAME_MS, lambda: self._animate_out(started))
        else:
            self._destroy_card()

    def _set_hover(self, hovered: bool) -> None:
        self._hovered = hovered
        if hovered and self._state == "out":
            # Grabbed while fading: bring it back and restart the countdown.
            self._state = "countdown"
            self._apply(0.0, 0)
            self._remaining_ms = self._total_ms or popup_seconds() * 1000
            self._last_tick = time.monotonic()
            self._tick_countdown()

    # ---------------------------------------------------------- helpers ---
    def _later(self, ms: int, fn) -> None:
        try:
            self._jobs.append(self.parent.after(ms, fn))
        except Exception:  # noqa: BLE001 - window closing
            pass

    def _destroy_card(self) -> None:
        for job in self._jobs:
            try:
                self.parent.after_cancel(job)
            except Exception:  # noqa: BLE001
                pass
        self._jobs.clear()
        if self.card is not None:
            try:
                self.card.destroy()
            except Exception:  # noqa: BLE001
                pass
        self.card = None
        self._state = "hidden"
        self._hovered = False


__all__ = ["TipPopup", "blend", "clean_tip_text", "ease_out", "popup_seconds"]
