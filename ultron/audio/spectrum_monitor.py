"""Live microphone spectrum analysis for the voice-reactive plasma core.

The wake listener only reports a loudness value after a whole phrase has been
captured, which is far too slow to animate anything. This module keeps a
small, separate PyAudio input stream open and turns each ~30 ms block into:

* ``level``  - adaptive 0-1 loudness (auto-gain, so quiet laptop mics still
  move the orb, with a noise gate so room hiss does not)
* ``bands``  - log-spaced 0-1 band energies from ~80 Hz to ~7 kHz
* ``centroid`` - 0-1 spectral centroid ("how bright/high the voice is")

Windows shares input devices between clients, so this stream coexists with
the wake-word and command listeners. If no audio backend is available the
monitor simply reports silence and the UI falls back to idle motion.
"""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass, field

import numpy as np

DEFAULT_BANDS = 16
SAMPLE_RATE = 16000
BLOCK_SIZE = 512
MIN_FREQ = 80.0
MAX_FREQ = 7000.0


@dataclass(frozen=True)
class SpectrumFrame:
    """One immutable snapshot of the live voice spectrum."""

    level: float = 0.0
    bands: tuple[float, ...] = field(default_factory=lambda: (0.0,) * DEFAULT_BANDS)
    centroid: float = 0.0
    timestamp: float = 0.0

    @property
    def is_stale(self) -> bool:
        return time.time() - self.timestamp > 0.6


SILENT_FRAME = SpectrumFrame()


def band_edges(n_bands: int = DEFAULT_BANDS, low: float = MIN_FREQ, high: float = MAX_FREQ) -> np.ndarray:
    """Return ``n_bands + 1`` log-spaced frequency edges in Hz."""

    return np.geomspace(low, high, n_bands + 1)


def compute_band_energies(samples: np.ndarray, sample_rate: int = SAMPLE_RATE, n_bands: int = DEFAULT_BANDS) -> tuple[np.ndarray, float, float]:
    """Return ``(band_db, rms, centroid_hz)`` for one block of mono samples.

    ``samples`` may be int16 or float; it is normalized to [-1, 1] floats.
    Band values are mean magnitudes in dB (unnormalized - callers apply their
    own adaptive scaling).
    """

    data = np.asarray(samples, dtype=np.float32).reshape(-1)
    if data.size == 0:
        return np.full(n_bands, -120.0, dtype=np.float32), 0.0, 0.0
    if np.issubdtype(np.asarray(samples).dtype, np.integer):
        data = data / 32768.0
    data = data - float(np.mean(data))
    rms = float(np.sqrt(np.mean(np.square(data))))

    window = np.hanning(data.size).astype(np.float32)
    spectrum = np.abs(np.fft.rfft(data * window)).astype(np.float32)
    freqs = np.fft.rfftfreq(data.size, d=1.0 / sample_rate)

    edges = band_edges(n_bands, MIN_FREQ, min(MAX_FREQ, sample_rate / 2 - 1))
    band_db = np.empty(n_bands, dtype=np.float32)
    for index in range(n_bands):
        mask = (freqs >= edges[index]) & (freqs < edges[index + 1])
        if not np.any(mask):
            # Very narrow low bands can fall between FFT bins - borrow the nearest bin.
            nearest = int(np.argmin(np.abs(freqs - (edges[index] + edges[index + 1]) / 2)))
            magnitude = float(spectrum[nearest])
        else:
            magnitude = float(np.mean(spectrum[mask]))
        band_db[index] = 20.0 * np.log10(magnitude + 1e-7)

    voice = (freqs >= MIN_FREQ) & (freqs <= MAX_FREQ)
    power = spectrum[voice]
    total = float(np.sum(power))
    centroid = float(np.sum(freqs[voice] * power) / total) if total > 1e-9 else 0.0
    return band_db, rms, centroid


class AdaptiveSpectrumNormalizer:
    """Turn raw dB bands / RMS into stable 0-1 values.

    Tracks a slow noise floor (rises slowly, drops fast) and a decaying peak,
    so the output adapts to quiet or loud microphones without manual tuning.
    """

    def __init__(self, n_bands: int = DEFAULT_BANDS, dynamic_range_db: float = 38.0):
        self.n_bands = n_bands
        self.dynamic_range_db = dynamic_range_db
        self._floor_db: np.ndarray | None = None
        self._rms_floor = 0.002
        self._rms_peak = 0.02

    def update(self, band_db: np.ndarray, rms: float, centroid_hz: float) -> SpectrumFrame:
        band_db = np.asarray(band_db, dtype=np.float32)
        if self._floor_db is None:
            self._floor_db = band_db.copy()
        # Floor follows drops immediately, rises very slowly (so speech
        # never becomes the new "floor").
        rising = band_db > self._floor_db
        self._floor_db = np.where(rising, self._floor_db + (band_db - self._floor_db) * 0.004, band_db)
        bands = np.clip((band_db - self._floor_db - 4.0) / self.dynamic_range_db, 0.0, 1.0)

        if rms < self._rms_floor:
            self._rms_floor = rms
        else:
            self._rms_floor += (rms - self._rms_floor) * 0.003
        self._rms_peak = max(rms, self._rms_peak * 0.9985, self._rms_floor * 4.0, 0.004)
        span = max(self._rms_peak - self._rms_floor * 1.6, 1e-5)
        level = float(np.clip((rms - self._rms_floor * 1.6) / span, 0.0, 1.0))
        # Gate: near-silence produces no band motion either.
        if level < 0.04:
            bands = bands * (level / 0.04)

        centroid = float(np.clip((centroid_hz - 250.0) / 3000.0, 0.0, 1.0)) if level > 0.04 else 0.0
        return SpectrumFrame(level=level, bands=tuple(float(b) for b in bands), centroid=centroid, timestamp=time.time())


