"""drop the previews of 30 seconds

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # What only had an excerpt is searched again. That includes versions chosen by hand, whose
    # full recording could not be loaded at the time.
    op.execute(
        "UPDATE tracks SET audio_source = NULL, audio_source_id = NULL, resolve_score = NULL, "
        "cached_path = NULL, resolve_state = 'pending' WHERE audio_source = 'deezer_preview'"
    )
    # The matching has become more generous, so earlier failures deserve another try.
    op.execute("UPDATE tracks SET resolve_state = 'pending' WHERE resolve_state = 'failed'")
    op.execute(
        "UPDATE tracks SET resolve_error = NULL, resolve_error_source = NULL, "
        "resolve_retryable = 0, cached_path = NULL WHERE is_preview = 1"
    )
    op.execute("DELETE FROM settings WHERE key = 'audio_chain' AND value = 'deezer_preview'")
    op.execute(
        "UPDATE settings SET value = replace(replace(value, ',deezer_preview', ''), "
        "'deezer_preview,', '') WHERE key = 'audio_chain'"
    )
    op.drop_column("tracks", "is_preview")


def downgrade() -> None:
    op.add_column(
        "tracks",
        sa.Column("is_preview", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
