"""Add private chat ownership; preserve legacy history as unowned archive.

Revision ID: b1c2d3e4f5a6
Revises: a0b1c2d3e4f5
Create Date: 2026-12-02
"""

from alembic import op
import sqlalchemy as sa


revision = "b1c2d3e4f5a6"
down_revision = "a0b1c2d3e4f5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Deliberately do not assign old conversations to an arbitrary account.
    op.add_column("chats", sa.Column("owner_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_chats_owner_id_users", "chats", "users", ["owner_id"], ["id"],
        ondelete="RESTRICT",
    )
    op.create_index("ix_chats_owner_id", "chats", ["owner_id"])


def downgrade() -> None:
    op.drop_index("ix_chats_owner_id", table_name="chats")
    op.drop_constraint("fk_chats_owner_id_users", "chats", type_="foreignkey")
    op.drop_column("chats", "owner_id")
