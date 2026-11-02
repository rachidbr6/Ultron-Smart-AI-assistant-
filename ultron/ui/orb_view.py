"""Tk widget glue for the voice-reactive plasma orb.

Frames are rendered on a worker thread (numpy releases the GIL for the heavy
array math, so the UI stays responsive) and handed to the Tk main loop, which
only swaps the PhotoImage. Rendering pauses while the window is hidden in the
tray.
"""

from __future__ import annotations

import threading
import time
import tkinter as tk

from PIL import ImageTk

from ultron.audio.spectrum_monitor import get_spectrum
from ultron.ui.plasma_orb import PlasmaOrbRenderer, synthetic_speech_frame

TARGET_FPS = 30


class PlasmaOrbView:
    def __init__(self, parent, *, background: str, size: int = 400, state_getter=None):
        self.background = background
        self.canvas = tk.Canvas(parent, width=size, height=size, bg=background, highlightthickness=0, bd=0)
        self._image_item = self.canvas.create_image(size // 2, size // 2, anchor="center")
        self._photo = None
        self._state_getter = state_getter or (lambda: "STANDBY")
        self._state = "STANDBY"
        self._size = size
        self._renderer_size = 0
        self._renderer: PlasmaOrbRenderer | None = None
        self._lock = threading.Lock()
        self._latest = None
        self._visible = True
        self._stop = threading.Event()
        self.level = 0.0
        self.bands: tuple[float, ...] = ()
        self.canvas.bind("<Configure>", self._on_resize)
        self._thread = threading.Thread(target=self._render_loop, name="ultron-orb", daemon=True)
        self._thread.start()
        self.canvas.after(40, self._tick)

    # -- main thread -------------------------------------------------------
    def _on_resize(self, event) -> None:
        size = max(120, min(event.width, event.height))
        self._size = size
        self.canvas.coords(self._image_item, event.width // 2, event.height // 2)

    def _tick(self) -> None:
        if self._stop.is_set():
            return
        try:
            self._state = str(self._state_getter())
            self._visible = bool(self.canvas.winfo_viewable())
        except tk.TclError:
            self.stop()
            return
        with self._lock:
            image, self._latest = self._latest, None
        if image is not None:
            self._photo = ImageTk.PhotoImage(image)
            self.canvas.itemconfigure(self._image_item, image=self._photo)
        self.canvas.after(int(1000 / TARGET_FPS), self._tick)

    def stop(self) -> None:
        self._stop.set()

    # -- worker thread -----------------------------------------------------
    def _render_loop(self) -> None:
        last = time.perf_counter()
        frame_budget = 1.0 / TARGET_FPS
        while not self._stop.is_set():
            started = time.perf_counter()
            if not self._visible:
                time.sleep(0.25)
                last = time.perf_counter()
                continue
            size = self._size
            if self._renderer is None or abs(size - self._renderer_size) > 6:
                self._renderer = PlasmaOrbRenderer(size, background=self.background)
                self._renderer_size = size
            dt = min(0.1, started - last)
            last = started

            spectrum = get_spectrum()
            level, bands, centroid = spectrum.level, spectrum.bands, spectrum.centroid
            state = self._state
            if state == "SPEAKING":
                s_level, s_bands, s_centroid = synthetic_speech_frame(started)
                if s_level > level:
                    level, bands, centroid = s_level, tuple(max(a, float(b)) for a, b in zip(bands, s_bands, strict=False)), s_centroid
            self._renderer.update_audio(level, bands, centroid)
            self.level = self._renderer.level
            self.bands = tuple(bands)
            image = self._renderer.render(dt, state)
            with self._lock:
                self._latest = image
            elapsed = time.perf_counter() - started
            time.sleep(max(0.004, frame_budget - elapsed))


__all__ = ["PlasmaOrbView"]
