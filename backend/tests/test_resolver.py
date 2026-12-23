import pytest

from backend.models import Track
from backend.services import resolver
from backend.services.resolver import ACCEPT_SCORE, loose_score, score_video
from backend.services.youtube import NetworkSettings, Video


def track(title="Hello", artist="Adele", seconds=295, isrc=None):
    return Track(title=title, artist=artist, duration_ms=seconds * 1000, isrc=isrc)


@pytest.mark.parametrize(
    ("video", "expected"),
    [
        (Video("x", "Hello", "Adele - Topic", 295), 100),
        (Video("x", "Adele - Hello", "AdeleVEVO", 299), 70),
        (Video("x", "Adele - Hello", "Adele", 303), 50),
        (Video("x", "Hello", "Adele - Topic", 306), None),
        (Video("x", "Hello", "Adele - Topic", None), None),
        (Video("x", "Adele - Hello (Live)", "Fan", 295), 45),
        (Video("x", "Adele - Hello (Official Audio)", "Fan", 295), 70),
    ],
)
def test_scoring(video, expected):
    assert score_video(track(), video) == expected


def test_variant_named_in_track_title_is_not_penalized():
    live = track(title="Hello - Live")
    assert score_video(live, Video("x", "Hello Live", "Adele", 295)) == 90


def test_artist_with_comma_and_accents():
    video = Video("x", "EARFQUAKE", "Tyler, The Creator", 190)
    assert score_video(track("EARFQUAKE", "Tyler, The Creator", 190), video) == 90
    video = Video("x", "Halo", "Beyonce", 260)
    assert score_video(track("Halo", "Beyoncé", 260), video) == 90


def test_short_artist_name_needs_a_whole_word():
    assert score_video(track("One", "U2", 276), Video("x", "One", "Menu2go", 276)) == 60


def test_isrc_hit_wins_only_when_acceptable(monkeypatch):
    good = Video("isrc", "Hello", "Adele", 295)
    better = Video("name", "Hello", "Adele - Topic", 295)
    unrelated = Video("isrc", "Something else", "Nobody", 100)
    results = {"isrc": [good], "name": [better]}
    monkeypatch.setattr(
        resolver, "search_videos", lambda q, n, _: results["isrc" if "GB1" in q else "name"]
    )
    find = lambda: resolver.find_candidates(track(isrc="GB1"), NetworkSettings())  # noqa: E731
    assert resolver.best_match(find()).video is good
    results["isrc"] = [unrelated]
    assert resolver.best_match(find()).video is better
    results["name"] = []
    assert resolver.best_match(find()) is None


@pytest.mark.parametrize(
    ("video", "accepted"),
    [
        (Video("x", "Adele - Hello (Official Music Video)", "AdeleVEVO", 367), True),
        (Video("x", "Adele - Hello (Lyrics)", "Fan", 320), True),
        (Video("x", "Adele - Hello (Live at the BBC)", "BBC", 340), True),
        (Video("x", "Hello", "Fan", 295), False),
        (Video("x", "Adele - Hello (Karaoke)", "Fan", 295), False),
        (Video("x", "Adele - Hello (Remix)", "Fan", 295), False),
        (Video("x", "Adele - Skyfall", "Adele", 295), False),
        (Video("x", "Adele - Hello", "Adele", 40), False),
        (Video("x", "Adele - Hello 10 hours", "Fan", 36000), False),
    ],
)
def test_loose_scoring(video, accepted):
    score = loose_score(track(), video)
    assert (score is not None) == accepted
    assert score is None or 0 < score < ACCEPT_SCORE


def test_unknown_length():
    unknown = track(seconds=0)
    assert score_video(unknown, Video("x", "Hello", "Adele - Topic", 295)) == 100
    assert score_video(unknown, Video("x", "Hello", "Adele - Topic", 3600)) is None
