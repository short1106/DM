"""search again for tracks without a version

Revision ID: 0005
Revises: 0004
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # There is a second, more generous search now, so earlier failures deserve another try.
    op.execute(
        "UPDATE tracks SET resolve_state = 'pending', resolve_error = NULL, "
        "resolve_error_source = NULL, resolve_retryable = 0 WHERE resolve_state = 'failed'"
    )


def downgrade() -> None:
    pass
