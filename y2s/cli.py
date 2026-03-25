import logging

import questionary
from rich.panel import Panel

from y2s import __version__
from y2s.clients import get_spotify, get_yandex
from y2s.config import validate_spotify, validate_yandex
from y2s.exceptions import Y2SError
from y2s.logger import console, log_error_with_id, setup_logging

logger = logging.getLogger(__name__)


def main() -> None:
    log_path = setup_logging()
    logger.info("Y2S v%s started", __version__)

    console.print(Panel(
        f"[bold]Y2S[/] — Yandex Music to Spotify  v{__version__}",
        border_style="cyan",
    ))
    console.print(f"  [dim]Log: {log_path}[/]\n")

    try:
        # Auth upfront
        if not validate_spotify() or not validate_yandex():
            return
        console.print("  Подключение...")
        get_spotify()
        get_yandex()
        console.print()

        action = questionary.select(
            "Что будем делать?",
            choices=[
                "Скопировать плейлист (Yandex -> Spotify)",
                "Перенести лайки (Yandex -> Spotify)",
                "Выход",
            ],
        ).ask()

        if action is None or action == "Выход":
            logger.info("Session ended")
            return

        logger.info("Action selected: %s", action)

        if action.startswith("Скопировать"):
            from y2s.features.copy_playlist import run
            run()

        elif action.startswith("Перенести"):
            from y2s.features.like_tracks import run
            run()

        logger.info("Session ended")

    except KeyboardInterrupt:
        console.print("\n[dim]Пока![/]")
        logger.info("Interrupted by user")
    except Y2SError:
        # Already logged at the point of raise
        pass
    except Exception as exc:
        log_error_with_id(logger, str(exc), exc)
