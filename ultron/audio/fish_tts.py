"""Fish Audio TTS client - the "Ultron" character voice.

Used for everything Ultron speaks, live, via ses_motoru.py - not just the
pre-warmed fixed phrase set (see warm_fish_cache.py). Latency depends on
which voice model is configured (some Fish Audio models are near-instant,
others have several seconds of fixed overhead per request regardless of
text length); ses_motoru.py falls back to the local Edge TTS voice if a
call fails or the key isn't configured, and caches every result on disk
so repeats of the same text are always instant either way.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import requests

try:
    import msgpack
except ImportError:  # pragma: no cover - optional; falls back to voice-ID requests
    msgpack = None

_API_URL = "https://api.fish.audio/v1/tts"
_DEFAULT_MODEL = "s2.1-pro-free"

FISH_CACHE_DIR = Path.home() / ".ultron" / "tts_cache" / "fish"

# The voice the user chose as "Ultron's voice": the cached AI-tip take about
# fine-tuning on sensitive data, plus the two cached takes a speaker-
# verification model rated closest to it (~31 s of audio). Sent as reference
# audio with every live request so Fish Audio clones *that* voice. (Earlier
# the greeting takes were used; measured against the chosen clip they were
# the most different recordings in the cache, which is why two voices were
# audible.)
REFERENCE_TEXTS = (
    "An AI tip, sir - fine-tuning on sensitive data inherits every compliance obligation the original data carried. The model doesn't forget where it learned things.",
    "An AI tip, sir - an LLM-as-judge evaluation is only as reliable as its own prompt. It benefits from the same scrutiny you'd give the system it's judging.",
    "An AI tip, sir - synthetic test data is useful for coverage, but it won't catch what real user phrasing does. Both are needed, and neither replaces the other.",
)
MIN_REFERENCE_CLIPS = 3

# Sampling settings for cloned speech. Chosen with a speaker-verification test
# (ECAPA embeddings vs. the greeting takes): with these, whole news readings
# stayed recognisably the greeting voice in every run; default sampling and
# per-sentence requests each produced segments that sounded like another
# speaker. condition_on_previous_chunks keeps one voice across a long text.
CONSISTENT_SAMPLING = {
    "temperature": 0.45,
    "top_p": 0.6,
    "condition_on_previous_chunks": True,
    "latency": "normal",
    "chunk_length": 300,
}


def fish_api_key() -> str:
    return os.getenv("FISH_AUDIO_API_KEY", "").strip()


def fish_voice_id() -> str:
    return os.getenv("FISH_AUDIO_VOICE_ID", "").strip()


def fish_model() -> str:
    return os.getenv("FISH_AUDIO_MODEL", _DEFAULT_MODEL).strip() or _DEFAULT_MODEL


def fish_enabled() -> bool:
    return bool(fish_api_key() and fish_voice_id())


def fish_cache_path(text: str) -> Path:
    key = hashlib.sha256(f"{fish_voice_id()}|{text}".encode()).hexdigest()
    return FISH_CACHE_DIR / f"{key}.mp3"


def reference_mode() -> str:
    """"greeting" (clone the cached greeting takes) or "voice_id" (model only)."""

    value = os.getenv("JARVIS_FISH_REFERENCE_MODE", "greeting").strip().lower()
    return value if value in {"greeting", "voice_id"} else "greeting"


_reference_cache: dict[str, list[dict] | None] = {}


def reference_clips() -> list[dict] | None:
    """The cached greeting takes as Fish Audio ``references`` (None if too few)."""

    voice = fish_voice_id()
    if voice in _reference_cache:
        return _reference_cache[voice]
    clips = []
    for text in REFERENCE_TEXTS:
        path = fish_cache_path(text)
        try:
            clips.append({"audio": path.read_bytes(), "text": text})
        except OSError:
            continue
    result = clips if len(clips) >= MIN_REFERENCE_CLIPS else None
    _reference_cache[voice] = result
    return result


def _post(text: str, *, timeout: float, references: list[dict] | None) -> bytes | None:
    headers = {"Authorization": f"Bearer {fish_api_key()}", "model": fish_model()}
    try:
        if references is not None:
            headers["Content-Type"] = "application/msgpack"
            body = {"text": text, "format": "mp3", "references": references, **CONSISTENT_SAMPLING}
            response = requests.post(_API_URL, headers=headers, data=msgpack.packb(body, use_bin_type=True), timeout=timeout)
        else:
            headers["Content-Type"] = "application/json"
            payload = {"text": text, "reference_id": fish_voice_id(), "format": "mp3"}
            response = requests.post(_API_URL, headers=headers, json=payload, timeout=timeout)
    except requests.RequestException:
        return None
    if response.status_code != 200 or not response.content:
        return None
    return response.content


def stream_pcm(text: str, *, sample_rate: int = 24000, timeout: float = 60.0):
    """Yield raw 16-bit mono PCM chunks while Fish Audio is still generating.

    Cloned from the chosen voice like ``synthesize``, but with the "balanced"
    latency mode so audio starts arriving within ~2 s. Yields nothing if the
    request can't be made (the caller then falls back to ``synthesize``).
    """

    if not fish_enabled() or msgpack is None or reference_mode() != "greeting":
        return
    references = reference_clips()
    if not references:
        return
    headers = {"Authorization": f"Bearer {fish_api_key()}", "model": fish_model(), "Content-Type": "application/msgpack"}
    body = {
        "text": text,
        "format": "pcm",
        "sample_rate": sample_rate,
        "references": references,
        **CONSISTENT_SAMPLING,
        "latency": "balanced",
    }
    try:
        with requests.post(_API_URL, headers=headers, data=msgpack.packb(body, use_bin_type=True), timeout=timeout, stream=True) as response:
            if response.status_code != 200:
                return
            yield from response.iter_content(4096)
    except requests.RequestException:
        return


def synthesize(text: str, *, timeout: float = 60.0) -> bytes | None:
    """Call Fish Audio's TTS API and return MP3 bytes, or None on failure.

    Clones the cached greeting takes when available (see REFERENCE_TEXTS),
    falling back to the plain voice-model request if that isn't possible.
    """

    if not fish_enabled():
        return None
    if reference_mode() == "greeting" and msgpack is not None:
        references = reference_clips()
        if references:
            audio = _post(text, timeout=timeout, references=references)
            if audio:
                return audio
    return _post(text, timeout=timeout, references=None)


__all__ = [
    "FISH_CACHE_DIR",
    "fish_api_key",
    "fish_cache_path",
    "fish_enabled",
    "fish_model",
    "fish_voice_id",
    "REFERENCE_TEXTS",
    "reference_clips",
    "reference_mode",
    "synthesize",
]
