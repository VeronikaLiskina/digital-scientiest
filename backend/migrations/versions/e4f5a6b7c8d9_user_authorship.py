"""Separate account permissions from moderated scientific authorship."""
from alembic import op
import sqlalchemy as sa

revision = "e4f5a6b7c8d9"
down_revision = "d3e4f5a6b7c8"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("users", sa.Column("is_author", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("users", sa.Column("author_id", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_users_author", "users", "authors", ["author_id"], ["id"], ondelete="SET NULL")
    op.create_unique_constraint("uq_users_author_id", "users", ["author_id"])
    op.create_check_constraint("ck_users_author_intent", "users", "author_id IS NULL OR is_author")
    op.create_table(
        "authorship_claims",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("author_id", sa.Integer(), sa.ForeignKey("authors.id", ondelete="SET NULL")),
        sa.Column("author_name", sa.String(255), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("reason", sa.String(1000)),
        sa.Column("reviewer_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("status IN ('pending', 'approved', 'rejected', 'cancelled')", name="ck_authorship_claim_status"),
        sa.CheckConstraint("status != 'rejected' OR (reason IS NOT NULL AND length(trim(reason)) > 0)", name="ck_authorship_rejection_reason"),
    )
    op.create_index("ix_authorship_claims_user_id", "authorship_claims", ["user_id"])
    op.create_index("uq_authorship_pending_user", "authorship_claims", ["user_id"], unique=True, postgresql_where=sa.text("status = 'pending'"))


def downgrade():
    op.drop_table("authorship_claims")
    op.drop_constraint("ck_users_author_intent", "users", type_="check")
    op.drop_constraint("uq_users_author_id", "users", type_="unique")
    op.drop_constraint("fk_users_author", "users", type_="foreignkey")
    op.drop_column("users", "author_id")
    op.drop_column("users", "is_author")
