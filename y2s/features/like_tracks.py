import logging

import questionary
from spotipy.exceptions import SpotifyException

from y2s import cache
from y2s.clients import get_spotify, get_yandex, save_to_library
from y2s.display import summary_panel
from y2s.logger import console, log_error_with_id
from y2s.matching import match_track
from y2s.models import UnifiedTrack
from y2s.rate_limiter import spotify_call, yandex_call

logger = logging.getLogger(__name__)

YANDEX_BATCH_SIZE = 200


def _fetch_yandex_liked_tracks() -> list[UnifiedTrack]:
    """Fetch all liked tracks from Yandex Music and convert to UnifiedTrack."""
    ym = get_yandex()
    console.print("  Загрузка лайков из Yandex Music...")

    likes = yandex_call(ym.users_likes_tracks)
    if not likes or not likes.tracks:
        return []

    track_ids = [f"{lt.track_id}" for lt in likes.tracks if lt.track_id]
    console.print(f"  Найдено {len(track_ids)} лайков, загрузка деталей...")

    tracks: list[UnifiedTrack] = []
    for batch_start in range(0, len(track_ids), YANDEX_BATCH_SIZE):
        batch_ids = track_ids[batch_start : batch_start + YANDEX_BATCH_SIZE]
        full_tracks = yandex_call(ym.tracks, batch_ids)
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
        console.print(f"  Загружено {len(tracks)}/{len(track_ids)} треков...")

    logger.info("Fetched %d liked tracks from Yandex Music", len(tracks))
    return tracks


def _build_likes_progress(
    yandex_tracks: list[UnifiedTrack],
    match_entries: list[dict],
) -> list[dict]:
    """Build likes progress from match results and yandex track metadata."""
    seen_ids: set[str] = set()
    entries = []
    for me in match_entries:
        sid = me["spotify_id"]
        if not sid or sid in seen_ids:
            continue
        seen_ids.add(sid)
        idx = me["index"]
        yt = yandex_tracks[idx]
        entries.append({
            "title": yt.title,
            "artists": ", ".join(yt.artists),
            "album": yt.album,
            "spotify_id": sid,
            "liked": False,
        })
    return entries


