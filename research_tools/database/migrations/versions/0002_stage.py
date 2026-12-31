"""Validate run stages and the presence of the selection reference."""
from alembic import op

revision = "0002_stage"
down_revision = "0001_catalog"


def upgrade():
    op.create_check_constraint(
        "runs_stage_upstream", "runs",
        "(stage IN ('run', 'select') AND upstream_run_id IS NULL) OR "
        "(stage = 'evaluate' AND upstream_run_id IS NOT NULL)",
    )


def downgrade():
    op.drop_constraint("runs_stage_upstream", "runs", type_="check")
