class Y2SError(Exception):
    """Base exception for y2s — already logged when raised."""


class AuthError(Y2SError):
    """Authentication failure (Spotify or Yandex)."""


class CacheError(Y2SError):
    """Cache I/O failure."""
