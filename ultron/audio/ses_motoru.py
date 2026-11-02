"""
VOICE ENGINE - Microsoft Edge TTS
Manages ULTRON speech output.
"""

import asyncio
import hashlib
import io
import os
import shutil
import subprocess
import tempfile
import threading
import wave
from pathlib import Path

import edge_tts
import numpy as np
from edge_tts.exceptions import EdgeTTSException

from ultron.audio import fish_stream
from ultron.audio.fish_tts import FISH_CACHE_DIR, fish_cache_path, fish_enabled
from ultron.audio.fish_tts import stream_pcm as fish_stream_pcm
from ultron.audio.fish_tts import synthesize as fish_synthesize
from ultron.audio.voice_match import (
    REFERENCE_PHRASE,
    match_clip,
    reference_profile,
    voice_matching_enabled,
)
from ultron.runtime.ui_bridge import send_log, send_state

AUDIO_AVAILABLE = False
try:
    import pygame

    pygame.mixer.init()
    AUDIO_AVAILABLE = True
except ImportError:
    send_log("[WARN] pygame not installed. Voice output disabled.")
except pygame.error as exc:  # pragma: no cover - depends on local audio hardware
    send_log(f"[WARN] Audio device initialization failed: {exc}")

VOICE = "en-GB-RyanNeural"
RATE = "+15%"  # Faster than natural pace - every spoken response is shorter
PITCH = "-20Hz"  # Deeper register for a more synthetic, Ultron-like tone

# Fixed phrases (wake acknowledgement, jokes, tips, boilerplate errors) are
# spoken identically every time - cache their fully processed audio on disk
# so repeats skip both the network round-trip and the effect processing below.
_TTS_CACHE_DIR = Path.home() / ".ultron" / "tts_cache"


def _cache_path(text: str) -> Path:
    key = hashlib.sha256(f"{VOICE}|{RATE}|{PITCH}|{text}".encode()).hexdigest()
    return _TTS_CACHE_DIR / f"{key}.wav"


def _resolve_ffmpeg() -> str | None:
    """Locate ffmpeg even when a stale PATH hasn't picked up a fresh install yet."""

    on_path = shutil.which("ffmpeg")
    if on_path:
        return on_path

    search_roots = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages",
        Path("C:/ffmpeg"),
        Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "ffmpeg",
    ]
    for root in search_roots:
        if not root.is_dir():
            continue
        for candidate in root.rglob("ffmpeg.exe"):
            return str(candidate)
    return None


def _mp3_to_pcm(mp3_bytes: bytes) -> tuple[np.ndarray, int] | None:
    """Decode MP3 bytes to mono 16-bit PCM samples via ffmpeg. None if unavailable."""

    ffmpeg_path = _resolve_ffmpeg()
    if not ffmpeg_path:
        return None

    sample_rate = 24000
    with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as handle:
        handle.write(mp3_bytes)
        mp3_path = handle.name
    wav_path = mp3_path[:-4] + ".wav"
    try:
        result = subprocess.run(
            [ffmpeg_path, "-y", "-i", mp3_path, "-ar", str(sample_rate), "-ac", "1", "-sample_fmt", "s16", wav_path],
            capture_output=True,
            timeout=10,
        )
        if result.returncode != 0 or not os.path.exists(wav_path):
            return None
        with wave.open(wav_path, "rb") as wav_file:
            frames = wav_file.readframes(wav_file.getnframes())
            actual_rate = wav_file.getframerate()
        return np.frombuffer(frames, dtype=np.int16).astype(np.float32), actual_rate
    finally:
        for path in (mp3_path, wav_path):
            if os.path.exists(path):
                os.unlink(path)


def _robotize(samples: np.ndarray, sample_rate: int) -> np.ndarray:
    """Blend in a subtle ring-modulated, slightly gritty texture for a synthetic AI tone."""

    t = np.arange(len(samples)) / sample_rate
    modulator = np.sin(2 * np.pi * 45.0 * t)
    modulated = samples * modulator
    mixed = samples * 0.82 + modulated * 0.18

    step = 600.0  # light bit-depth reduction for subtle digital grit
    mixed = np.round(mixed / step) * step

    peak = np.max(np.abs(mixed)) or 1.0
    original_peak = np.max(np.abs(samples)) or 1.0
    mixed = mixed / peak * original_peak
    return np.clip(mixed, -32768, 32767).astype(np.int16)


def _pcm_to_wav_bytes(samples: np.ndarray, sample_rate: int) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(samples.tobytes())
    return buffer.getvalue()


async def _synthesize_raw(text: str) -> bytes:
    communicate = edge_tts.Communicate(text, voice=VOICE, rate=RATE, pitch=PITCH)
    audio_data = b""
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            audio_data += chunk["data"]
    return audio_data


async def _synthesize(text: str) -> bytes:
    """Synthesize speech and apply the robotic effect, falling back to the plain voice on failure."""

    mp3_data = await _synthesize_raw(text)
    if not mp3_data:
        return mp3_data

    try:
        decoded = _mp3_to_pcm(mp3_data)
        if decoded is None:
            return mp3_data
        samples, sample_rate = decoded
        processed = _robotize(samples, sample_rate)
        return _pcm_to_wav_bytes(processed, sample_rate)
    except (OSError, RuntimeError, ValueError) as exc:
        send_log(f"[WARN] Voice effect processing failed, using plain voice: {exc}")
        return mp3_data


_MATCHED_CACHE_DIR = FISH_CACHE_DIR / "matched"
_PROFILE_FILE = FISH_CACHE_DIR / "voice_profile.json"


