import base64
import io
import logging

import questionary
import requests
from PIL import Image

from y2s import cache
from y2s.clients import add_playlist_items, create_playlist, get_spotify, get_yandex
from y2s.display import (
    playlist_table,
    search_results_table,
    summary_panel,
    track_comparison_table,
)
from y2s.logger import console, log_error_with_id
from y2s.matching import build_search_query, score_match
from y2s.models import MatchResult, PlaylistInfo, UnifiedTrack
from y2s.rate_limiter import spotify_call, yandex_call

logger = logging.getLogger(__name__)

MAX_COVER_BYTES = 256_000  # Spotify limit for playlist cover


def _fetch_yandex_playlists() -> list[dict]:
    ym = get_yandex()
    user_playlists = yandex_call(ym.users_playlists_list)
    result = []
    for p in user_playlists:
        result.append({
            "name": p.title,
            "kind": p.kind,
            "tracks": p.track_count,
            "owner": str(p.owner.login if p.owner else "me"),
        })
    return result


def _parse_yandex_playlist(kind: int) -> PlaylistInfo:
    ym = get_yandex()
    uid = ym.me.account.uid
    playlist = yandex_call(ym.users_playlists, kind, uid)

    tracks: list[UnifiedTrack] = []
    if playlist.tracks:
        short_tracks = playlist.tracks
        # Fetch full track info
        track_ids = [f"{st.track_id}" for st in short_tracks if st.track_id]
        full_tracks = yandex_call(ym.tracks, track_ids)

        for t in full_tracks:
            artists = [a.name for a in (t.artists or []) if a.name]
            album_title = ""
            year = None
            if t.albums:
                album_title = t.albums[0].title or ""
                year = t.albums[0].year
            title = t.title or ""
            if getattr(t, "version", None):
                title = f"{title} ({t.version})"
            tracks.append(UnifiedTrack(
                title=title,
                artists=artists,
                album=album_title,
                year=year,
                duration_ms=t.duration_ms or 0,
                source="yandex",
                source_id=str(t.id),
            ))

    cover_url = None
    if playlist.cover and playlist.cover.uri:
        cover_url = f"https://{playlist.cover.uri.replace('%%', '600x600')}"
    elif playlist.og_image:
        cover_url = f"https://{playlist.og_image.replace('%%', '600x600')}"

    logger.info("Fetched Yandex playlist '%s' (%d tracks)", playlist.title, len(tracks))

    return PlaylistInfo(
        name=playlist.title or "Untitled",
        track_count=len(tracks),
        owner=str(playlist.owner.login if playlist.owner else "me"),
        source="yandex",
        source_id=str(kind),
        cover_url=cover_url,
        description=playlist.description or "",
        tracks=tracks,
    )


