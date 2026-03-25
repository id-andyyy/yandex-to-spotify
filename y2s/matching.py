import logging
import re

import questionary
from rapidfuzz import fuzz
from unidecode import unidecode

from y2s.clients import get_spotify
from y2s.config import MATCH_AUTO_ALBUM, MATCH_AUTO_ARTIST, MATCH_AUTO_TITLE
from y2s.display import search_results_table, track_comparison_table
from y2s.logger import console
from y2s.models import MatchResult, UnifiedTrack
from y2s.rate_limiter import spotify_call

logger = logging.getLogger(__name__)

# Patterns to strip from titles/albums
_FEAT_RE = re.compile(r"\s*[\(\[](feat\.?|ft\.?|with)\s+[^\)\]]+[\)\]]", re.IGNORECASE)
_REMASTER_RE = re.compile(r"\s*[\(\[][^\)\]]*remaster[^\)\]]*[\)\]]", re.IGNORECASE)
_EXTRA_RE = re.compile(r"\s*[\(\[][^\)\]]*(?:deluxe|edition|bonus|expanded|anniversary)[^\)\]]*[\)\]]", re.IGNORECASE)
_PUNCT_RE = re.compile(r"[^\w\s]")


def _clean(text: str) -> str:
    """Strip tags and punctuation, but keep original script."""
    text = _FEAT_RE.sub("", text)
    text = _REMASTER_RE.sub("", text)
    text = _EXTRA_RE.sub("", text)
    text = _PUNCT_RE.sub("", text)
    return text.lower().strip()


def _compare(a: str, b: str) -> float:
    """Compare two strings, trying both original and transliterated forms."""
    a_clean = _clean(a)
    b_clean = _clean(b)
    a_latin = unidecode(a_clean)
    b_latin = unidecode(b_clean)
    # Try all combinations of sort/set ratio and original/transliterated
    candidates = [(a_clean, b_clean), (a_latin, b_latin), (a_latin, b_clean), (a_clean, b_latin)]
    return max(
        score
        for x, y in candidates
        for score in (fuzz.token_sort_ratio(x, y), fuzz.token_set_ratio(x, y))
    )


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


def search_spotify(query: str, limit: int = 5) -> list[UnifiedTrack]:
    sp = get_spotify()
    results = spotify_call("spotify_search", sp.search, q=query, type="track", limit=limit)
    tracks = []
    for item in results["tracks"]["items"]:
        artists = [a["name"] for a in item["artists"]]
        album = item["album"]
        year = None
        if album.get("release_date"):
            try:
                year = int(album["release_date"][:4])
            except ValueError:
                pass
        tracks.append(UnifiedTrack(
            title=item["name"],
            artists=artists,
            album=album["name"],
            year=year,
            duration_ms=item["duration_ms"],
            source="spotify",
            source_id=item["id"],
        ))
    logger.debug("Search '%s' returned %d results", query, len(tracks))
    return tracks


def match_track(yt: UnifiedTrack, mode: str) -> tuple[str | None, MatchResult | None]:
    """Returns (spotify_id or None, match_result or None)."""
    query = build_search_query(yt)
    candidates = search_spotify(query, limit=10)

    if not candidates:
        console.print(f"  [yellow]Ничего не найдено:[/] {yt.display_string}")
        return manual_search(yt)

    # Score all candidates, pick best
    scored = [(c, score_match(yt, c)) for c in candidates]
    scored.sort(key=lambda x: x[1].score, reverse=True)
    best_candidate, best_match = scored[0]

    # Auto mode: auto-accept high-confidence matches
    if mode == "auto" and best_match.auto_accepted:
        logger.info(
            "Auto-match %.0f%%: %s -> %s",
            best_match.score, yt.display_string,
            best_match.spotify_track.source_id,
        )
        console.print(
            f"  [green][Auto {best_match.score:.0f}%][/] "
            f"{yt.display_string}"
        )
        return best_match.spotify_track.source_id, best_match

    # Show comparison for manual confirmation
    console.print()
    console.print(track_comparison_table(best_match))

    accept = questionary.confirm("Принять совпадение?", default=True).ask()
    if accept is None:  # Ctrl+C
        raise KeyboardInterrupt
    if accept:
        return best_match.spotify_track.source_id, best_match

    return manual_search(yt)


def manual_search(yt: UnifiedTrack) -> tuple[str | None, MatchResult | None]:
    """Let user search manually or skip."""
    while True:
        query = questionary.text(
            "Поисковый запрос (пусто — пропустить):",
            default=f"{yt.artists[0] if yt.artists else ''} {yt.title}",
        ).ask()

        if query is None:  # Ctrl+C
            raise KeyboardInterrupt
        if not query.strip():
            console.print("  [yellow]Пропущено[/]")
            return None, None

        candidates = search_spotify(query, limit=5)
        if not candidates:
            console.print("  [yellow]Ничего не найдено. Попробуйте ещё.[/]")
            continue

        scored = [(c, score_match(yt, c).score) for c in candidates]
        console.print(search_results_table(scored, source_track=yt))

        choices = [f"{i+1}. {c.display_string}" for i, (c, _) in enumerate(scored)]
        choices.append("Искать ещё")
        choices.append("Пропустить")

        answer = questionary.select("Выберите трек:", choices=choices).ask()
        if answer is None:
            raise KeyboardInterrupt
        if answer == "Пропустить":
            console.print("  [yellow]Пропущено[/]")
            return None, None
        if answer == "Искать ещё":
            continue

        idx = int(answer.split(".")[0]) - 1
        selected = scored[idx][0]
        match = score_match(yt, selected)
        return selected.source_id, match
