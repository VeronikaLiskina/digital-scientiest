"""Add laboratories and their many-to-many author memberships."""

from alembic import op
import sqlalchemy as sa


revision = "e7f8a9b0c1d2"
down_revision = "d6e7f8a9b0c1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "laboratories",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(255), nullable=False, unique=True),
    )
    op.create_table(
        "author_laboratories",
        sa.Column("author_id", sa.Integer(), sa.ForeignKey("authors.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("laboratory_id", sa.Integer(), sa.ForeignKey("laboratories.id", ondelete="CASCADE"), primary_key=True),
    )
    op.create_index("ix_author_laboratories_laboratory_id", "author_laboratories", ["laboratory_id"])


def downgrade() -> None:
    op.drop_table("author_laboratories")
    op.drop_table("laboratories")
