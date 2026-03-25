import json
import logging
import os
from dataclasses import asdict

from y2s.config import CACHE_DIR
from y2s.exceptions import CacheError
from y2s.models import PlaylistInfo, UnifiedTrack

logger = logging.getLogger(__name__)


def _ensure_dirs() -> None:
    os.makedirs(CACHE_DIR, exist_ok=True)
    os.makedirs(os.path.join(CACHE_DIR, "covers"), exist_ok=True)


def _playlist_path(kind: str | int) -> str:
    return os.path.join(CACHE_DIR, f"yandex_{kind}.json")


def _cover_path(kind: str | int) -> str:
    return os.path.join(CACHE_DIR, "covers", f"yandex_{kind}.jpg")


def has_cached_playlist(kind: str | int) -> bool:
    path = _playlist_path(kind)
    exists = os.path.exists(path)
    logger.debug("Cache %s for playlist %s (%s)", "hit" if exists else "miss", kind, path)
    return exists


def save_playlist(kind: str | int, playlist: PlaylistInfo) -> None:
    path = _playlist_path(kind)
    try:
        _ensure_dirs()
        data = asdict(playlist)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        logger.debug("Saved playlist %s to %s", kind, path)
    except OSError as exc:
        raise CacheError(f"Failed to save playlist {kind}") from exc


def load_playlist(kind: str | int) -> PlaylistInfo:
    path = _playlist_path(kind)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        tracks = [UnifiedTrack(**t) for t in data.pop("tracks", [])]
        logger.debug("Loaded playlist %s from %s (%d tracks)", kind, path, len(tracks))
        return PlaylistInfo(**data, tracks=tracks)
    except (OSError, json.JSONDecodeError, TypeError) as exc:
        raise CacheError(f"Failed to load playlist {kind}") from exc


def save_cover(kind: str | int, image_bytes: bytes) -> str:
    path = _cover_path(kind)
    try:
        _ensure_dirs()
        with open(path, "wb") as f:
            f.write(image_bytes)
        logger.debug("Saved cover for playlist %s to %s", kind, path)
        return path
    except OSError as exc:
        raise CacheError(f"Failed to save cover for {kind}") from exc


def get_cover_path(kind: str | int) -> str | None:
    path = _cover_path(kind)
    return path if os.path.exists(path) else None


# --- Copy playlist matching progress ---

def _match_progress_path(kind: str | int) -> str:
    return os.path.join(CACHE_DIR, f"match_progress_{kind}.json")


def save_match_progress(kind: str | int, results: list[dict]) -> None:
    """Save matching progress: list of {index, spotify_id | None}."""
    path = _match_progress_path(kind)
    try:
        _ensure_dirs()
        with open(path, "w", encoding="utf-8") as f:
            json.dump(results, f, ensure_ascii=False)
    except OSError as exc:
        raise CacheError(f"Failed to save match progress for {kind}") from exc


def load_match_progress(kind: str | int) -> list[dict] | None:
    path = _match_progress_path(kind)
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        logger.warning("Corrupted match progress file %s", path)
        return None


def clear_match_progress(kind: str | int) -> None:
    path = _match_progress_path(kind)
    if os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            logger.warning("Could not remove match progress file %s", path)


# --- Yandex liked tracks cache ---

def _liked_tracks_path() -> str:
    return os.path.join(CACHE_DIR, "yandex_liked_tracks.json")


def has_cached_liked_tracks() -> bool:
    path = _liked_tracks_path()
    exists = os.path.exists(path)
    logger.debug("Liked tracks cache %s (%s)", "hit" if exists else "miss", path)
    return exists


def save_liked_tracks(tracks: list[UnifiedTrack]) -> None:
    path = _liked_tracks_path()
    try:
        _ensure_dirs()
        data = [asdict(t) for t in tracks]
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        logger.debug("Saved %d liked tracks to %s", len(tracks), path)
    except OSError as exc:
        raise CacheError("Failed to save liked tracks cache") from exc


def load_liked_tracks() -> list[UnifiedTrack]:
    path = _liked_tracks_path()
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        tracks = [UnifiedTrack(**t) for t in data]
        logger.debug("Loaded %d liked tracks from %s", len(tracks), path)
        return tracks
    except (OSError, json.JSONDecodeError, TypeError) as exc:
        raise CacheError("Failed to load liked tracks cache") from exc


def clear_liked_tracks_cache() -> None:
    path = _liked_tracks_path()
    if os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            logger.warning("Could not remove liked tracks cache %s", path)


# --- Likes progress (unified matching + liking cache) ---

def _likes_progress_path() -> str:
    return os.path.join(CACHE_DIR, "liked_tracks_progress.json")


def save_likes_progress(entries: list[dict]) -> None:
    path = _likes_progress_path()
    tmp_path = path + ".tmp"
    try:
        _ensure_dirs()
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(entries, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, path)
    except OSError as exc:
        raise CacheError("Failed to save likes progress") from exc


def load_likes_progress() -> list[dict] | None:
    path = _likes_progress_path()
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        logger.warning("Corrupted likes progress file %s", path)
        return None


def clear_likes_progress() -> None:
    path = _likes_progress_path()
    if os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            logger.warning("Could not remove likes progress file %s", path)
