"""keep radio stations only

Revision ID: 0008
Revises: 0007
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def _owner() -> sa.Column:
    return sa.Column(
        "user_id",
        sa.Text(),
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
        server_default="local",
    )


def upgrade() -> None:
    op.create_table(
        "saved_stations",
        _owner(),
        sa.Column("station_id", sa.Text(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
    )
    op.execute(
        "INSERT INTO saved_stations (user_id, station_id, name, details) "
        "SELECT user_id, channel_id, name, details FROM saved_channels WHERE kind = 'radio'"
    )
    op.drop_table("saved_channels")


def downgrade() -> None:
    op.create_table(
        "saved_channels",
        _owner(),
        sa.Column("kind", sa.Text(), primary_key=True),
        sa.Column("channel_id", sa.Text(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
    )
    op.execute(
        "INSERT INTO saved_channels (user_id, kind, channel_id, name, details) "
        "SELECT user_id, 'radio', station_id, name, details FROM saved_stations"
    )
    op.drop_table("saved_stations")
