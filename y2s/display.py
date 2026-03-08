from rich.panel import Panel
from rich.table import Table

from y2s.models import MatchResult, UnifiedTrack


def track_comparison_table(match: MatchResult) -> Table:
    yt = match.yandex_track
    st = match.spotify_track

    table = Table(title="Сравнение треков", show_header=True, title_style="bold cyan")
    table.add_column("Поле", style="bold", width=10)
    table.add_column("Yandex", width=28)
    table.add_column("Spotify", width=28)
    table.add_column("%", justify="right", width=5)

    table.add_row("Название", yt.title, st.title if st else "—", f"{match.title_score:.0f}")
    table.add_row("Исполн.", yt.artist_string, st.artist_string if st else "—", f"{match.artist_score:.0f}")
    table.add_row("Альбом", yt.album, st.album if st else "—", f"{match.album_score:.0f}")
    table.add_row("Год", str(yt.year or "—"), str(st.year or "—") if st else "—", "")
    table.add_row("Длит.", yt.duration_str, st.duration_str if st else "—", "")
    table.add_row("Итого", "", "", f"[bold]{match.score:.0f}[/]")

    return table


def search_results_table(
    tracks: list[tuple[UnifiedTrack, float]],
    source_track: UnifiedTrack | None = None,
) -> Table:
    subtitle = None
    if source_track:
        subtitle = (
            f"Оригинал: {source_track.display_string} "
            f"[{source_track.duration_str}, {source_track.year or '?'}]"
        )

    table = Table(
        title="Результаты поиска",
        caption=subtitle,
        show_header=True,
        title_style="bold cyan",
    )
    table.add_column("#", justify="right", width=3)
    table.add_column("Название", no_wrap=False)
    table.add_column("Исполнитель", no_wrap=False)
    table.add_column("Альбом", no_wrap=False)
    table.add_column("Год", justify="right", width=5)
    table.add_column("Длит.", justify="right", width=8)
    table.add_column("Совп.", justify="right", width=6)

    for i, (track, score) in enumerate(tracks, 1):
        table.add_row(
            str(i),
            track.title,
            track.artist_string,
            track.album,
            str(track.year or "—"),
            track.duration_str,
            f"{score:.0f}%",
        )

    return table


def playlist_table(playlists: list[dict], source: str) -> Table:
    table = Table(title=f"Плейлисты {source}", show_header=True, title_style="bold cyan")
    table.add_column("#", justify="right", width=3)
    table.add_column("Название", width=35)
    table.add_column("Треки", justify="right", width=7)
    table.add_column("Владелец", width=20)

    for i, p in enumerate(playlists, 1):
        table.add_row(str(i), _truncate(p["name"], 35), str(p["tracks"]), _truncate(p["owner"], 20))

    return table


def summary_panel(added: int, skipped: int, errors: int, total: int) -> Panel:
    text = (
        f"[green]Добавлено:[/] {added}  "
        f"[yellow]Пропущено:[/] {skipped}  "
        f"[red]Ошибки:[/] {errors}  "
        f"[bold]Всего:[/] {total}"
    )
    return Panel(text, title="Итоги", border_style="bold")


def _truncate(text: str, max_len: int) -> str:
    if len(text) <= max_len:
        return text
    return text[: max_len - 3] + "..."