def _voice_profile():
    return reference_profile(fish_cache_path(REFERENCE_PHRASE), _PROFILE_FILE)


def _matched_cache_path(text: str) -> Path:
    """Processed-clip cache path. Includes the identity of the raw take (size
    and modification time), so re-recording a phrase can never keep playing
    the previous take."""

    profile = _voice_profile()
    raw = fish_cache_path(text)
    try:
        stat = raw.stat()
        take = f"{stat.st_size}-{int(stat.st_mtime)}"
    except OSError:
        take = "live"
    key = hashlib.sha256(f"{raw.stem}|{take}|{profile.pitch_hz:.1f}|{profile.rms:.3f}|v3-whole-cloned".encode()).hexdigest()
    return _MATCHED_CACHE_DIR / f"{key}.wav"


def _fish_audio(text: str) -> bytes | None:
    """ULTRON's Fish Audio voice, level-matched to the greeting.

    Pre-warmed phrases come from their cached greeting-session take; anything
    new is generated in ONE request cloned from the greeting takes (see
    fish_tts.synthesize) so the whole reading keeps a single voice.
    """

    raw_cache = fish_cache_path(text)
    if not voice_matching_enabled():
        if raw_cache.exists():
            return raw_cache.read_bytes()
        return fish_synthesize(text) if fish_enabled() else None

    matched_file = _matched_cache_path(text)
    if matched_file.exists():
        try:
            return matched_file.read_bytes()
        except OSError:
            pass

    audio = None
    if raw_cache.exists():
        raw = raw_cache.read_bytes()
        audio = match_clip(raw, _voice_profile()) or raw
    elif fish_enabled():
        raw = fish_synthesize(text)
        if raw:
            audio = match_clip(raw, _voice_profile()) or raw

    if audio:
        try:
            matched_file.parent.mkdir(parents=True, exist_ok=True)
            matched_file.write_bytes(audio)
        except OSError:
            pass  # caching is an optimization, not a requirement
    return audio


async def _get_audio(text: str) -> bytes:
    # Fish Audio is Ultron's voice for everything; Edge TTS is only the
    # fallback if Fish Audio is unavailable or fails.
    if fish_enabled() or fish_cache_path(text).exists():
        try:
            fish_audio = _fish_audio(text)
        except (OSError, RuntimeError, ValueError) as exc:
            send_log(f"[WARN] Voice matching failed: {exc}")
            fish_audio = None
        if fish_audio:
            return fish_audio
        send_log("[WARN] Fish Audio synthesis failed, falling back to Edge TTS voice.")

    cache_file = _cache_path(text)
    if cache_file.exists():
        try:
            return cache_file.read_bytes()
        except OSError:
            pass  # fall through and re-synthesize

    audio_data = await _synthesize(text)
    if audio_data:
        try:
            _TTS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            cache_file.write_bytes(audio_data)
        except OSError:
            pass  # caching is an optimization, not a requirement
    return audio_data


def _try_streaming(text: str) -> bool:
    """New sentence: play it while it is still being generated. True if spoken."""

    if not (fish_enabled() and fish_stream.streaming_enabled()):
        return False
    if fish_cache_path(text).exists():
        return False
    matched_file = _matched_cache_path(text)
    if matched_file.exists():
        return False
    pcm = fish_stream.stream_and_play(fish_stream_pcm(text, sample_rate=fish_stream.SAMPLE_RATE), target_rms=_voice_profile().rms)
    if pcm is None:
        return False
    try:
        matched_file.parent.mkdir(parents=True, exist_ok=True)
        samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
        matched_file.write_bytes(_pcm_to_wav_bytes(samples.astype(np.int16), fish_stream.SAMPLE_RATE))
    except OSError:
        pass  # caching is an optimization, not a requirement
    return True


async def _speak_async(text: str):
    if not AUDIO_AVAILABLE:
        return

    try:
        if _try_streaming(text):
            return
    except Exception as exc:  # noqa: BLE001 - any streaming problem falls back to the normal path
        send_log(f"[WARN] Streaming voice failed, using normal synthesis: {exc}")

    audio_data = await _get_audio(text)

    if not audio_data:
        return

    try:
        pygame.mixer.music.load(io.BytesIO(audio_data))
        pygame.mixer.music.play()
        while pygame.mixer.music.get_busy():
            await asyncio.sleep(0.05)
    except (OSError, RuntimeError, pygame.error) as exc:
        send_log(f"[WARN] Audio playback failed: {exc}")


_speak_lock = threading.RLock()  # one sentence at a time, never two voices at once


def speak(text: str):
    with _speak_lock:
        send_state("SPEAKING", "Voice response active")
        send_log(f"[SPEAKING] Speaking started: {text[:120]}")
        print(f"ULTRON: {text}")
        try:
            asyncio.run(_speak_async(text))
        except (EdgeTTSException, OSError, RuntimeError) as exc:
            send_log(f"[WARN] Voice output failed: {exc}")
        finally:
            send_log("[OK] Speaking completed")


def stop_speaking():
    """Immediately silence any speech currently playing (manual interrupt)."""

    fish_stream.stop_event.set()
    if not AUDIO_AVAILABLE:
        return
    try:
        if pygame.mixer.music.get_busy():
            pygame.mixer.music.stop()
            send_log("[INFO] Speech interrupted, sir.")
    except (OSError, RuntimeError, pygame.error):
        pass


if __name__ == "__main__":
    speak("All systems online. Ultron is ready, sir.")
