"""add profile controls for order-based recommendations"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "profiles",
        sa.Column(
            "personalization_enabled", sa.Boolean(), server_default=sa.true(), nullable=False
        ),
    )
    op.add_column("profiles", sa.Column("personalization_reset_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column("profiles", "personalization_reset_at")
    op.drop_column("profiles", "personalization_enabled")