def run() -> None:
    console.print("\n[bold cyan]Перенос лайков: Yandex Music -> Spotify[/]\n")
    logger.info("Like tracks (Yandex->Spotify): started")

    # Step 1: Fetch or load Yandex liked tracks
    used_cache = False
    if cache.has_cached_liked_tracks():
        use_cache = questionary.confirm("Найден кеш лайков. Использовать?", default=True).ask()
        if use_cache is None:
            return
        if use_cache:
            yandex_tracks = cache.load_liked_tracks()
            console.print(f"  Загружено {len(yandex_tracks)} треков из кеша")
            used_cache = True
        else:
            yandex_tracks = _fetch_yandex_liked_tracks()
            cache.save_liked_tracks(yandex_tracks)
            cache.clear_match_progress("liked_tracks")
            cache.clear_likes_progress()
    else:
        yandex_tracks = _fetch_yandex_liked_tracks()
        if not yandex_tracks:
            console.print("[yellow]Лайки не найдены.[/]")
            return
        cache.save_liked_tracks(yandex_tracks)

    total = len(yandex_tracks)
    console.print(f"\n  Всего: [bold]{total}[/] лайков\n")

    # Step 2: Reverse so earliest-liked tracks are processed first
    yandex_tracks = list(reversed(yandex_tracks))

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
        "\n  [dim]Шаг 1:[/] Подбор треков на Spotify\n"
        "  [dim]Шаг 2:[/] Лайк найденных треков\n"
    )

    # Step 4: Match tracks (with resume from match_progress cache)
    matched_ids: list[str] = []
    matched = 0
    skipped = 0
    errors = 0
    start_from = 0

    if used_cache:
        saved = cache.load_match_progress("liked_tracks")
        if saved:
            resume = questionary.confirm(
                f"Найден прогресс подбора ({len(saved)}/{total}). Продолжить?",
                default=True,
            ).ask()
            if resume is None:
                return
            if resume:
                start_from = len(saved)
                for entry in saved:
                    if entry["spotify_id"]:
                        matched_ids.append(entry["spotify_id"])
                        matched += 1
                    else:
                        skipped += 1
                console.print(
                    f"  Восстановлено: {matched} найдено, {skipped} пропущено. "
                    f"Продолжаю с трека {start_from + 1}.\n"
                )
            else:
                cache.clear_match_progress("liked_tracks")
                cache.clear_likes_progress()

    progress_entries: list[dict] = []
    if start_from > 0:
        progress_entries = cache.load_match_progress("liked_tracks") or []
    interrupted = False

    try:
        for i in range(start_from, total):
            yt = yandex_tracks[i]
            console.print(f"[dim][{i+1}/{total}][/] {yt.display_string}")
            try:
                spotify_id, _match = match_track(yt, mode)
                if spotify_id:
                    matched_ids.append(spotify_id)
                    matched += 1
                else:
                    skipped += 1
                progress_entries.append({"index": i, "spotify_id": spotify_id})
                cache.save_match_progress("liked_tracks", progress_entries)
            except KeyboardInterrupt:
                interrupted = True
                break
            except SpotifyException as e:
                log_error_with_id(
                    logger, f"Spotify error during search: {yt.display_string}", e,
                    context={"track": yt.source_id},
                )
                console.print(
                    f"\n[red]Ошибка Spotify![/] Прогресс сохранён: {len(progress_entries)}/{total}. "
                    "Запустите снова для продолжения."
                )
                return
            except Exception as e:
                log_error_with_id(
                    logger, f"Failed to match: {yt.display_string}", e,
                    context={"track": yt.source_id},
                )
                errors += 1
                progress_entries.append({"index": i, "spotify_id": None})
                cache.save_match_progress("liked_tracks", progress_entries)
    except KeyboardInterrupt:
        interrupted = True

    if interrupted:
        done = len(progress_entries) + (start_from if not progress_entries else 0)
        console.print(
            f"\n[yellow]Прервано![/] Прогресс подбора сохранён: {done}/{total}. "
            "Запустите снова для продолжения."
        )
        return

    console.print(f"\n  Подбор завершён: [green]{matched}[/] найдено, "
                  f"[yellow]{skipped}[/] пропущено, [red]{errors}[/] ошибок\n")

    if not matched_ids:
        console.print("[yellow]Ни один трек не найден — нечего лайкать.[/]")
        logger.info("No tracks matched, nothing to like")
        cache.clear_match_progress("liked_tracks")
        cache.clear_likes_progress()
        cache.clear_liked_tracks_cache()
        return

    # Step 5: Like matched tracks on Spotify (with resume from likes_progress)
    likes_entries = cache.load_likes_progress()
    if likes_entries is None:
        likes_entries = _build_likes_progress(yandex_tracks, progress_entries)
        cache.save_likes_progress(likes_entries)

    to_like = [e for e in likes_entries if not e["liked"]]
    liked_count = sum(1 for e in likes_entries if e["liked"])
    like_total = liked_count + len(to_like)

    if not to_like:
        if liked_count > 0:
            console.print("[green]Все треки уже лайкнуты![/]")
        else:
            console.print("[yellow]Ни один трек не найден — нечего лайкать.[/]")
            logger.info("No tracks matched, nothing to like")
    else:
        if liked_count > 0:
            logger.info("Resuming liking: %d/%d already liked", liked_count, like_total)
            console.print(f"[yellow]Продолжение лайков ({liked_count} уже лайкнуто)[/]\n")

        sp = get_spotify()
        like_done = liked_count

        try:
            for entry in to_like:
                track_id = entry["spotify_id"]
                label = f"{entry['artists']} — {entry['title']}"
                try:
                    spotify_call("spotify_like", save_to_library, sp, [track_id])
                    entry["liked"] = True
                    like_done += 1
                    cache.save_likes_progress(likes_entries)
                    console.print(f"[dim][{like_done}/{like_total}][/] [green]✓[/] {label}")
                except Exception as e:
                    log_error_with_id(
                        logger, f"Failed to like track {track_id}", e,
                        context={"track_id": track_id},
                    )
                    console.print(f"[dim][{like_done}/{like_total}][/] [red]✗[/] {label}")
                    console.print(
                        f"\n[red]Ошибка![/] Прогресс сохранён: {like_done}/{like_total}. "
                        "Запустите снова для продолжения."
                    )
                    return

        except KeyboardInterrupt:
            done = sum(1 for e in likes_entries if e["liked"])
            console.print(
                f"\n[yellow]Прервано![/] Прогресс лайков сохранён: {done}/{like_total}. "
                "Запустите снова для продолжения."
            )
            return

    # Step 6: Completion — ask to clear cache
    console.print()
    clear = questionary.confirm("Очистить кеш лайков?", default=True).ask()
    if clear:
        cache.clear_liked_tracks_cache()
        cache.clear_match_progress("liked_tracks")
        cache.clear_likes_progress()
        console.print("  [dim]Кеш очищен[/]")

    logger.info("Like tracks completed: matched=%d skipped=%d errors=%d total=%d", matched, skipped, errors, total)
    console.print()
    console.print(summary_panel(added=matched, skipped=skipped, errors=errors, total=total))