class SpectrumMonitor:
    """Background microphone reader that publishes the latest SpectrumFrame."""

    def __init__(self, n_bands: int = DEFAULT_BANDS, device_index: int | None = None):
        self.n_bands = n_bands
        self.device_index = device_index
        self._lock = threading.Lock()
        self._frame = SpectrumFrame(bands=(0.0,) * n_bands)
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.error: str | None = None
        self.running = False
        self._block_listeners: list = []

    def start(self) -> bool:
        if self._thread is not None and self._thread.is_alive():
            return True
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="ultron-spectrum", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop.set()

    def add_block_listener(self, callback) -> None:
        """Also hand every raw int16 block to ``callback`` (e.g. the clap detector)."""

        if callback not in self._block_listeners:
            self._block_listeners.append(callback)

    def latest(self) -> SpectrumFrame:
        with self._lock:
            frame = self._frame
        if frame.is_stale:
            return SpectrumFrame(bands=(0.0,) * self.n_bands)
        return frame

    def _publish(self, frame: SpectrumFrame) -> None:
        with self._lock:
            self._frame = frame

    def _run(self) -> None:
        try:
            import pyaudio
        except ImportError:
            self.error = "PyAudio is not installed"
            return

        normalizer = AdaptiveSpectrumNormalizer(self.n_bands)
        backoff = 1.0
        while not self._stop.is_set():
            audio = None
            stream = None
            try:
                audio = pyaudio.PyAudio()
                stream = audio.open(
                    format=pyaudio.paInt16,
                    channels=1,
                    rate=SAMPLE_RATE,
                    input=True,
                    input_device_index=self.device_index,
                    frames_per_buffer=BLOCK_SIZE,
                )
                self.running = True
                self.error = None
                backoff = 1.0
                while not self._stop.is_set():
                    raw = stream.read(BLOCK_SIZE, exception_on_overflow=False)
                    samples = np.frombuffer(raw, dtype=np.int16)
                    band_db, rms, centroid = compute_band_energies(samples, SAMPLE_RATE, self.n_bands)
                    self._publish(normalizer.update(band_db, rms, centroid))
                    for listener in list(self._block_listeners):
                        try:
                            listener(samples)
                        except Exception:  # noqa: BLE001 - a listener must never stop the stream
                            pass
            except Exception as exc:  # noqa: BLE001 - audio devices fail in many ways; retry quietly.
                self.error = str(exc)
                self.running = False
                time.sleep(backoff)
                backoff = min(backoff * 2, 15.0)
            finally:
                try:
                    if stream is not None:
                        stream.stop_stream()
                        stream.close()
                    if audio is not None:
                        audio.terminate()
                except Exception:  # noqa: BLE001
                    pass
        self.running = False


_monitor: SpectrumMonitor | None = None
_monitor_lock = threading.Lock()


def visualizer_enabled(env: dict | None = None) -> bool:
    env = os.environ if env is None else env
    return str(env.get("JARVIS_VISUALIZER_ENABLED", "true")).strip().lower() not in {"0", "false", "no", "off"}


def _configured_device(env: dict | None = None) -> int | None:
    env = os.environ if env is None else env
    value = str(env.get("JARVIS_VISUALIZER_DEVICE", "")).strip()
    return int(value) if value.isdigit() else None


def get_spectrum_monitor() -> SpectrumMonitor:
    """Return the shared monitor, starting it on first use when enabled."""

    global _monitor
    with _monitor_lock:
        if _monitor is None:
            _monitor = SpectrumMonitor(device_index=_configured_device())
            from ultron.audio.clap_detector import clap_enabled

            if visualizer_enabled() or clap_enabled():
                _monitor.start()
        return _monitor


def peek_spectrum_monitor() -> SpectrumMonitor | None:
    """Return the shared monitor if the UI already started it (never starts one)."""

    return _monitor


def get_spectrum() -> SpectrumFrame:
    return get_spectrum_monitor().latest()


__all__ = [
    "AdaptiveSpectrumNormalizer",
    "SILENT_FRAME",
    "SpectrumFrame",
    "SpectrumMonitor",
    "band_edges",
    "compute_band_energies",
    "get_spectrum",
    "get_spectrum_monitor",
    "peek_spectrum_monitor",
    "visualizer_enabled",
]
