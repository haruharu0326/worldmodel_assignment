"""Immutable catalog schema, version 1."""
from pathlib import Path

from alembic import op

revision = "0001_catalog"
down_revision = None


def upgrade():
    for statement in Path(__file__).with_suffix(".sql").read_text("utf-8").split(";"):
        if statement.strip():
            op.execute(statement.strip())


def downgrade():
    raise RuntimeError("Refusing to remove experiment history. Use an empty test database.")
