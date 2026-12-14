"""add graphical result block fields to tests

Revision ID: g7h8i9j0k1l2
Revises: c9d0e1f2a3b4
Create Date: 2026-12-14
"""
from alembic import op
import sqlalchemy as sa


revision = 'g7h8i9j0k1l2'
down_revision = 'c9d0e1f2a3b4'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        'tests',
        sa.Column(
            'show_result_graph',
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.add_column('tests', sa.Column('clinical_description', sa.Text(), nullable=True))
    op.add_column('tests', sa.Column('reference_note', sa.Text(), nullable=True))


def downgrade():
    op.drop_column('tests', 'reference_note')
    op.drop_column('tests', 'clinical_description')
    op.drop_column('tests', 'show_result_graph')