def _download_cover(url: str, kind: int) -> str | None:
    try:
        resp = requests.get(url, timeout=15)
        resp.raise_for_status()
        image_bytes = resp.content

        # Convert to JPEG and resize if needed
        img = Image.open(io.BytesIO(image_bytes))
        img = img.convert("RGB")

        # Compress to fit under 256KB
        quality = 95
        while quality >= 20:
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=quality)
            if buf.tell() <= MAX_COVER_BYTES:
                return cache.save_cover(kind, buf.getvalue())
            quality -= 10

        # Last resort: resize
        img = img.resize((300, 300), Image.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
        return cache.save_cover(kind, buf.getvalue())
    except Exception as e:
        log_error_with_id(logger, f"Could not download cover for playlist {kind}", e)
        return None


def _search_spotify(query: str, limit: int = 5) -> list[UnifiedTrack]:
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


def _match_track(yt: UnifiedTrack, mode: str) -> tuple[str | None, MatchResult | None]:
    """Returns (spotify_id or None, match_result or None)."""
    query = build_search_query(yt)
    candidates = _search_spotify(query, limit=10)

    if not candidates:
        console.print(f"  [yellow]Ничего не найдено:[/] {yt.display_string}")
        return _manual_search(yt)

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

    return _manual_search(yt)


def _manual_search(yt: UnifiedTrack) -> tuple[str | None, MatchResult | None]:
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

        candidates = _search_spotify(query, limit=5)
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


def run() -> None:
    console.print("\n[bold cyan]Копирование плейлиста: Yandex Music -> Spotify[/]\n")

    # Step 1: List Yandex playlists
    yandex_playlists = _fetch_yandex_playlists()
    if not yandex_playlists:
        console.print("[yellow]Плейлисты Yandex не найдены.[/]")
        return

    console.print(playlist_table(
        [{"name": p["name"], "tracks": p["tracks"], "owner": p["owner"]} for p in yandex_playlists],
        "Yandex Music",
    ))

    choices = [f"{i+1}. {p['name']} ({p['tracks']} tracks)" for i, p in enumerate(yandex_playlists)]
    answer = questionary.select("Выберите плейлист:", choices=choices).ask()
    if answer is None:
        return

    idx = int(answer.split(".")[0]) - 1
    selected = yandex_playlists[idx]
    kind = selected["kind"]

    # Step 2: Check cache
    used_cache = False
    if cache.has_cached_playlist(kind):
        use_cache = questionary.confirm("Найден кеш. Использовать?", default=True).ask()
        if use_cache is None:
            return
        if use_cache:
            playlist_info = cache.load_playlist(kind)
            console.print(f"  Загружено {playlist_info.track_count} треков из кеша")
            used_cache = True
        else:
            console.print("  Загрузка данных...")
            playlist_info = _parse_yandex_playlist(kind)
            cache.save_playlist(kind, playlist_info)
            cache.clear_match_progress(kind)
    else:
        console.print("  Загрузка данных...")
        playlist_info = _parse_yandex_playlist(kind)
        cache.save_playlist(kind, playlist_info)

    logger.info("Selected playlist '%s' with %d tracks", playlist_info.name, playlist_info.track_count)
    console.print(f"\n  Playlist: [bold]{playlist_info.name}[/] — {playlist_info.track_count} tracks\n")

    # Step 3: Choose matching mode
    mode = questionary.select(
        "Режим подбора:",
        choices=[
            "Auto (подтверждать только неточные совпадения)",
            "Вручную (подтверждать каждый трек)",
        ],
    ).ask()
    if mode is None:
        return
    mode = "auto" if mode.startswith("Auto") else "manual"

    console.print(
        "\n  [dim]Шаг 1:[/] Подбор треков (плейлист на Spotify ещё не создаётся)\n"
        "  [dim]Шаг 2:[/] Создание плейлиста и добавление треков\n"
    )

    # Step 4: Match tracks (with resume support)
    added_ids: list[str] = []
    added = 0
    skipped = 0
    errors = 0
    start_from = 0

    if used_cache:
        saved = cache.load_match_progress(kind)
        if saved:
            resume = questionary.confirm(
                f"Найден прогресс подбора ({len(saved)}/{playlist_info.track_count}). Продолжить?",
                default=True,
            ).ask()
            if resume is None:
                return
            if resume:
                start_from = len(saved)
                for entry in saved:
                    if entry["spotify_id"]:
                        added_ids.append(entry["spotify_id"])
                        added += 1
                    else:
                        skipped += 1
                console.print(
                    f"  Восстановлено: {added} найдено, {skipped} пропущено. "
                    f"Продолжаю с трека {start_from + 1}.\n"
                )
            else:
                cache.clear_match_progress(kind)

    progress_entries: list[dict] = []
    if start_from > 0:
        progress_entries = cache.load_match_progress(kind) or []
    interrupted = False

    try:
        for i in range(start_from, len(playlist_info.tracks)):
            yt = playlist_info.tracks[i]
            console.print(f"[dim][{i+1}/{playlist_info.track_count}][/] {yt.display_string}")
            try:
                spotify_id, match = _match_track(yt, mode)
                if spotify_id:
                    added_ids.append(spotify_id)
                    added += 1
                else:
                    skipped += 1
                progress_entries.append({"index": i, "spotify_id": spotify_id})
                cache.save_match_progress(kind, progress_entries)
            except KeyboardInterrupt:
                interrupted = True
                break
            except Exception as e:
                log_error_with_id(
                    logger, f"Failed to match: {yt.display_string}", e,
                    context={"track": yt.source_id},
                )
                errors += 1
                progress_entries.append({"index": i, "spotify_id": None})
                cache.save_match_progress(kind, progress_entries)
    except KeyboardInterrupt:
        interrupted = True

    if interrupted:
        done = len(progress_entries) + start_from
        console.print(
            f"\n[yellow]Прервано![/] Прогресс сохранён: {done}/{playlist_info.track_count}. "
            "Запустите снова для продолжения."
        )
        return

    # Step 5: Create playlist and add tracks
    if not added_ids:
        console.print("\n[yellow]Ни один трек не найден — плейлист не создан.[/]")
        logger.info("No tracks matched, skipping playlist creation")
    else:
        sp = get_spotify()
        new_playlist = spotify_call(
            "spotify_create",
            create_playlist,
            sp,
            playlist_info.name,
            public=False,
        )
        playlist_id = new_playlist["id"]
        logger.info("Created Spotify playlist '%s' (id=%s)", playlist_info.name, playlist_id)
        console.print(f"\n  Создан плейлист Spotify: [green]{playlist_info.name}[/]")

        # Upload cover
        if playlist_info.cover_url:
            cover_path = cache.get_cover_path(kind)
            if not cover_path:
                cover_path = _download_cover(playlist_info.cover_url, kind)

            if cover_path:
                try:
                    with open(cover_path, "rb") as f:
                        cover_b64 = base64.b64encode(f.read()).decode("utf-8")
                    spotify_call("spotify_cover", sp.playlist_upload_cover_image, playlist_id, cover_b64)
                    console.print("  [green]Обложка загружена[/]")
                except Exception as e:
                    log_error_with_id(logger, "Could not upload cover", e)

        # Add tracks in batches of 100
        logger.info("Adding %d tracks to playlist %s", len(added_ids), playlist_id)
        console.print(f"  Добавление {len(added_ids)} треков в плейлист...")
        sp_uris = [f"spotify:track:{tid}" for tid in added_ids]
        for batch_start in range(0, len(sp_uris), 100):
            batch = sp_uris[batch_start : batch_start + 100]
            spotify_call("spotify_write", add_playlist_items, sp, playlist_id, batch)

        console.print(f"\n  Playlist URL: [link]https://open.spotify.com/playlist/{playlist_id}[/link]")
        cache.clear_match_progress(kind)

    logger.info("Summary: added=%d skipped=%d errors=%d total=%d", added, skipped, errors, playlist_info.track_count)
    console.print()
    console.print(summary_panel(added=added, skipped=skipped, errors=errors, total=playlist_info.track_count))
