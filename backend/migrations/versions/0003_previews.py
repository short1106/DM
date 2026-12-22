"""mark tracks that only play as a preview

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tracks",
        sa.Column("is_preview", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    # Saved orders date from before there was a last resort.
    op.execute(
        "UPDATE settings SET value = value || ',deezer_preview' "
        "WHERE key = 'audio_chain' AND value != '' AND value NOT LIKE '%deezer_preview%'"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE tracks SET audio_source = NULL, audio_source_id = NULL, resolve_state = 'pending' "
        "WHERE audio_source = 'deezer_preview'"
    )
    op.execute(
        "UPDATE settings SET value = replace(value, ',deezer_preview', '') "
        "WHERE key = 'audio_chain'"
    )
    op.drop_column("tracks", "is_preview")
