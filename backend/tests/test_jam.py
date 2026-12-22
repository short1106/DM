"""Listening together: one queue, one clock, several people."""

import threading
import time

import pytest

from backend.services import jams
from backend.tests.test_auth import bearer, jwks_url, signing_key, supabase, token  # noqa: F401


@pytest.fixture
def people(supabase, signing_key):  # noqa: F811
    return [
        bearer(token(signing_key, sub=name, email=f"{name}@example.com"))
        for name in ("host", "bea", "carl")
    ]


@pytest.fixture
def ids(supabase, people, environment):  # noqa: F811
    from backend.db import session_scope
    from backend.metadata import TrackMeta
    from backend.services.library import upsert_tracks

    metas = [TrackMeta("deezer", str(n), f"Lied {n}", "Testband", "", 1000) for n in range(1, 7)]
    with session_scope() as db:
        return [track.id for track in upsert_tracks(db, metas)]


@pytest.fixture
def clock():
    """Time that only moves when a test says so."""

    class Clock:
        now = 1000.0

    state = Clock()
    jams._service = jams.JamService(lambda: state.now)
    yield state
    jams.close_jams()


@pytest.fixture
def jam(supabase, people, ids, clock):  # noqa: F811
    """Host and Bea in a jam with three tracks, already playing."""
    host, bea, _ = people
    body = {"track_ids": ids[:3], "playing": True}
    started = supabase.post("/api/jam", json=body, headers=host).json()
    joined = supabase.post(f"/api/jam/join/{started['code'].lower()}", headers=bea)
    assert joined.status_code == 200
    return started


def show(client, who):
    return client.get("/api/jam", headers=who).json()


def do(client, who, action, **body):
    return client.post(f"/api/jam/{action}", json=body or None, headers=who).status_code


def test_everybody_sees_the_same(supabase, people, jam, clock, ids):  # noqa: F811
    host, bea, _ = people
    first = jam["entries"][0]["id"]
    # Nothing moves while the track is loading, the first device that is ready starts the clock.
    clock.now += 10
    assert (show(supabase, bea)["position"], show(supabase, bea)["started"]) == (0, False)
    assert do(supabase, bea, "ready", entry_id=first) == 204
    clock.now += 5
    do(supabase, host, "ready", entry_id=first)
    clock.now += 2
    views = [show(supabase, who) for who in (host, bea)]
    assert [view["position"] for view in views] == [7, 7]
    assert [view["is_host"] for view in views] == [True, False]
    assert [m["name"] for m in views[1]["members"]] == ["host", "bea"]
    assert [entry["track"]["id"] for entry in views[1]["entries"]] == ids[:3]


def test_pause_seek_and_resume(supabase, people, jam, clock):  # noqa: F811
    host, bea, _ = people
    first = jam["entries"][0]["id"]
    do(supabase, host, "ready", entry_id=first)
    clock.now += 30
    assert do(supabase, bea, "pause") == 204
    clock.now += 100
    assert (show(supabase, host)["position"], show(supabase, host)["playing"]) == (30, False)
    do(supabase, host, "seek", position=12.5)
    do(supabase, host, "play")
    do(supabase, host, "ready", entry_id=first)
    clock.now += 1
    assert show(supabase, bea)["position"] == 13.5


def test_track_ends_once_for_everybody(supabase, people, jam):  # noqa: F811
    host, bea, _ = people
    first, second, third = (entry["id"] for entry in jam["entries"])
    for who in (host, bea):
        assert do(supabase, who, "finished", entry_id=first) == 204
    view = show(supabase, host)
    assert (view["index"], view["playing"], view["started"]) == (1, True, False)
    do(supabase, host, "finished", entry_id=second)
    do(supabase, host, "finished", entry_id=third)
    assert (show(supabase, host)["index"], show(supabase, host)["playing"]) == (2, False)


def test_only_a_real_failure_skips(supabase, people, jam, ids):  # noqa: F811
    from backend.db import session_scope
    from backend.models import Track

    host = people[0]
    first = jam["entries"][0]["id"]
    do(supabase, host, "failed", entry_id=first)
    assert show(supabase, host)["index"] == 0
    with session_scope() as db:
        db.get(Track, ids[0]).resolve_state = "failed"
    do(supabase, host, "failed", entry_id=first)
    assert show(supabase, host)["index"] == 1


