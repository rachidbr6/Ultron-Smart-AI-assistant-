"""Voice-reactive neon plasma orb for the ULTRON core.

Rendered per frame with numpy into a PIL image (Tk canvases have no alpha
blending, so glow has to be computed rather than layered). The look is a
plasma ball: a glowing violet rim, a soft outer halo and thin swirling
filaments inside.

Voice reactivity:
* the rim radius at each angle is pushed out by the band energy mapped to
  that angle - the orb's outline is literally a circular spectrum, so low
  and high voices produce visibly different shapes;
* low bands also drive large slow lobes, high bands fine fast ripples;
* overall loudness swells the orb, brightens it and speeds up the plasma;
* the spectral centroid shifts the filaments from blue-violet (deep voice)
  toward hot magenta (bright voice).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from PIL import Image

MAX_RENDER_SIZE = 270
GRID_EXTENT = 1.22  # half-width of the render grid, in sphere radii


@dataclass(frozen=True)
class OrbStyle:
    rim: tuple[float, float, float]
    halo: tuple[float, float, float]
    fil_a: tuple[float, float, float]
    fil_b: tuple[float, float, float]
    core: tuple[float, float, float]
    speed: float = 1.0
    energy: float = 1.0


ORB_STYLES: dict[str, OrbStyle] = {
    "BOOTING": OrbStyle((0.70, 0.35, 1.00), (0.40, 0.14, 0.90), (0.32, 0.30, 1.00), (0.95, 0.25, 0.90), (0.60, 0.40, 1.00), 1.4, 0.85),
    "STANDBY": OrbStyle((0.76, 0.32, 1.00), (0.42, 0.13, 0.95), (0.34, 0.28, 1.00), (1.00, 0.22, 0.86), (0.62, 0.38, 1.00), 1.0, 0.85),
    "LISTENING": OrbStyle((1.00, 0.36, 0.98), (0.62, 0.16, 0.98), (0.52, 0.30, 1.00), (1.00, 0.30, 0.80), (0.95, 0.55, 1.00), 1.5, 1.15),
    "PROCESSING": OrbStyle((0.55, 0.46, 1.00), (0.28, 0.20, 0.95), (0.25, 0.48, 1.00), (0.78, 0.30, 1.00), (0.50, 0.55, 1.00), 2.1, 1.0),
    "EXECUTING": OrbStyle((0.58, 0.52, 1.00), (0.26, 0.24, 0.90), (0.18, 0.85, 0.95), (0.72, 0.30, 1.00), (0.45, 0.85, 1.00), 1.6, 1.0),
    "SPEAKING": OrbStyle((0.96, 0.40, 1.00), (0.55, 0.16, 0.98), (0.45, 0.32, 1.00), (1.00, 0.28, 0.84), (0.90, 0.55, 1.00), 1.3, 1.1),
    "ERROR": OrbStyle((1.00, 0.34, 0.58), (0.70, 0.12, 0.40), (1.00, 0.55, 0.30), (1.00, 0.22, 0.62), (1.00, 0.55, 0.50), 0.8, 0.9),
    "OFFLINE": OrbStyle((0.45, 0.38, 0.62), (0.22, 0.18, 0.35), (0.30, 0.28, 0.50), (0.45, 0.30, 0.55), (0.40, 0.35, 0.55), 0.45, 0.6),
}


def _hex_to_rgb01(color: str) -> np.ndarray:
    color = color.lstrip("#")
    return np.array([int(color[i : i + 2], 16) / 255.0 for i in (0, 2, 4)], dtype=np.float32)


def _smooth(current: np.ndarray | float, target: np.ndarray | float, attack: float, release: float):
    """Fast rise, slow fall - peaks register instantly but decay gracefully."""

    current = np.asarray(current, dtype=np.float32)
    target = np.asarray(target, dtype=np.float32)
    rate = np.where(target > current, attack, release)
    return current + (target - current) * rate


def rim_profile(theta: np.ndarray, bands: np.ndarray, rotation: float, t: float, level: float) -> np.ndarray:
    """Return the relative rim radius (around 1.0) for each angle.

    Combines a circular spectrum (each band owns a slice of the circle,
    mirrored top/bottom so the outline stays continuous) with a few
    rotating harmonics whose amplitudes come from low / mid / high bands.
    """

    bands = np.asarray(bands, dtype=np.float32)
    n = bands.size
    wrapped = np.abs((theta - rotation + math.pi) % (2 * math.pi) - math.pi)  # 0..pi, continuous
    spectrum = np.interp(wrapped / math.pi * (n - 1), np.arange(n), bands).astype(np.float32)

    third = max(1, n // 3)
    low = float(np.mean(bands[:third]))
    mid = float(np.mean(bands[third : 2 * third]))
    high = float(np.mean(bands[2 * third :]))

    harmonics = (
        0.060 * low * np.sin(2 * theta + t * 0.9)
        + 0.045 * low * np.sin(3 * theta - t * 1.3 + 1.0)
        + 0.035 * mid * np.sin(5 * theta + t * 2.1)
        + 0.022 * high * np.sin(9 * theta - t * 3.4)
        + 0.014 * high * np.sin(14 * theta + t * 4.6)
    )
    breathing = 0.012 * math.sin(t * 1.25) + 0.006 * np.sin(4 * theta + t * 0.7)
    return (1.0 + 0.085 * level + 0.11 * spectrum + harmonics + breathing).astype(np.float32)


class PlasmaOrbRenderer:
    """Stateful renderer: keeps smoothed audio values and the animation clock."""

    def __init__(self, size: int, *, background: str = "#07040D", n_bands: int = 16):
        self.size = max(32, int(size))
        self.render_size = min(self.size, MAX_RENDER_SIZE)
        self.background = _hex_to_rgb01(background)
        lin = np.linspace(-GRID_EXTENT, GRID_EXTENT, self.render_size, dtype=np.float32)
        self.x, self.y = np.meshgrid(lin, lin)
        self.r = np.hypot(self.x, self.y)
        self.theta = np.arctan2(self.y, self.x)
        self._bands = np.zeros(n_bands, dtype=np.float32)
        self._level = 0.0
        self._centroid = 0.3
        self._time = 0.0
        self._rotation = 0.0

    @property
    def level(self) -> float:
        return float(self._level)

    def update_audio(self, level: float, bands, centroid: float) -> None:
        bands = np.asarray(bands, dtype=np.float32)
        if bands.size != self._bands.size:
            bands = np.interp(np.linspace(0, 1, self._bands.size), np.linspace(0, 1, max(bands.size, 1)), bands if bands.size else [0.0])
        self._bands = _smooth(self._bands, bands, 0.6, 0.14)
        self._level = float(_smooth(self._level, level, 0.55, 0.09))
        if level > 0.05:
            self._centroid = float(_smooth(self._centroid, centroid, 0.25, 0.25))
        else:
            self._centroid = float(_smooth(self._centroid, 0.3, 0.02, 0.02))

    def render(self, dt: float, state: str = "STANDBY") -> Image.Image:
        style = ORB_STYLES.get(state.upper(), ORB_STYLES["STANDBY"])
        level = self._level * style.energy
        self._time += dt * style.speed * (0.55 + 1.4 * level)
        self._rotation = (self._rotation + dt * (0.15 + 0.5 * level) * style.speed) % (2 * math.pi)
        t = self._time
        x, y, r, theta = self.x, self.y, self.r, self.theta

        base_radius = 0.84
        rim = rim_profile(theta, self._bands, self._rotation, t, level) * base_radius
        rn = r / rim
        d = rn - 1.0
        inside = np.clip(-d / 0.025, 0.0, 1.0)

        # --- swirling plasma filaments (domain-warped sine ridges) ---
        warp = 0.55 + 0.9 * level
        u = x * 2.2 + warp * np.sin(y * 3.1 + t * 0.9) + 0.3 * np.sin(r * 5.0 - t * 1.7)
        v = y * 2.2 + warp * np.sin(x * 2.7 - t * 0.8)
        a = 1.0 - np.abs(np.sin(u * 1.7 + np.sin(v * 1.9 + t * 0.6) * 1.4 + t * 0.5))
        a2 = a * a
        a4 = a2 * a2
        ridge_a = a4 * a + 0.16 * a4  # bright wisp + soft glow around it
        b = 1.0 - np.abs(np.sin(v * 1.5 - np.sin(u * 2.1 - t * 0.7) * 1.2 - t * 0.4 + theta * 2.0))
        b2 = b * b
        b4 = b2 * b2
        ridge_b = b4 * b2 * b + 0.14 * b4

        # Volumetric plasma "smoke": two slow interleaved clouds, blue and magenta.
        n1 = np.sin(x * 1.4 + t * 0.32 + np.sin(y * 1.8 - t * 0.21)) * np.sin(y * 1.2 - t * 0.27 + np.sin(x * 0.9 + t * 0.17))
        cloud_blue = np.square(np.clip(n1, 0.0, 1.0))
        cloud_mag = np.square(np.clip(-n1, 0.0, 1.0))

        rn_c = np.clip(rn, 0.0, 1.0)
        rn2 = rn_c * rn_c
        rn3 = rn2 * rn_c
        fil_weight = inside * (0.25 + 0.95 * rn3)
        cloud_weight = inside * (0.38 + 0.85 * rn2) * (0.9 + 0.6 * level)
        c = self._centroid

        # --- rim, halo, fresnel, core ---
        rim_mod = 0.78 + 0.22 * np.sin(theta * 3.0 + t * 1.1) + 0.35 * level
        rim_mix = (0.5 + 0.5 * np.sin(theta + t * 0.35))[..., None]
        rim_color = np.asarray(style.rim, dtype=np.float32) * (1.0 - 0.45 * rim_mix) + np.asarray(style.fil_b, dtype=np.float32) * (0.45 * rim_mix)
        rim_sharp = np.exp(-np.square(d / 0.022))
        rim_soft = np.exp(-np.square(d / 0.09))
        halo = np.exp(-np.maximum(d, 0.0) * 6.5) * (d > 0)
        fresnel = inside * rn3 * rn3
        core = inside * np.exp(-np.square(rn / 0.45)) * (0.05 + 0.4 * level)

        def col(rgb):
            return np.asarray(rgb, dtype=np.float32)

        emission = (
            inside[..., None] * col((0.05, 0.015, 0.11))
            + (cloud_blue * cloud_weight * (1.1 - 0.5 * c))[..., None] * col(style.fil_a)
            + (cloud_mag * cloud_weight * (0.6 + 0.6 * c))[..., None] * col(style.fil_b)
            + (ridge_a * fil_weight * (0.6 + 1.1 * level) * (1.15 - 0.6 * c))[..., None] * col(style.fil_a)
            + (ridge_b * fil_weight * (0.5 + 1.1 * level) * (0.55 + 0.9 * c))[..., None] * col(style.fil_b)
            + ((rim_sharp * 1.8 + rim_soft * 0.5) * rim_mod)[..., None] * rim_color
            + (halo * (0.38 + 0.6 * level))[..., None] * col(style.halo)
            + (fresnel * 0.5)[..., None] * rim_color
            + core[..., None] * col(style.core)
        )
        toned = 1.0 - np.exp(-emission * 1.45)
        bg = self.background
        out = bg + (1.0 - bg) * toned
        pixels = (np.clip(out, 0.0, 1.0) * 255.0).astype(np.uint8)
        image = Image.fromarray(pixels, "RGB")
        if self.render_size != self.size:
            image = image.resize((self.size, self.size), Image.BILINEAR)
        return image


def synthetic_speech_frame(t: float, n_bands: int = 16) -> tuple[float, np.ndarray, float]:
    """Plausible voice-like motion for when ULTRON itself is speaking.

    TTS audio goes to the speakers, not the microphone, so while SPEAKING the
    orb animates from a syllable-rate envelope instead of silence.
    """

    syllables = 0.5 + 0.5 * math.sin(t * 9.0) * math.sin(t * 3.3 + 0.7)
    level = 0.25 + 0.55 * max(0.0, syllables)
    idx = np.arange(n_bands, dtype=np.float32)
    formants = (
        np.exp(-np.square((idx - 4 - 1.5 * math.sin(t * 2.0)) / 2.2))
        + 0.7 * np.exp(-np.square((idx - 9 - 2.0 * math.sin(t * 1.4 + 1)) / 2.5))
    )
    bands = np.clip(formants * level, 0.0, 1.0)
    centroid = 0.35 + 0.2 * math.sin(t * 1.7)
    return level, bands.astype(np.float32), centroid


__all__ = ["ORB_STYLES", "OrbStyle", "PlasmaOrbRenderer", "rim_profile", "synthetic_speech_frame"]
