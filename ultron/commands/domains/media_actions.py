"""Media and Spotify actions."""

from __future__ import annotations

import difflib
import os
import re
import time
import unicodedata

import spotipy
from dotenv import load_dotenv
from spotipy.exceptions import SpotifyException
from spotipy.oauth2 import SpotifyOAuth

from ultron.security.jarvis_admin import format_actionable_message

load_dotenv()

SPOTIFY_CLIENT_ID = os.getenv("SPOTIFY_CLIENT_ID")
SPOTIFY_CLIENT_SECRET = os.getenv("SPOTIFY_CLIENT_SECRET")
SPOTIFY_REDIRECT_URI = os.getenv("SPOTIFY_REDIRECT_URI") or "http://127.0.0.1:8888/callback"

sp = None


def _env_flag_enabled(name: str, default: bool = True) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def spotify_enabled() -> bool:
    """Return whether optional Spotify controls are enabled by configuration."""

    return _env_flag_enabled("JARVIS_ENABLE_SPOTIFY", default=True)


def get_spotify_client():
    """Create the Spotify client only when a Spotify action is requested."""

    global sp
    if sp is not None:
        return sp
    if not spotify_enabled():
        return None
    if not (SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET):
        return None
    try:
        sp = spotipy.Spotify(
            auth_manager=SpotifyOAuth(
                client_id=SPOTIFY_CLIENT_ID,
                client_secret=SPOTIFY_CLIENT_SECRET,
                redirect_uri=SPOTIFY_REDIRECT_URI,
                scope=(
                    "user-modify-playback-state user-read-playback-state "
                    "user-read-currently-playing playlist-read-private playlist-read-collaborative"
                ),
            )
        )
    except (OSError, SpotifyException):
        sp = None
    return sp


def _active_device_id(client) -> str | None:
    """Return an active device id, falling back to the first available device."""

    try:
        devices = client.devices().get("devices", [])
    except (OSError, RuntimeError, SpotifyException):
        return None
    active = next((device for device in devices if device.get("is_active")), None)
    if active:
        return active["id"]
    return devices[0]["id"] if devices else None


def _open_spotify_app() -> None:
    """Start the Spotify desktop app (classic or Microsoft Store install)."""

    if hasattr(os, "startfile"):
        os.startfile("spotify:")  # registered by both installs; no shell involved


def wait_for_device(client, *, timeout: float = 15.0, launch=_open_spotify_app, sleep=time.sleep) -> str | None:
    """Return a playback device id, opening Spotify and waiting for it if needed."""

    device_id = _active_device_id(client)
    if device_id:
        return device_id
    try:
        launch()
    except OSError:
        return None
    waited = 0.0
    while waited < timeout:
        sleep(0.75)
        waited += 0.75
        device_id = _active_device_id(client)
        if device_id:
            return device_id
    return None


def _is_playing(client, uri: str) -> bool:
    try:
        current = client.current_playback()
    except (OSError, RuntimeError, SpotifyException):
        return False
    return bool(current and current.get("is_playing") and (current.get("item") or {}).get("uri") == uri)


def play_track_in_app(client, uri: str, *, timeout: float = 12.0, opener=None, sleep=time.sleep) -> bool:
    """Open the track in the Spotify desktop app, which starts it playing.

    More dependable than the Web API's play command on Windows: tested on the
    Store build, opening the track link played it within ~5 s even with
    Spotify closed, while API play commands were accepted (HTTP 204) but
    ignored by a freshly started app. Returns True once Spotify reports the
    track playing.
    """

    opener = opener or getattr(os, "startfile", None)
    if opener is None:
        return False
    try:
        opener(uri)
    except OSError:
        return False
    waited = 0.0
    while waited < timeout:
        sleep(0.5)
        waited += 0.5
        if _is_playing(client, uri):
            return True
    return False


def _resolve_track_uri(client, query: str) -> tuple[str | None, str]:
    """Accept a spotify:track: URI or a search query; return (uri, label)."""

    query = (query or "").strip()
    if query.startswith("spotify:track:"):
        track = client.track(query.rsplit(":", 1)[-1])
        return query, f"{track['name']} by {track['artists'][0]['name']}"
    items = client.search(q=query, limit=1, type="track")["tracks"]["items"]
    if not items:
        return None, query
    return items[0]["uri"], f"{items[0]['name']} by {items[0]['artists'][0]['name']}"


# ------------------------------------------------------------ playlists ---

_PLAYLIST_FILLER = {"playlist", "playlists", "my", "the", "a", "ma", "la", "le", "mon", "spotify"}
LIKED_SONGS_QUERIES = {"liked songs", "liked", "my likes", "likes", "favorites", "favourites", "favorite songs",
                       "favourite songs", "titres likes", "titres aimes", "saved songs", "my liked songs"}
