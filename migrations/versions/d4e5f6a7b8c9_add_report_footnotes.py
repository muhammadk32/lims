"""add report footnote fields to tests and categories

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-11-27
"""
from alembic import op
import sqlalchemy as sa


revision = 'd4e5f6a7b8c9'
down_revision = 'c3d4e5f6a7b8'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('tests', sa.Column('default_remarks', sa.Text(), nullable=True))
    op.add_column('tests', sa.Column('methodology_note', sa.Text(), nullable=True))
    op.add_column('tests', sa.Column('interpretation_note', sa.Text(), nullable=True))
    op.add_column('test_categories', sa.Column('report_note', sa.Text(), nullable=True))
    op.add_column(
        'test_categories',
        sa.Column(
            'report_note_apply_all',
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade():
    op.drop_column('test_categories', 'report_note_apply_all')
    op.drop_column('test_categories', 'report_note')
    op.drop_column('tests', 'interpretation_note')
    op.drop_column('tests', 'methodology_note')
    op.drop_column('tests', 'default_remarks')
