"""neutral metadata sources, audio sources, roles and invites

Columns are added in place. Rebuilding `users` or `tracks` in batch mode would drop the old
table, and with it every row that references it.

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("role", sa.Text(), server_default="user", nullable=False))
    op.execute("UPDATE users SET role = 'admin' WHERE id = 'local'")
    op.execute(
        "UPDATE users SET role = 'admin' WHERE id = "
        "(SELECT id FROM users WHERE id != 'local' ORDER BY created_at, id LIMIT 1)"
    )

    op.add_column(
        "tracks", sa.Column("source", sa.Text(), server_default="spotify", nullable=False)
    )
    op.add_column("tracks", sa.Column("source_id", sa.Text()))
    op.add_column("tracks", sa.Column("audio_source", sa.Text()))
    op.add_column("tracks", sa.Column("audio_source_id", sa.Text()))
    op.add_column("tracks", sa.Column("resolve_error_source", sa.Text()))
    op.add_column(
        "tracks",
        sa.Column("resolve_retryable", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.execute("UPDATE tracks SET source_id = spotify_id")
    op.execute(
        "UPDATE tracks SET audio_source = 'youtube', audio_source_id = youtube_id "
        "WHERE youtube_id IS NOT NULL"
    )
    # There are more sources to ask now, so earlier failures are worth another try.
    op.execute("UPDATE tracks SET resolve_retryable = 1 WHERE resolve_state = 'failed'")
    op.create_index("ix_tracks_source", "tracks", ["source", "source_id"], unique=True)

    op.add_column("playlists", sa.Column("source", sa.Text()))
    op.add_column("playlists", sa.Column("source_id", sa.Text()))
    op.execute(
        "UPDATE playlists SET source = 'spotify', source_id = spotify_id "
        "WHERE spotify_id IS NOT NULL"
    )

    op.create_table(
        "invites",
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("created_by", sa.Text(), server_default="local", nullable=False),
        sa.Column("used_by", sa.Text()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("used_at", sa.DateTime()),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["used_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("code"),
    )
    op.create_table(
        "downloads",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Text(), server_default="local", nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("downloads")
    op.drop_table("invites")
    op.drop_column("playlists", "source_id")
    op.drop_column("playlists", "source")
    op.drop_index("ix_tracks_source", table_name="tracks")
    for column in (
        "resolve_retryable",
        "resolve_error_source",
        "audio_source_id",
        "audio_source",
        "source_id",
        "source",
    ):
        op.drop_column("tracks", column)
    op.drop_column("users", "role")