_playlist_cache: dict = {"at": 0.0, "items": None, "me": None}
PLAYLIST_CACHE_SECONDS = 300


def normalize_title(text: str) -> str:
    """Comparable form of a playlist name or a spoken query.

    Lowercase, accents removed, emoji and punctuation dropped (letters of any
    script are kept), so "lana del rey's songs" with a wine emoji and a curly
    apostrophe compares equal to the spoken "lana del reys songs".
    """

    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower().replace("’", "").replace("'", "")
    text = "".join(ch if ch.isalnum() else " " for ch in text)
    return re.sub(r"\s+", " ", text).strip()


def _core_tokens(text: str) -> list[str]:
    tokens = normalize_title(text).split()
    core = [t for t in tokens if t not in _PLAYLIST_FILLER]
    return core or tokens


def playlist_match_score(query: str, name: str) -> float:
    """0..1 similarity between what was said and a playlist name."""

    q, n = _core_tokens(query), _core_tokens(name)
    if not q or not n:
        return 0.0
    qs, ns = " ".join(q), " ".join(n)
    if qs == ns:
        return 1.0
    if set(q) <= set(n):  # said part of the name: "lana del rey" -> "lana del rey s songs"
        return 0.92 - 0.03 * min(len(set(n) - set(q)), 6)
    if set(n) <= set(q):  # said a little more than the name: "my gym music" -> "gym"
        return 0.85
    whole = difflib.SequenceMatcher(None, qs, ns).ratio()
    per_token = sum(max(difflib.SequenceMatcher(None, t, u).ratio() for u in n) for t in q) / len(q)
    return max(whole, per_token * 0.9)


def find_playlist(query: str, playlists: list[dict], my_id: str | None = None, threshold: float = 0.62) -> dict | None:
    """Best matching playlist; the user's own playlists win ties."""

    best, best_score = None, 0.0
    for playlist in playlists:
        if not playlist or not playlist.get("name"):
            continue
        score = playlist_match_score(query, playlist["name"])
        if my_id and (playlist.get("owner") or {}).get("id") == my_id:
            score += 0.02
        if score > best_score:
            best, best_score = playlist, score
    return best if best_score >= threshold else None


def all_playlists(client, *, force: bool = False) -> tuple[list[dict], str | None]:
    """Every playlist in the user's library (all pages), cached for 5 minutes."""

    if not force and _playlist_cache["items"] is not None and time.time() - _playlist_cache["at"] < PLAYLIST_CACHE_SECONDS:
        return _playlist_cache["items"], _playlist_cache["me"]
    items, offset = [], 0
    while True:
        page = client.current_user_playlists(limit=50, offset=offset) or {}
        items += [item for item in page.get("items", []) if item]
        if not page.get("next") or offset > 2000:
            break
        offset += 50
    try:
        me = (client.current_user() or {}).get("id")
    except (OSError, RuntimeError, SpotifyException):
        me = None
    _playlist_cache.update(at=time.time(), items=items, me=me)
    return items, me


def spoken_name(name: str) -> str:
    """Playlist name without emoji or decoration, for the spoken confirmation."""

    cleaned = "".join(ch for ch in name if ch.isalnum() or ch in " '&-:.,!?’")
    return re.sub(r"\s+", " ", cleaned).strip(" -:|.") or name


def _playing_context(client, context_uri: str) -> bool:
    try:
        current = client.current_playback()
    except (OSError, RuntimeError, SpotifyException):
        return False
    return bool(current and current.get("is_playing") and (current.get("context") or {}).get("uri") == context_uri)


def play_context(client, context_uri: str, *, verify_seconds: float = 5.0, sleep=time.sleep, opener=None) -> bool:
    """Start a playlist and confirm Spotify is really playing it.

    Opens Spotify (on the playlist page) if it isn't running, then uses the
    Web API. A freshly started app sometimes accepts the API call but ignores
    it, so the command is re-sent (after a transfer) until playback is seen.
    """

    device_id = _active_device_id(client)
    if device_id is None:
        opener = opener or getattr(os, "startfile", None)
        if opener is not None:
            try:
                opener(context_uri)  # launches Spotify straight onto the playlist
            except OSError:
                pass
        device_id = wait_for_device(client, launch=lambda: None, sleep=sleep)
        if device_id is None:
            return False
    for attempt in range(3):
        client.start_playback(device_id=device_id, context_uri=context_uri)
        waited = 0.0
        while waited < verify_seconds:
            sleep(0.5)
            waited += 0.5
            if _playing_context(client, context_uri):
                return True
        if attempt == 0:
            try:
                client.transfer_playback(device_id, force_play=False)
            except (OSError, RuntimeError, SpotifyException):
                pass
    return False


