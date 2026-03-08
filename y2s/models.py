from dataclasses import dataclass, field


@dataclass
class UnifiedTrack:
    title: str
    artists: list[str]
    album: str
    year: int | None
    duration_ms: int
    source: str  # "yandex" or "spotify"
    source_id: str

    @property
    def artist_string(self) -> str:
        return ", ".join(self.artists)

    @property
    def display_string(self) -> str:
        s = f"{self.artist_string} — {self.title}"
        if self.album:
            s += f" ({self.album})"
        return s

    @property
    def duration_str(self) -> str:
        total_seconds = self.duration_ms // 1000
        minutes = total_seconds // 60
        seconds = total_seconds % 60
        return f"{minutes}:{seconds:02d}"


@dataclass
class MatchResult:
    yandex_track: UnifiedTrack
    spotify_track: UnifiedTrack | None
    score: float
    title_score: float
    artist_score: float
    album_score: float
    auto_accepted: bool


@dataclass
class PlaylistInfo:
    name: str
    track_count: int
    owner: str
    source: str  # "yandex" or "spotify"
    source_id: str
    cover_url: str | None = None
    description: str = ""
    tracks: list[UnifiedTrack] = field(default_factory=list)