def test_queue_is_shared(supabase, people, jam, ids, environment):  # noqa: F811
    host, bea, _ = people

    def order():
        return [entry["track"]["id"] for entry in show(supabase, host)["entries"]]

    assert do(supabase, bea, "entries", track_ids=[ids[3]]) == 204
    assert do(supabase, bea, "entries", track_ids=[ids[4]], where="next") == 204
    assert order() == [ids[0], ids[4], ids[1], ids[2], ids[3]]
    assert do(supabase, host, "entries", track_ids=[ids[5]], where="now") == 204
    view = show(supabase, bea)
    assert view["entries"][view["index"]]["track"]["id"] == ids[5]
    assert do(supabase, bea, "entries", track_ids=[99999]) == 404

    last = view["entries"][-1]["id"]
    url = f"/api/jam/entries/{last}"
    assert supabase.patch(url, json={"to": 0}, headers=host).status_code == 204
    view = show(supabase, bea)
    # Moving things around does not change what plays.
    assert order()[0] == ids[3] and view["entries"][view["index"]]["track"]["id"] == ids[5]
    assert supabase.delete(url, headers=bea).status_code == 204
    assert ids[3] not in order()


def test_host_can_keep_the_controls(supabase, people, jam, ids):  # noqa: F811
    host, bea, _ = people
    change = {"guests_control": False}
    assert supabase.patch("/api/jam", json=change, headers=bea).status_code == 403
    assert supabase.patch("/api/jam", json=change, headers=host).status_code == 204
    assert not show(supabase, bea)["can_control"]
    first = jam["entries"][0]["id"]
    assert do(supabase, bea, "pause") == 403
    assert do(supabase, bea, "jump", entry_id=first) == 403
    assert do(supabase, bea, "entries", track_ids=[ids[3]], where="now") == 403
    assert supabase.delete(f"/api/jam/entries/{first}", headers=bea).status_code == 403
    # Adding is always fine, and so is taking back what one has added.
    assert do(supabase, bea, "entries", track_ids=[ids[3]]) == 204
    own = show(supabase, bea)["entries"][-1]
    assert own["mine"] and own["added_by"] == "bea"
    assert supabase.delete(f"/api/jam/entries/{own['id']}", headers=bea).status_code == 204


def test_leaving_and_ending(supabase, people, jam):  # noqa: F811
    host, bea, carl = people
    assert supabase.get("/api/jam", headers=carl).status_code == 204
    assert do(supabase, carl, "pause") == 404
    preview = supabase.get(f"/api/jam/invite/{jam['code']}", headers=carl).json()
    assert (preview["host"], preview["member_count"]) == ("host", 2)
    supabase.delete("/api/jam", headers=bea)
    assert supabase.get("/api/jam", headers=bea).status_code == 204
    assert len(show(supabase, host)["members"]) == 1
    supabase.delete("/api/jam", headers=host)
    assert supabase.post(f"/api/jam/join/{jam['code']}", headers=bea).status_code == 404


def test_silent_guests_disappear(supabase, people, jam, clock):  # noqa: F811
    host, bea, _ = people
    clock.now += jams.MEMBER_TIMEOUT + 1
    assert [m["name"] for m in show(supabase, host)["members"]] == ["host"]
    clock.now += jams.IDLE_SECONDS + 1
    assert supabase.get("/api/jam", headers=host).status_code == 204


def test_changes_arrive_right_away(supabase, people, jam):  # noqa: F811
    host, bea, _ = people
    version = show(supabase, bea)["version"]
    answers = []

    def wait():
        started = time.monotonic()
        view = supabase.get("/api/jam", params={"version": version}, headers=bea).json()
        answers.append((time.monotonic() - started, view["playing"]))

    waiting = threading.Thread(target=wait)
    waiting.start()
    time.sleep(0.5)
    assert not answers
    do(supabase, host, "pause")
    waiting.join(5)
    [(duration, playing)] = answers
    assert 0.4 < duration < 3 and playing is False