def play_liked_songs(client) -> bool:
    items = (client.current_user_saved_tracks(limit=50) or {}).get("items", [])
    uris = [item["track"]["uri"] for item in items if item.get("track")]
    if not uris:
        return False
    device_id = wait_for_device(client)
    if device_id is None:
        return False
    client.start_playback(device_id=device_id, uris=uris)
    return True


def clamp_volume(level, default: int = 50) -> int:
    """Return a Spotify-safe volume percentage."""

    try:
        value = int(level)
    except (TypeError, ValueError):
        value = default
    return max(0, min(100, value))


def handle_media_action(action: str, params: dict, context: dict) -> bool | None:
    """Handle Spotify playback actions."""

    if not action.startswith("spotify_"):
        return None

    speak = context["speak"]
    logger = context["logger"]

    spotify_client = get_spotify_client()
    if spotify_client is None:
        speak(
            format_actionable_message(
                "Spotify credentials not found. Spotify integration disabled.",
                "The Spotify integration is disabled or the client credentials are missing.",
                "Add SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET to .env, then set JARVIS_ENABLE_SPOTIFY=true.",
            )
        )
        return True

    try:
        if action == "spotify_play_track":
            # Plays one specific track; opens the Spotify app first if it isn't running.
            uri, label = _resolve_track_uri(spotify_client, params.get("query", ""))
            if uri is None:
                speak(f"Couldn't find {label} on Spotify, sir.")
                return False
            if not play_track_in_app(spotify_client, uri):
                # Fallback: the Web API play command.
                device_id = wait_for_device(spotify_client)
                if device_id is None:
                    speak("Spotify didn't come online in time, sir. Open it once and try again.")
                    return False
                spotify_client.start_playback(uris=[uri], device_id=device_id)
            if not params.get("quiet"):
                speak(f"Playing {label}, sir.")
            logger.info("Playing %s on Spotify", label)
            return True
        device_id = _active_device_id(spotify_client)
        if action == "spotify_play":
            spotify_client.start_playback(device_id=device_id)
        elif action == "spotify_pause":
            spotify_client.pause_playback(device_id=device_id)
        elif action == "spotify_next":
            spotify_client.next_track(device_id=device_id)
        elif action == "spotify_prev":
            spotify_client.previous_track(device_id=device_id)
        elif action == "spotify_volume":
            spotify_client.volume(clamp_volume(params.get("level", 50)), device_id=device_id)
        elif action == "spotify_search":
            query = params.get("query", "")
            results = spotify_client.search(q=query, limit=1, type="track")
            tracks = results["tracks"]["items"]
            if tracks:
                spotify_client.start_playback(uris=[tracks[0]["uri"]], device_id=device_id)
                speak(f"Playing {tracks[0]['name']} by {tracks[0]['artists'][0]['name']}, sir.")
            else:
                speak(f"Couldn't find {query}, sir.")
        elif action == "spotify_play_playlist":
            query = params.get("query", "").strip()
            if normalize_title(query) in LIKED_SONGS_QUERIES:
                if play_liked_songs(spotify_client):
                    speak("Playing your liked songs, sir.")
                else:
                    speak("I couldn't start your liked songs, sir.")
                return True
            playlists, me = all_playlists(spotify_client)
            match = find_playlist(query, playlists, me)
            if match is None:
                playlists, me = all_playlists(spotify_client, force=True)  # maybe just created
                match = find_playlist(query, playlists, me)
            if match is None:
                speak(f"I couldn't find a playlist called {query} in your library, sir.")
                return False
            name = spoken_name(match["name"])
            logger.info("Playlist %r matched %r", query, match["name"])
            if play_context(spotify_client, match["uri"]):
                speak(f"Playing your playlist {name}, sir.")
            else:
                speak(f"I found {name}, sir, but Spotify didn't start it. Open Spotify once and ask me again.")
                return False
        elif action == "spotify_current":
            current = spotify_client.current_playback()
            if current and current["is_playing"]:
                speak(f"Currently playing {current['item']['name']} by {current['item']['artists'][0]['name']}, sir.")
            else:
                speak("Nothing is playing, sir.")
        else:
            logger.warning("Unhandled Spotify action: %s", action)
            return None
        return True
    except (OSError, RuntimeError, SpotifyException) as exc:
        logger.warning("Spotify action failed: %s", exc)
        speak(
            format_actionable_message(
                f"I couldn't complete {action.replace('_', ' ')}, sir.",
                "Spotify may be closed, or the access token may have expired.",
                "Open Spotify, re-authorize if needed, and try again.",
            )
        )
        return True
