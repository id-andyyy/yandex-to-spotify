import logging

import questionary
from rich.progress import BarColumn, Progress, TextColumn, TimeRemainingColumn

from y2s import cache
from y2s.clients import get_playlist_items, get_spotify, save_to_library
from y2s.display import playlist_table, summary_panel
from y2s.logger import console, next_error_id
from y2s.rate_limiter import spotify_call

logger = logging.getLogger(__name__)


def _fetch_user_playlists() -> list[dict]:
    sp = get_spotify()
    playlists = []
    offset = 0
    while True:
        batch = spotify_call("spotify_search", sp.current_user_playlists, limit=50, offset=offset)
        for item in batch["items"]:
            playlists.append({
                "name": item["name"],
                "id": item["id"],
                "tracks": item["items"]["total"],
                "owner": item["owner"]["display_name"],
            })
        if batch["next"] is None:
            break
        offset += 50
    return playlists


def _fetch_playlist_tracks(playlist_id: str) -> list[dict]:
    sp = get_spotify()
    tracks = []
    offset = 0
    while True:
        batch = spotify_call("spotify_search", get_playlist_items, sp, playlist_id, offset=offset, limit=100)
        for item in batch["items"]:
            track = item.get("item")
            if track and track.get("id"):
                tracks.append(track)
        console.print(f"  Загружено {len(tracks)}/{batch['total']} треков...")
        if batch["next"] is None:
            break
        offset += 100
    return tracks


def run() -> None:
    console.print("\n[bold cyan]Лайк треков из плейлиста Spotify[/]\n")
    logger.info("Like tracks: started")

    playlists = _fetch_user_playlists()
    if not playlists:
        console.print("[yellow]Плейлисты не найдены.[/]")
        return

    console.print(playlist_table(playlists, "Spotify"))

    choices = [f"{i+1}. {p['name']} ({p['tracks']} tracks)" for i, p in enumerate(playlists)]
    answer = questionary.select("Выберите плейлист:", choices=choices).ask()
    if answer is None:
        return

    idx = int(answer.split(".")[0]) - 1
    selected = playlists[idx]
    playlist_id = selected["id"]

    logger.info("Selected playlist '%s' (id=%s, %d tracks)", selected["name"], playlist_id, selected["tracks"])
    console.print(f"\nЗагрузка треков из [bold]{selected['name']}[/]...")
    raw_tracks = _fetch_playlist_tracks(playlist_id)
    total = len(raw_tracks)
    console.print(f"Всего: {total} треков\n")

    # Reverse so that liked order matches playlist order
    raw_tracks = list(reversed(raw_tracks))

    # Check progress
    start_from = cache.load_like_progress(playlist_id)
    if start_from > 0:
        logger.info("Resuming from position %d/%d", start_from, total)
        console.print(f"[yellow]Продолжение с позиции {start_from + 1} ({start_from} уже лайкнуто)[/]\n")

    remaining = total - start_from
    if remaining <= 0:
        console.print("[green]Все треки уже лайкнуты![/]")
        cache.clear_like_progress(playlist_id)
        return

    sp = get_spotify()
    errors = 0

    try:
        with Progress(
            TextColumn("[bold]{task.description}"),
            BarColumn(),
            TextColumn("{task.completed}/{task.total}"),
            TimeRemainingColumn(),
            console=console,
        ) as progress:
            task = progress.add_task("Liking", total=total, completed=start_from)

            for i in range(start_from, total):
                track = raw_tracks[i]
                artist_names = ", ".join(a["name"] for a in track["artists"])
                track_name = track["name"]
                track_id = track["id"]

                try:
                    spotify_call("spotify_write", save_to_library, sp, [f"spotify:track:{track_id}"])
                    cache.save_like_progress(playlist_id, i + 1, total)
                    progress.update(task, advance=1)
                    album_name = track.get("album", {}).get("name", "")
                    display = f"{artist_names} — {track_name}"
                    if album_name:
                        display += f" ({album_name})"
                    progress.console.print(f"  [green]{display}[/]")
                except Exception as e:
                    errors += 1
                    error_id = next_error_id()
                    logger.error(
                        "[%s] Failed to like track: %s - %s (id=%s)",
                        error_id, artist_names, track_name, track_id,
                        exc_info=e,
                    )
                    progress.update(task, advance=1)
                    progress.console.print(
                        f"  [red]Error {error_id}:[/] {artist_names} — {track_name} — {e}"
                    )
                    cache.save_like_progress(playlist_id, i + 1, total)

    except KeyboardInterrupt:
        done = cache.load_like_progress(playlist_id)
        console.print(f"\n[yellow]Прервано![/] Прогресс сохранён: {done}/{total}. Запустите снова для продолжения.")
        return

    cache.clear_like_progress(playlist_id)
    logger.info("Like tracks completed: liked=%d errors=%d total=%d", total - errors, errors, total)
    console.print()
    console.print(summary_panel(added=total - errors, skipped=0, errors=errors, total=total))
