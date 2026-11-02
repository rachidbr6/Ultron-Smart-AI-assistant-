"""Loudness matching for ULTRON's Fish Audio voice.

Voice *consistency* comes from how speech is generated (fish_tts.py: every
reply is cloned from the cached greeting takes, in one request, with
conservative sampling). This module only evens out loudness so a long
reading plays at the same level as the greeting.

Deliberately NOT done here, after a speaker-verification test showed both
made things worse: splitting text into separately generated sentences (each
generation can land on a different-sounding speaker) and pitch-shifting
(which also moves the formants, i.e. changes the timbre).
"""

from __future__ import annotations

import io
import json
import os
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

REFERENCE_PHRASE = "An AI tip, sir - fine-tuning on sensitive data inherits every compliance obligation the original data carried. The model doesn't forget where it learned things."  # the voice the user chose
DEFAULT_PITCH_HZ = 139.0
DEFAULT_RMS = 0.12


@dataclass(frozen=True)
class VoiceProfile:
    pitch_hz: float
    rms: float


# ---------------------------------------------------------------- analysis ---


def estimate_pitch(samples: np.ndarray, sample_rate: int) -> float | None:
    """Median fundamental frequency of the voiced frames, or None if unsure.

    Used for diagnostics and tests. Normalized autocorrelation per 40 ms
    frame, picking the shortest lag nearly as strong as the best one (avoids
    octave-too-low errors on deep voices).
    """

    data = np.asarray(samples, dtype=np.float32)
    if data.size == 0:
        return None
    if np.max(np.abs(data)) > 2.0:
        data = data / 32768.0
    frame = int(sample_rate * 0.04)
    lo, hi = int(sample_rate / 350), int(sample_rate / 60)
    window = np.hanning(frame).astype(np.float32)
    pitches = []
    for start in range(0, data.size - frame, frame // 2):
        chunk = data[start : start + frame] * window
        if np.sqrt(np.mean(chunk * chunk)) < 0.02:
            continue
        ac = np.correlate(chunk, chunk, "full")[frame - 1 :]
        if ac[0] <= 0:
            continue
        ac = ac / ac[0]
        region = ac[lo:hi]
        best = float(np.max(region))
        if best < 0.35:
            continue
        lag = lo + int(np.argmax(region >= best * 0.88))
        pitches.append(sample_rate / lag)
    if len(pitches) < 6:
        return None
    return float(np.median(pitches))


def rms_level(samples: np.ndarray) -> float:
    data = np.asarray(samples, dtype=np.float32) / 32768.0
    voiced = data[np.abs(data) > 0.01]
    return float(np.sqrt(np.mean(voiced * voiced))) if voiced.size else 0.0


# ------------------------------------------------------------- audio glue ---


def decode_audio(audio: bytes) -> tuple[np.ndarray, int] | None:
    """Decode MP3/WAV bytes to mono int16-range float samples."""

    if audio[:4] == b"RIFF":
        try:
            with wave.open(io.BytesIO(audio), "rb") as wav_file:
                frames = wav_file.readframes(wav_file.getnframes())
                return np.frombuffer(frames, dtype=np.int16).astype(np.float32), wav_file.getframerate()
        except wave.Error:
            return None
    from ultron.audio.ses_motoru import _mp3_to_pcm

    return _mp3_to_pcm(audio)


def to_wav_bytes(samples: np.ndarray, sample_rate: int) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(np.clip(samples, -32768, 32767).astype(np.int16).tobytes())
    return buffer.getvalue()


# --------------------------------------------------------------- matching ---


def match_loudness(samples: np.ndarray, profile: VoiceProfile) -> np.ndarray:
    """Scale to the greeting's speaking level without clipping."""

    level = rms_level(samples)
    if level <= 0:
        return samples
    samples = samples * min(3.0, profile.rms / level)
    peak = float(np.max(np.abs(samples))) or 1.0
    if peak > 32000:
        samples = samples * (32000 / peak)
    return samples


def match_clip(audio: bytes, profile: VoiceProfile) -> bytes | None:
    decoded = decode_audio(audio)
    if decoded is None:
        return None
    samples, rate = decoded
    return to_wav_bytes(match_loudness(samples, profile), rate)


# -------------------------------------------------------------- reference ---

_profile: VoiceProfile | None = None


def reference_profile(reference_clip: Path | None, cache_file: Path) -> VoiceProfile:
    """Measure (once) the greeting's pitch/loudness; fall back to known values."""

    global _profile
    if _profile is not None:
        return _profile
    try:
        stored = json.loads(cache_file.read_text(encoding="utf-8"))
        _profile = VoiceProfile(float(stored["pitch_hz"]), float(stored["rms"]))
        return _profile
    except (OSError, ValueError, KeyError, TypeError):
        pass
    profile = VoiceProfile(DEFAULT_PITCH_HZ, DEFAULT_RMS)
    if reference_clip is not None and reference_clip.exists():
        decoded = decode_audio(reference_clip.read_bytes())
        if decoded is not None:
            samples, rate = decoded
            pitch = estimate_pitch(samples, rate)
            level = rms_level(samples)
            if pitch and level:
                profile = VoiceProfile(pitch, level)
                try:
                    cache_file.parent.mkdir(parents=True, exist_ok=True)
                    cache_file.write_text(json.dumps({"pitch_hz": pitch, "rms": level, "source": REFERENCE_PHRASE}), encoding="utf-8")
                except OSError:
                    pass
    _profile = profile
    return profile


def voice_matching_enabled() -> bool:
    return str(os.getenv("JARVIS_VOICE_MATCH", "true")).strip().lower() not in {"0", "false", "no", "off"}


__all__ = [
    "REFERENCE_PHRASE",
    "VoiceProfile",
    "decode_audio",
    "estimate_pitch",
    "match_clip",
    "match_loudness",
    "reference_profile",
    "rms_level",
    "to_wav_bytes",
    "voice_matching_enabled",
]
