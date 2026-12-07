"""Separate curator review and external sharing from processing status."""
from alembic import op
import sqlalchemy as sa

revision = "c2d3e4f5a6b7"
down_revision = "b1c2d3e4f5a6"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("publications", sa.Column("review_status", sa.String(30), server_default="unreviewed", nullable=False))
    op.add_column("publications", sa.Column("external_sharing_allowed", sa.Boolean(), server_default=sa.false(), nullable=False))
    # Preserve historical author links; require comparison with original PDF.
    op.execute("UPDATE publications SET review_status = 'needs_review'")
    op.create_check_constraint("ck_publications_review_status", "publications", "review_status IN ('unreviewed', 'needs_review', 'verified')")


def downgrade():
    op.drop_constraint("ck_publications_review_status", "publications", type_="check")
    op.drop_column("publications", "external_sharing_allowed")
    op.drop_column("publications", "review_status")
