"""Placeholder for a revision that was briefly deployed.

A build deployed on 22 December 2026 created a feedback table under this
revision ID. Databases that recorded the ID must still find it to upgrade,
so it is kept, and does nothing. 0011 removes the table where it exists.
"""

revision = "0010_feedback"
down_revision = "0009_scoring_policy"
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
