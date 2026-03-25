import logging
import os

import spotipy
from spotipy.exceptions import SpotifyException
from spotipy.oauth2 import SpotifyOAuth
from yandex_music import Client as YandexClient
from yandex_music.artist.artist import Artist as _YMArtist

from y2s.config import (
    CACHE_DIR,
    SPOTIFY_CLIENT_ID,
    SPOTIFY_CLIENT_SECRET,
    SPOTIFY_REDIRECT_URI,
    SPOTIFY_SCOPES,
    YANDEX_MUSIC_TOKEN,
)
from y2s.exceptions import AuthError
from y2s.logger import console, log_error_with_id

logger = logging.getLogger(__name__)

# Monkey-patch: some Yandex API responses omit artist 'id', crashing Artist.de_json().
_original_artist_de_json = _YMArtist.de_json.__func__


@classmethod
def _patched_artist_de_json(cls, data, client):
    if isinstance(data, dict) and "id" not in data:
        data["id"] = 0
    return _original_artist_de_json(cls, data, client)


_YMArtist.de_json = _patched_artist_de_json

_spotify: spotipy.Spotify | None = None
_yandex: YandexClient | None = None


def _create_spotify_client() -> spotipy.Spotify:
    os.makedirs(CACHE_DIR, exist_ok=True)
    sp = spotipy.Spotify(
        auth_manager=SpotifyOAuth(
            client_id=SPOTIFY_CLIENT_ID,
            client_secret=SPOTIFY_CLIENT_SECRET,
            redirect_uri=SPOTIFY_REDIRECT_URI,
            scope=SPOTIFY_SCOPES,
            cache_path=os.path.join(CACHE_DIR, ".spotify_token"),
        ),
        retries=0,  # We handle retries ourselves in rate_limiter
    )
    user = sp.current_user()
    display_name = user["display_name"]
    logger.info("Spotify authenticated as %s", display_name)
    console.print(f"  Spotify: logged in as [green]{display_name}[/]")
    return sp


def get_spotify() -> spotipy.Spotify:
    global _spotify
    if _spotify is None:
        token_path = os.path.join(CACHE_DIR, ".spotify_token")
        try:
            _spotify = _create_spotify_client()
        except Exception as first_exc:
            # Stale/corrupt cached token — delete and retry with fresh OAuth
            if os.path.exists(token_path):
                logger.warning("Cached Spotify token may be stale, removing and retrying")
                os.remove(token_path)
                try:
                    _spotify = _create_spotify_client()
                except Exception as exc:
                    _spotify = None
                    error_id = log_error_with_id(logger, "Spotify authentication failed", exc)
                    raise AuthError(f"Spotify auth failed ({error_id})") from exc
            else:
                _spotify = None
                error_id = log_error_with_id(logger, "Spotify authentication failed", first_exc)
                raise AuthError(f"Spotify auth failed ({error_id})") from first_exc
    return _spotify


def create_playlist(sp: spotipy.Spotify, name: str, *, public: bool = False, description: str = ""):
    return sp._post("me/playlists", payload={"name": name, "public": public, "description": description})


def add_playlist_items(sp: spotipy.Spotify, playlist_id: str, uris: list[str]):
    return sp._post(f"playlists/{playlist_id}/items", payload={"uris": uris})


def get_playlist_items(sp: spotipy.Spotify, playlist_id: str, offset: int = 0, limit: int = 100):
    return sp._get(f"playlists/{playlist_id}/items", offset=offset, limit=limit)


def save_to_library(sp: spotipy.Spotify, track_ids: list[str]):
    import time
    sp.current_user_saved_tracks_add(track_ids)
    # Spotify may need a moment to persist — verify with retries
    for attempt in range(3):
        time.sleep(0.5)
        result = sp.current_user_saved_tracks_contains(track_ids)
        failed = [tid for tid, ok in zip(track_ids, result) if not ok]
        if not failed:
            return
    raise SpotifyException(
        http_status=200,
        code=-1,
        msg=f"Tracks not saved after 3 checks: {', '.join(failed)}",
    )


def get_yandex() -> YandexClient:
    global _yandex
    if _yandex is None:
        try:
            _yandex = YandexClient(YANDEX_MUSIC_TOKEN).init()
            display_name = _yandex.me.account.display_name
            logger.info("Yandex Music authenticated as %s", display_name)
            console.print(f"  Yandex Music: logged in as [green]{display_name}[/]")
        except Exception as exc:
            _yandex = None
            error_id = log_error_with_id(logger, "Yandex Music authentication failed", exc)
            raise AuthError(f"Yandex auth failed ({error_id})") from exc
    return _yandex
