import sqlite3
from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext

import backend
from backend import db
from backend.config import get_config
from backend.models import Base

ALEMBIC = Path(backend.__file__).with_name("alembic.ini")
OWNED = ("playlists", "playlist_items", "queue", "settings", "spotify_tokens")


def test_upgrade_keeps_existing_data(environment):
    command.upgrade(Config(ALEMBIC), "0001")
    connection = sqlite3.connect(get_config().database_path)
    connection.executescript("""
        INSERT INTO users VALUES ('local', NULL, 'Lokal', '2026-01-01'),
            ('late', 'l@x', 'L', '2026-03-01'), ('early', 'e@x', 'E', '2026-02-01');
        INSERT INTO tracks (id, spotify_id, title, artist, album, duration_ms, youtube_id,
                            resolve_score, resolve_state, created_at) VALUES
            (1, 'sp1', 'A', 'X', '', 1000, 'aaaaaaaaaaa', 90, 'ok', '2026-01-01'),
            (2, 'sp2', 'B', 'X', '', 1000, NULL, NULL, 'failed', '2026-01-01');
        INSERT INTO playlists (id, name, description, spotify_id, created_at, updated_at)
            VALUES (1, 'P', '', 'sppl', '2026-01-01', '2026-01-01');
        INSERT INTO playlist_items (playlist_id, track_id, position) VALUES (1, 1, 0), (1, 2, 1);
        INSERT INTO queue (track_id, position) VALUES (2, 0);
        INSERT INTO settings (key, value) VALUES ('proxy', 'http://p:1');
        INSERT INTO spotify_tokens (access_token, refresh_token, expires_at) VALUES ('a', 'r', 1);
    """)
    connection.commit()

    def rows(sql):
        return connection.execute(sql).fetchall()

    before = {name: rows(f"SELECT * FROM {name}") for name in OWNED[1:]}
    command.upgrade(Config(ALEMBIC), "head")

    assert {name: rows(f"SELECT * FROM {name}") for name in OWNED[1:]} == before
    for name in OWNED:
        assert rows(f"SELECT DISTINCT user_id FROM {name}") == [("local",)]
    assert rows("SELECT id, role FROM users ORDER BY id") == [
        ("early", "admin"),
        ("late", "user"),
        ("local", "admin"),
    ]
    assert rows(
        "SELECT source, source_id, audio_source, audio_source_id, resolve_retryable "
        "FROM tracks ORDER BY id"
    ) == [("spotify", "sp1", "youtube", "aaaaaaaaaaa", 0), ("spotify", "sp2", None, None, 1)]
    assert rows("SELECT name, source, source_id FROM playlists") == [("P", "spotify", "sppl")]
    connection.close()


def test_migrations_match_the_models(environment):
    db.run_migrations()
    with db.get_engine().connect() as connection:
        context = MigrationContext.configure(connection)
        assert compare_metadata(context, Base.metadata) == []
