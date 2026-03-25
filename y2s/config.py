import logging
import os

from dotenv import load_dotenv

from y2s.logger import console

logger = logging.getLogger(__name__)

# Load .env from project root
_env_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env")
load_dotenv(_env_path)
logger.debug("Loaded .env from %s", _env_path)

# Spotify
SPOTIFY_CLIENT_ID = os.getenv("CLIENT_ID", "")
SPOTIFY_CLIENT_SECRET = os.getenv("CLIENT_SECRET", "")
SPOTIFY_REDIRECT_URI = os.getenv("REDIRECT_URI", "http://127.0.0.1:8888/callback")

# Yandex Music
YANDEX_MUSIC_TOKEN = os.getenv("YANDEX_MUSIC_TOKEN", "")

logger.debug(
    "Credentials: CLIENT_ID=%s, CLIENT_SECRET=%s, YANDEX_MUSIC_TOKEN=%s",
    "set" if SPOTIFY_CLIENT_ID else "missing",
    "set" if SPOTIFY_CLIENT_SECRET else "missing",
    "set" if YANDEX_MUSIC_TOKEN else "missing",
)

# Rate limiting defaults (seconds)
RATE_SPOTIFY_SEARCH = 1.0
RATE_SPOTIFY_WRITE = 3.0
RATE_SPOTIFY_CREATE = 5.0
RATE_SPOTIFY_COVER = 5.0
RATE_SPOTIFY_LIKE = 2.0
RATE_YANDEX = 0.3

# Matching thresholds
MATCH_AUTO_TITLE = 85
MATCH_AUTO_ARTIST = 85
MATCH_AUTO_ALBUM = 60

# Cache directory
CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "cache")

# Spotify scopes
SPOTIFY_SCOPES = (
    "user-library-modify "
    "user-library-read "
    "playlist-read-private "
    "playlist-modify-private "
    "playlist-modify-public "
    "ugc-image-upload"
)


def validate_spotify() -> bool:
    if not SPOTIFY_CLIENT_ID or not SPOTIFY_CLIENT_SECRET:
        logger.warning("Spotify credentials missing")
        console.print("[red]Error:[/] SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET must be set in .env")
        return False
    return True


def validate_yandex() -> bool:
    if not YANDEX_MUSIC_TOKEN:
        logger.warning("Yandex Music token missing")
        console.print("[red]Error:[/] YANDEX_MUSIC_TOKEN must be set in .env")
        return False
    return True
