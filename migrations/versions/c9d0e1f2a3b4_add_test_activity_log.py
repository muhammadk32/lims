"""add test_activity_log table

Revision ID: c9d0e1f2a3b4
Revises: b8c9d0e1f2a3
Create Date: 2026-12-01
"""
from alembic import op
import sqlalchemy as sa


revision = 'c9d0e1f2a3b4'
down_revision = 'b8c9d0e1f2a3'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'test_activity_log',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('order_item_id', sa.Integer(),
                  sa.ForeignKey('order_items.id', ondelete='CASCADE'),
                  nullable=False),
        sa.Column('action', sa.String(length=60), nullable=False),
        sa.Column('comments', sa.Text(), nullable=True),
        sa.Column('user_id', sa.Integer(),
                  sa.ForeignKey('users.id'), nullable=True),
        sa.Column('username', sa.String(length=80), nullable=True),
        sa.Column('ip_address', sa.String(length=45), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
    )
    op.create_index('ix_test_activity_log_order_item_id',
                    'test_activity_log', ['order_item_id'])


def downgrade():
    op.drop_index('ix_test_activity_log_order_item_id', 'test_activity_log')
    op.drop_table('test_activity_log')
