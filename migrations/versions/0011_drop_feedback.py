"""Drop the feedback table; feedback is sent by email now."""
from alembic import op

revision = "0011_drop_feedback"
down_revision = "0010_feedback"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("DROP TABLE IF EXISTS feedback")


def downgrade():
    pass
