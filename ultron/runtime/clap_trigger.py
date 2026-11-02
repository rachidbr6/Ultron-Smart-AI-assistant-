"""Double clap -> play the clap song on Spotify (only while the window is open).

The detector listens on the dashboard's live microphone stream. The UI arms it
while the ULTRON window is on screen and disarms it when the window is
minimized or hidden in the tray, so claps are ignored in the background.
"""

from __future__ import annotations

import os
import threading

from ultron.audio.clap_detector import ClapDetector, clap_enabled
from ultron.runtime.ui_bridge import send_log

# Black Sabbath - "Iron Man" (2012 Remaster, from Paranoid). Override with
# JARVIS_CLAP_SPOTIFY_TRACK: a spotify:track: URI or a search like
# "track:Back in Black artist:AC/DC".
DEFAULT_CLAP_TRACK = "spotify:track:0vJYFKg9z1IvZiQUyX19cD"

_lock = threading.Lock()
_playing = threading.Lock()
_detector: ClapDetector | None = None


def clap_track() -> str:
    return os.getenv("JARVIS_CLAP_SPOTIFY_TRACK", DEFAULT_CLAP_TRACK).strip() or DEFAULT_CLAP_TRACK


def _clap_song_playing() -> bool:
    """True if Spotify is already playing the clap song (so a clap won't restart it)."""

    track = clap_track()
    if not track.startswith("spotify:track:"):
        return False
    try:
        from ultron.commands.domains.media_actions import get_spotify_client

        client = get_spotify_client()
        current = client.current_playback() if client is not None else None
    except Exception:  # noqa: BLE001 - if we can't tell, just play
        return False
    return bool(current and current.get("is_playing") and (current.get("item") or {}).get("uri") == track)


def _play_clap_song(execute=None, is_already_playing=None) -> bool:
    """Start the clap song; never runs twice at once."""

    if not _playing.acquire(blocking=False):
        return False
    try:
        if execute is None:
            from ultron.commands import komutlar

            execute = komutlar.execute_action  # Ultron's normal dispatcher (errors are spoken)
        if is_already_playing is None:
            is_already_playing = _clap_song_playing
        if is_already_playing():
            send_log("[INFO] Double clap heard - your clap song is already playing")
            return False
        send_log("[VOICE] Double clap detected - playing your clap song on Spotify")
        return bool(execute({"action": "spotify_play_track", "params": {"query": clap_track(), "quiet": True}, "response": ""}))
    except Exception as exc:  # noqa: BLE001 - surface in the command stream, keep the app alive
        send_log(f"[ERROR] Clap song failed: {exc}")
        return False
    finally:
        _playing.release()


def _on_double_clap() -> None:
    # Called on the audio thread: hand off immediately so the stream never stalls.
    threading.Thread(target=_play_clap_song, name="ultron-clap-song", daemon=True).start()


def start_clap_trigger() -> ClapDetector | None:
    """Attach the detector to the live microphone stream (idempotent)."""

    global _detector
    if not clap_enabled():
        return None
    with _lock:
        if _detector is None:
            from ultron.audio.spectrum_monitor import get_spectrum_monitor

            _detector = ClapDetector(on_double_clap=_on_double_clap)
            _detector.armed.clear()  # stays deaf until the UI says the window is on screen
            get_spectrum_monitor().add_block_listener(_detector.process)
        return _detector


def set_clap_armed(armed: bool) -> None:
    detector = _detector
    if detector is None:
        return
    if armed:
        detector.armed.set()
    else:
        detector.armed.clear()


def clap_armed() -> bool:
    return _detector is not None and _detector.armed.is_set()


__all__ = ["DEFAULT_CLAP_TRACK", "clap_armed", "clap_track", "set_clap_armed", "start_clap_trigger"]
