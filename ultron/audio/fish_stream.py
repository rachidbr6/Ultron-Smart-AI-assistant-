"""Streamed Fish Audio playback: start talking while the voice is still generating.

Normal synthesis downloads the whole clip before anything plays (5-11 s for a
new sentence, measured). Here the request asks for raw 16-bit PCM with the
"balanced" latency mode, and playback starts after ~0.35 s of audio has
arrived (measured first audio: ~1.6-3.5 s). The full PCM is returned so the
caller can cache it - repeating the same sentence is then instant.
"""

from __future__ import annotations

import os
import threading

import numpy as np

SAMPLE_RATE = 24000
PREBUFFER_SECONDS = 0.35

stop_event = threading.Event()


def streaming_enabled() -> bool:
    return os.getenv("JARVIS_TTS_STREAMING", "true").strip().lower() not in {"0", "false", "no", "off"}


def loudness_gain(samples: np.ndarray, target_rms: float) -> float:
    """Gain bringing int16 ``samples`` to the reference speaking level (clamped)."""

    data = np.asarray(samples, dtype=np.float32) / 32768.0
    voiced = data[np.abs(data) > 0.01]
    if voiced.size < 200:
        return 1.0
    level = float(np.sqrt(np.mean(voiced * voiced)))
    return float(np.clip(target_rms / level, 0.5, 3.0)) if level > 0 else 1.0


def _apply_gain(pcm: bytes, gain: float) -> bytes:
    if abs(gain - 1.0) < 0.02:
        return pcm
    samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) * gain
    return np.clip(samples, -32768, 32767).astype(np.int16).tobytes()


class _Player:
    """Thin PyAudio output wrapper (opened lazily on the first audio)."""

    def __init__(self, rate: int):
        import pyaudio

        self._pa = pyaudio.PyAudio()
        self._stream = self._pa.open(format=pyaudio.paInt16, channels=1, rate=rate, output=True, frames_per_buffer=1024)

    def write(self, pcm: bytes) -> None:
        self._stream.write(pcm)

    def close(self, *, drain: bool = True) -> None:
        try:
            if not drain:
                self._stream.stop_stream()
            self._stream.close()
        finally:
            self._pa.terminate()


def stream_and_play(chunks, *, target_rms: float, player_factory=_Player, on_first_audio=None) -> bytes | None:
    """Play PCM chunks as they arrive; return the full (gain-adjusted) PCM.

    ``chunks`` yields raw little-endian int16 mono bytes. Returns None if no
    audio arrived (caller falls back), or if playback was interrupted.
    """

    stop_event.clear()
    prebuffer = int(SAMPLE_RATE * PREBUFFER_SECONDS) * 2
    pending = b""
    played: list[bytes] = []
    player = None
    gain = 1.0
    try:
        for chunk in chunks:
            if stop_event.is_set():
                if player is not None:
                    player.close(drain=False)
                    player = None
                return None
            if not chunk:
                continue
            pending += chunk
            if player is None:
                if len(pending) < prebuffer:
                    continue
                usable = len(pending) - len(pending) % 2
                gain = loudness_gain(np.frombuffer(pending[:usable], dtype=np.int16), target_rms)
                player = player_factory(SAMPLE_RATE)
                if on_first_audio is not None:
                    on_first_audio()
            usable = len(pending) - len(pending) % 2  # never split a sample
            if usable:
                out = _apply_gain(pending[:usable], gain)
                player.write(out)
                played.append(out)
                pending = pending[usable:]
        if player is None and pending:  # very short sentence: shorter than the prebuffer
            usable = len(pending) - len(pending) % 2
            gain = loudness_gain(np.frombuffer(pending[:usable], dtype=np.int16), target_rms)
            player = player_factory(SAMPLE_RATE)
            if on_first_audio is not None:
                on_first_audio()
            out = _apply_gain(pending[:usable], gain)
            player.write(out)
            played.append(out)
        return b"".join(played) if played else None
    finally:
        if player is not None:
            player.close()


__all__ = ["SAMPLE_RATE", "loudness_gain", "stop_event", "stream_and_play", "streaming_enabled"]
