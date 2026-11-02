"""Double-clap detection on the live microphone stream.

A hand clap looks very different from speech or music:

* it starts abruptly (energy jumps within a few milliseconds),
* it is bright - most of its energy sits above ~1.5 kHz, where voiced
  speech has little,
* it dies away fast (well under a tenth of a second).

``ClapDetector`` checks all three on 4 ms sub-frames of the blocks the
spectrum monitor already reads, against an adaptive background level so it
works on quiet laptop mics and in noisy rooms. Two claps 0.15-0.8 s apart,
with no third one right after (which would be applause or a drum beat),
fire the callback once, followed by a cooldown.

The detector only listens while ``armed`` - the UI arms it while the ULTRON
window is open on screen and disarms it when minimized or in the tray.
"""

from __future__ import annotations

import os
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

SUBFRAME = 64  # 4 ms at 16 kHz


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


def clap_enabled(env=None) -> bool:
    env = os.environ if env is None else env
    return str(env.get("JARVIS_CLAP_ENABLED", "true")).strip().lower() not in {"0", "false", "no", "off"}


@dataclass
class _Candidate:
    onset_sample: int
    peak: float
    brightness: float
    checked: bool = False


class ClapDetector:
    """Feed int16 mono blocks; calls ``on_double_clap()`` on a confirmed double clap."""

    def __init__(
        self,
        sample_rate: int = 16000,
        *,
        on_double_clap: Callable[[], None] | None = None,
        sensitivity: float | None = None,
        min_gap: float = 0.15,
        max_gap: float = 0.8,
        settle: float = 0.45,
        cooldown: float = 6.0,
    ):
        self.on_double_clap = on_double_clap or (lambda: None)
        self.rate = sample_rate
        # Higher sensitivity = quieter claps accepted. 1.0 is the tuned default.
        self.sensitivity = sensitivity if sensitivity is not None else _env_float("JARVIS_CLAP_SENSITIVITY", 1.0)
        self.min_gap = int(min_gap * sample_rate)
        self.max_gap = int(max_gap * sample_rate)
        self.settle = int(settle * sample_rate)
        self.cooldown = int(cooldown * sample_rate)
        self.armed = threading.Event()
        self.armed.set()
        self.reset()

    # ----------------------------------------------------------- state ---
    def reset(self) -> None:
        self._t = 0  # samples processed
        self._floor = 0.002  # background RMS of the sub-frames
        self._recent = deque(maxlen=8)  # last sub-frame RMS values (32 ms)
        self._history = np.zeros(0, dtype=np.float32)  # last ~40 ms of audio for brightness
        self._candidate: _Candidate | None = None
        self._refractory_until = 0
        self._freeze_floor_until = 0  # don't learn the background from a clap and its echo
        self._claps: list[tuple[int, float]] = []  # confirmed (sample, peak)
        self._pending_double_at: int | None = None
        self._pending_first_at = 0
        self._pending_peaks = (0.0, 0.0)
        # (sample, rms, active?) per sub-frame over the last 2.5 s, for the isolation check
        self._activity: deque = deque(maxlen=int(2.5 * self.rate / SUBFRAME))
        self._cooldown_until = 0
        self._burst_until = 0  # inside a run of 3+ claps (applause): ignore until it goes quiet
        self.last_rejection = ""
        self.claps_detected = 0
        self.triggers = 0

    @property
    def fired(self) -> int:
        return self.triggers

    # ---------------------------------------------------------- public ---
    def process(self, block: np.ndarray) -> bool:
        """Process one block; returns True if a double clap fired on it."""

        data = np.asarray(block)
        x = data.astype(np.float32) / 32768.0 if np.issubdtype(data.dtype, np.integer) else data.astype(np.float32)
        if not self.armed.is_set():
            self._t += x.size
            self._candidate = None
            self._claps.clear()
            self._pending_double_at = None
            return False

        if self._t == 0 and x.size >= SUBFRAME:
            # Start from the room's actual level instead of a guess.
            subs = x[: x.size - x.size % SUBFRAME].reshape(-1, SUBFRAME)
            self._floor = max(float(np.median(np.sqrt(np.mean(subs * subs, axis=1)))), 1e-4)
        fired = False
        self._history = np.concatenate([self._history, x])[-int(self.rate * 0.06) :]
        for start in range(0, x.size - SUBFRAME + 1, SUBFRAME):
            sub = x[start : start + SUBFRAME]
            fired |= self._subframe(sub, self._t + start, x, start)
        self._t += x.size
        fired |= self._check_pending()
        return fired

    # -------------------------------------------------------- internals ---
    def _subframe(self, sub: np.ndarray, t: int, block: np.ndarray, offset: int) -> bool:
        rms = float(np.sqrt(np.mean(sub * sub)))
        # Compare against the level *before* the attack started: skip the
        # immediately preceding sub-frame, which may already hold the first
        # millisecond of the clap when it straddles a sub-frame boundary.
        previous = list(self._recent)
        before = max(previous[:-1]) if len(previous) > 1 else (previous[-1] if previous else rms)
        self._recent.append(rms)
        self._activity.append((t, rms, rms > max(self._floor * 3.0, 0.003)))

        candidate = self._candidate
        if candidate is not None and not candidate.checked:
            candidate.peak = max(candidate.peak, rms) if t - candidate.onset_sample < int(0.012 * self.rate) else candidate.peak
            age = t - candidate.onset_sample
            if age >= int(0.09 * self.rate):
                # Decay check: ~90 ms later the clap must have faded to < 1/3.5 of its peak.
                candidate.checked = True
                self._candidate = None
                if rms < candidate.peak / 3.5 or rms < self._floor * 2.5:
                    return self._confirm(candidate)
                self.last_rejection = "sustained sound (not a clap)"

        threshold = max(0.006 / self.sensitivity, self._floor * (6.0 / self.sensitivity))
        sharp = rms > max(before, 1e-6) * (4.0 / max(self.sensitivity, 0.25))
        if t >= self._refractory_until and candidate is None and rms > threshold and sharp:
            brightness = self._brightness(block, offset)
            if brightness >= 0.40:
                self._candidate = _Candidate(onset_sample=t, peak=rms, brightness=brightness)
                self._refractory_until = t + int(0.12 * self.rate)
                self._freeze_floor_until = t + int(0.16 * self.rate)
            else:
                self.last_rejection = f"too dull for a clap (brightness {brightness:.2f})"

        # Background level: drops quickly to quiet moments, climbs at a capped
        # rate (~2x per second) so it adapts to a noisy room or steady music
        # within seconds, while a 0.1 s clap barely moves it.
        if t < self._freeze_floor_until:
            return False
        warming_up = t < self.rate  # first second: adapt quickly both ways
        if rms < self._floor:
            self._floor += (rms - self._floor) * 0.2
        else:
            self._floor = min(rms, self._floor * (1.02 if warming_up else 1.003))
        self._floor = max(self._floor, 1e-4)
        return False

    def _brightness(self, block: np.ndarray, offset: int) -> float:
        """Share of the onset's energy above 1.5 kHz (0..1)."""

        window = self._history[-(block.size - offset) - 32 :][:256] if self._history.size else block[offset : offset + 256]
        if window.size < 128:
            window = block[max(0, offset - 64) : offset + 192]
        window = window * np.hanning(window.size)
        spectrum = np.abs(np.fft.rfft(window)) ** 2
        freqs = np.fft.rfftfreq(window.size, 1.0 / self.rate)
        total = float(np.sum(spectrum[freqs >= 150]))
        if total <= 1e-12:
            return 0.0
        return float(np.sum(spectrum[freqs >= 1500]) / total)

    def _confirm(self, candidate: _Candidate) -> bool:
        self.claps_detected += 1
        t = candidate.onset_sample
        if t < self._cooldown_until:
            return False
        if t < self._burst_until:
            self._burst_until = t + self.settle
            return False
        if self._pending_double_at is not None:
            # A third clap right after a double: applause or a beat - cancel,
            # and ignore further claps until the burst has gone quiet.
            self._pending_double_at = None
            self._claps.clear()
            self._burst_until = t + self.settle
            self.last_rejection = "three or more claps"
            return False
        self._claps = [(ts, pk) for ts, pk in self._claps if t - ts <= self.max_gap]
        if self._claps:
            prev_t, prev_peak = self._claps[-1]
            gap = t - prev_t
            similar = 1 / 6 <= candidate.peak / max(prev_peak, 1e-9) <= 6
            if self.min_gap <= gap <= self.max_gap and similar:
                self._pending_double_at = t
                self._pending_first_at = prev_t
                self._pending_peaks = (prev_peak, candidate.peak)
                return False
        self._claps.append((t, candidate.peak))
        return False

    def _busy(self, start: int, end: int) -> float:
        """Fraction of sub-frames in [start, end) louder than ~3x the background."""

        flags = [active for t, _rms, active in self._activity if start <= t < end]
        return sum(flags) / len(flags) if flags else 0.0

    def _loudest(self, start: int, end: int) -> float:
        return max((rms for t, rms, _active in self._activity if start <= t < end), default=0.0)

    def _isolated(self, first: int, second: int) -> bool:
        """A real double clap stands out against quiet: nothing much happens in
        the 0.4 s before it, between the two claps, or right after (room echo of
        each clap - its first 200 ms - is ignored)."""

        echo = int(0.2 * self.rate)
        windows = (
            (first - int(0.4 * self.rate), first - SUBFRAME, 0.10),
            (first + echo, second - SUBFRAME, 0.15),
            (second + echo, self._t, 0.10),
        )
        # Anything nearly as loud as the claps themselves nearby (a third clap,
        # a drum hit, a shout) also rules it out, even if it wasn't confirmed.
        loud = max(0.15 * min(self._pending_peaks), self._floor * 2.5)
        return all(self._busy(a, b) <= limit and self._loudest(a, b) < loud for a, b, limit in windows)

    def _check_pending(self) -> bool:
        if self._pending_double_at is None or self._t - self._pending_double_at < self.settle:
            return False
        if self._candidate is not None:  # a possible third clap is still being judged
            return False
        first, second = self._pending_first_at, self._pending_double_at
        self._pending_double_at = None
        self._claps.clear()
        if not self._isolated(first, second):
            self.last_rejection = "not isolated (speech, music or more claps around it)"
            return False
        self._cooldown_until = self._t + self.cooldown
        self.triggers += 1
        try:
            self.on_double_clap()
        except Exception:  # noqa: BLE001 - the audio thread must survive a broken callback
            pass
        return True


__all__ = ["ClapDetector", "clap_enabled"]
