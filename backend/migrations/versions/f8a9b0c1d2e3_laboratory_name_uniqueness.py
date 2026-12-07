"""Enforce laboratory name uniqueness across capitalization variants."""

from alembic import op
import sqlalchemy as sa


revision = "f8a9b0c1d2e3"
down_revision = "e7f8a9b0c1d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("uq_laboratories_name_lower", "laboratories", [sa.text("lower(name)")], unique=True)


def downgrade() -> None:
    op.drop_index("uq_laboratories_name_lower", table_name="laboratories")
