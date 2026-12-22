from alembic import context

from backend.db import get_engine
from backend.models import Base

with get_engine().connect() as connection:
    # SQLite cannot alter most constraints in place, batch mode rebuilds the table instead.
    context.configure(connection=connection, target_metadata=Base.metadata, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()
