"""add resolved reference-range snapshot to results

Revision ID: h8i9j0k1l2m3
Revises: g7h8i9j0k1l2
Create Date: 2026-12-15
"""
from alembic import op
import sqlalchemy as sa


revision = 'h8i9j0k1l2m3'
down_revision = 'g7h8i9j0k1l2'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('results', sa.Column('reference_range', sa.String(200), nullable=True))
    op.add_column('results', sa.Column('ref_min', sa.Float(), nullable=True))
    op.add_column('results', sa.Column('ref_max', sa.Float(), nullable=True))


def downgrade():
    op.drop_column('results', 'ref_max')
    op.drop_column('results', 'ref_min')
    op.drop_column('results', 'reference_range')
