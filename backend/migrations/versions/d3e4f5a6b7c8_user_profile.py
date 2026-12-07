"""Add optional user profile fields."""
from alembic import op
import sqlalchemy as sa

revision = 'd3e4f5a6b7c8'
down_revision = 'c2d3e4f5a6b7'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('users', sa.Column('full_name', sa.String(255), nullable=True))
    op.add_column('users', sa.Column('position', sa.String(255), nullable=True))
    op.add_column('users', sa.Column('laboratory_id', sa.Integer(), nullable=True))
    op.create_foreign_key('fk_users_laboratory_id', 'users', 'laboratories', ['laboratory_id'], ['id'], ondelete='SET NULL')


def downgrade():
    op.drop_constraint('fk_users_laboratory_id', 'users', type_='foreignkey')
    op.drop_column('users', 'laboratory_id')
    op.drop_column('users', 'position')
    op.drop_column('users', 'full_name')
