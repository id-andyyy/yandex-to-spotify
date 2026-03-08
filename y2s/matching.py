import logging
import re

from rapidfuzz import fuzz
from unidecode import unidecode

from y2s.config import MATCH_AUTO_ALBUM, MATCH_AUTO_ARTIST, MATCH_AUTO_TITLE
from y2s.models import MatchResult, UnifiedTrack

logger = logging.getLogger(__name__)

# Patterns to strip from titles/albums
_FEAT_RE = re.compile(r"\s*[\(\[](feat\.?|ft\.?|with)\s+[^\)\]]+[\)\]]", re.IGNORECASE)
_REMASTER_RE = re.compile(r"\s*[\(\[][^\)\]]*remaster[^\)\]]*[\)\]]", re.IGNORECASE)
_EXTRA_RE = re.compile(r"\s*[\(\[][^\)\]]*(?:deluxe|edition|bonus|expanded|anniversary)[^\)\]]*[\)\]]", re.IGNORECASE)
_PUNCT_RE = re.compile(r"[^\w\s]")


def _normalize(text: str) -> str:
    text = _FEAT_RE.sub("", text)
    text = _REMASTER_RE.sub("", text)
    text = _EXTRA_RE.sub("", text)
    text = _PUNCT_RE.sub("", text)
    text = unidecode(text)
    return text.lower().strip()


def _compare(a: str, b: str) -> float:
    return fuzz.token_sort_ratio(_normalize(a), _normalize(b))


def score_match(yandex: UnifiedTrack, spotify: UnifiedTrack) -> MatchResult:
    title_score = _compare(yandex.title, spotify.title)
    artist_score = _compare(yandex.artist_string, spotify.artist_string)
    # If Yandex album is missing, don't penalize — data gap, not mismatch
    if not yandex.album.strip():
        album_score = 100.0
    else:
        album_score = _compare(yandex.album, spotify.album)

    overall = title_score * 0.4 + artist_score * 0.4 + album_score * 0.2

    auto = (
        title_score >= MATCH_AUTO_TITLE
        and artist_score >= MATCH_AUTO_ARTIST
        and album_score >= MATCH_AUTO_ALBUM
    )

    logger.debug(
        "Score: title=%.0f artist=%.0f album=%.0f overall=%.0f auto=%s | %s - %s",
        title_score, artist_score, album_score, overall, auto,
        yandex.artist_string, yandex.title,
    )

    return MatchResult(
        yandex_track=yandex,
        spotify_track=spotify,
        score=overall,
        title_score=title_score,
        artist_score=artist_score,
        album_score=album_score,
        auto_accepted=auto,
    )


def _normalize_query(text: str) -> str:
    """Light normalization for search queries — strip feat/remaster tags but keep the rest."""
    text = _FEAT_RE.sub("", text)
    text = _REMASTER_RE.sub("", text)
    text = _EXTRA_RE.sub("", text)
    return text.strip()


def build_search_query(track: UnifiedTrack) -> str:
    title = _normalize_query(track.title)
    artist = _normalize_query(track.artists[0]) if track.artists else ""
    query = f"track:{title} artist:{artist}"
    logger.debug("Search query: %s", query)
    return query
