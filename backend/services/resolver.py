"""Matching of catalogue tracks to YouTube videos and SoundCloud uploads."""

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from backend.services.youtube import NetworkSettings, Video, search_sounds, search_videos

ACCEPT_SCORE = 55
CANDIDATE_COUNT = 5
# For the second search, when the first one found nothing suitable.
WIDE_COUNT = 15
# For tracks whose length is unknown, so that a full album does not pass as a song.
MAX_SONG_SECONDS = 15 * 60

_FEATURING = re.compile(r"[(\[]\s*(?:feat|ft|featuring|with)\b.*?[)\]]", re.IGNORECASE)
_VARIANT = re.compile(
    r"\b(live|cover|remix|karaoke|instrumental|nightcore|sped up|slowed|8d|tribute|reaction"
    r"|acoustic|piano|mashup|bootleg|medley|bass boosted|type beat)\b"
)
# These are other songs or productions, while a live recording still is the same song.
_OTHER_SONG = re.compile(
    r"\b(cover|remix|karaoke|instrumental|nightcore|sped up|slowed|8d|tribute|reaction"
    r"|piano|mashup|bootleg|medley|bass boosted|type beat|full album|tutorial|lesson)\b"
)
_ADDITION = re.compile(r"\s*[(\[][^)\]]*[)\]]|\s+-\s+.*$")


class Searchable(Protocol):
    """The part of a track that matching needs. Fits database rows and `TrackMeta`."""

    title: str
    artist: str
    duration_ms: int
    isrc: str | None


@dataclass(frozen=True)
class Candidate:
    video: Video
    # None means rejected: the length differs too much to be the same recording.
    score: float | None
    isrc_match: bool

    @property
    def rank(self) -> tuple[bool, bool, float]:
        accepted = self.score is not None and self.score >= ACCEPT_SCORE
        score = self.score if self.score is not None else -1.0
        return accepted, accepted and self.isrc_match, score


def normalize(text: str) -> str:
    """Lower-case, strip accents and reduce punctuation to single spaces."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    plain = re.sub(r"['’`]", "", plain)
    return " ".join(re.sub(r"[^\w]+|_", " ", plain).split())


def channel_matches_artist(channel: str, artist: str) -> bool:
    channel_words = f" {normalize(channel)} "
    channel_compact = channel_words.replace(" ", "")
    for name in (artist, *artist.split(", ")):
        words = normalize(name)
        if not words:
            continue
        if f" {words} " in channel_words:
            return True
        # Matches names such as "TaylorSwiftVEVO", short names would hit by accident.
        compact = words.replace(" ", "")
        if len(compact) >= 5 and compact in channel_compact:
            return True
    return False


def score_video(track: Searchable, video: Video) -> float | None:
    if not video.duration_s:
        return None
    score = 0.0
    if track.duration_ms:
        deviation = abs(video.duration_s - track.duration_ms / 1000)
        if deviation > 10:
            return None
        if deviation <= 2:
            score += 40
        elif deviation <= 5:
            score += 20
    elif video.duration_s <= MAX_SONG_SECONDS:
        # Nothing to compare with, so title and artist have to decide.
        score += 40
    else:
        return None

    if channel_matches_artist(video.channel, track.artist):
        score += 30

    wanted = set(normalize(_FEATURING.sub("", track.title)).split())
    video_title = normalize(video.title)
    if wanted:
        score += 20 * len(wanted & set(video_title.split())) / len(wanted)

    if "official audio" in video_title or normalize(video.channel).endswith(" topic"):
        score += 10

    # Naming the variant in the track title makes any variant marker legitimate.
    if _VARIANT.search(video_title) and not _VARIANT.search(normalize(track.title)):
        score -= 15
    return round(score, 1)


def _ranked(track: Searchable, videos: dict[str, Video], isrc_ids: set[str]) -> list[Candidate]:
    candidates = [
        Candidate(video, score_video(track, video), video.id in isrc_ids)
        for video in videos.values()
    ]
    return sorted(candidates, key=lambda c: c.rank, reverse=True)


def find_candidates(track: Searchable, network: NetworkSettings) -> list[Candidate]:
    """Search YouTube and return candidates, best first."""
    by_isrc = search_videos(f'"{track.isrc}"', CANDIDATE_COUNT, network) if track.isrc else []
    by_name = search_videos(f"{track.artist} - {track.title}", CANDIDATE_COUNT, network)
    isrc_ids = {video.id for video in by_isrc}
    videos = {video.id: video for video in (*by_name, *by_isrc)}
    candidates = _ranked(track, videos, isrc_ids)
    if best_match(candidates) is None:
        plain_title = _FEATURING.sub("", track.title).strip()
        query = f"{track.artist.split(', ')[0]} - {plain_title} audio"
        for video in search_videos(query, WIDE_COUNT, network):
            videos.setdefault(video.id, video)
        candidates = _ranked(track, videos, isrc_ids)
    return candidates


def find_sounds(track: Searchable, network: NetworkSettings) -> list[Candidate]:
    """Search SoundCloud and return candidates, best first."""
    sounds = search_sounds(f"{track.artist} {track.title}", WIDE_COUNT, network)
    candidates = [Candidate(sound, score_video(track, sound), False) for sound in sounds]
    return sorted(candidates, key=lambda c: c.rank, reverse=True)


def loose_score(track: Searchable, video: Video) -> float | None:
    """Rate a recording when none fits exactly. Always below `ACCEPT_SCORE`.

    It has to be the same song by the same artist, but may be a music video with an intro, a
    different cut or a live recording.
    """
    if not video.duration_s:
        return None
    title = _ADDITION.sub("", track.title).strip() or track.title
    video_title = normalize(video.title)
    wanted = set(normalize(title).split())
    if not wanted or len(wanted & set(video_title.split())) / len(wanted) < 0.75:
        return None
    by_artist = channel_matches_artist(video.channel, track.artist)
    if not by_artist and not channel_matches_artist(video.title, track.artist):
        return None
    full_title = normalize(track.title)
    if set(_OTHER_SONG.findall(video_title)) != set(_OTHER_SONG.findall(full_title)):
        return None

    # Whatever else differs, a studio recording from the artist beats uploads by others.
    score = 54.0 if by_artist else 36.0
    if bool(_VARIANT.search(video_title)) != bool(_VARIANT.search(full_title)):
        score -= 20
    seconds = track.duration_ms / 1000
    if not seconds:
        return score if video.duration_s <= MAX_SONG_SECONDS else None
    if not 0.6 * seconds <= video.duration_s <= 2 * seconds + 60:
        return None
    return round(score - min(15, abs(video.duration_s - seconds) / 4), 1)


def find_loose(
    track: Searchable, search: Callable[[str], list[Video]], known: list[Candidate]
) -> list[Candidate]:
    """Last resort: search more widely and take what `loose_score` lets through, best first."""
    artist = track.artist.split(", ")[0]
    videos = {candidate.video.id: candidate.video for candidate in known}
    titles = (_FEATURING.sub("", track.title).strip(), _ADDITION.sub("", track.title).strip())
    for title in dict.fromkeys(title for title in titles if title):
        for video in search(f"{artist} {title}"):
            videos[video.id] = video
    scored = ((video, loose_score(track, video)) for video in videos.values())
    candidates = [Candidate(video, score, False) for video, score in scored if score is not None]
    return sorted(candidates, key=lambda c: c.score or 0, reverse=True)


def best_match(candidates: list[Candidate]) -> Candidate | None:
    if candidates and candidates[0].rank[0]:
        return candidates[0]
    return None
