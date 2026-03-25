import logging
import time

from spotipy.exceptions import SpotifyException

from y2s.config import (
    RATE_SPOTIFY_COVER,
    RATE_SPOTIFY_CREATE,
    RATE_SPOTIFY_LIKE,
    RATE_SPOTIFY_SEARCH,
    RATE_SPOTIFY_WRITE,
    RATE_YANDEX,
)
from y2s.logger import console

logger = logging.getLogger(__name__)

# Category -> base delay
_BASE_DELAYS: dict[str, float] = {
    "spotify_search": RATE_SPOTIFY_SEARCH,
    "spotify_write": RATE_SPOTIFY_WRITE,
    "spotify_create": RATE_SPOTIFY_CREATE,
    "spotify_cover": RATE_SPOTIFY_COVER,
    "spotify_like": RATE_SPOTIFY_LIKE,
    "yandex": RATE_YANDEX,
}

_current_delays: dict[str, float] = dict(_BASE_DELAYS)
_last_call: dict[str, float] = {}

MAX_RETRIES = 3
MAX_RETRY_AFTER = 30  # Cap Retry-After to 30 seconds


def _wait(category: str) -> None:
    delay = _current_delays.get(category, 1.0)
    last = _last_call.get(category, 0)
    elapsed = time.time() - last
    if elapsed < delay:
        time.sleep(delay - elapsed)


def _record(category: str) -> None:
    _last_call[category] = time.time()


def spotify_call(category: str, fn, *args, **kwargs):
    logger.debug("%s -> %s", category, fn.__name__)
    for attempt in range(1, MAX_RETRIES + 1):
        _wait(category)
        try:
            result = fn(*args, **kwargs)
            _record(category)
            return result
        except SpotifyException as e:
            if e.http_status == 429:
                raw_retry = int(e.headers.get("Retry-After", 5))
                retry_after = min(raw_retry, MAX_RETRY_AFTER)
                logger.warning(
                    "Rate limited on %s (attempt %d/%d), Retry-After=%ds, waiting %ds",
                    category, attempt, MAX_RETRIES, raw_retry, retry_after,
                )
                console.print(
                    f"  [yellow]Лимит запросов![/] Ожидание {retry_after}с "
                    f"(попытка {attempt}/{MAX_RETRIES})"
                )
                time.sleep(retry_after)
                # Increase base delay by 50%
                _current_delays[category] = _current_delays.get(category, 1.0) * 1.5
                _record(category)
                if attempt == MAX_RETRIES:
                    logger.error("Rate limit exhausted for %s after %d retries", category, MAX_RETRIES)
                    raise
            else:
                raise


def yandex_call(fn, *args, **kwargs):
    logger.debug("yandex -> %s", fn.__name__)
    _wait("yandex")
    result = fn(*args, **kwargs)
    _record("yandex")
    return result
