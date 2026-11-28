"""add patient snapshot columns to orders

Each order now stores its own copy of patient demographics so edits to the
shared Patient record (or to another order) never rewrite history.
Existing orders are backfilled from their current patient row.

Revision ID: c3d4e5f6a7b8
Revises: b7c8d9e0f1a2
Create Date: 2026-11-26
"""
from alembic import op
import sqlalchemy as sa


revision = 'c3d4e5f6a7b8'
down_revision = 'b7c8d9e0f1a2'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('orders', sa.Column('patient_name', sa.String(120), nullable=True))
    op.add_column('orders', sa.Column('patient_age', sa.Integer(), nullable=True))
    op.add_column('orders', sa.Column('patient_age_value', sa.Integer(), nullable=True))
    op.add_column('orders', sa.Column('patient_age_unit', sa.String(10), nullable=True))
    op.add_column('orders', sa.Column('patient_dob', sa.Date(), nullable=True))
    op.add_column('orders', sa.Column('patient_gender', sa.String(10), nullable=True))
    op.add_column('orders', sa.Column('patient_phone', sa.String(30), nullable=True))
    op.add_column('orders', sa.Column('patient_email', sa.String(120), nullable=True))
    op.add_column('orders', sa.Column('patient_address', sa.Text(), nullable=True))
    op.add_column('orders', sa.Column('patient_blood_group', sa.String(5), nullable=True))

    # Backfill: freeze each existing order's demographics from its patient.
    bind = op.get_bind()
    orders = sa.table(
        'orders',
        sa.column('id', sa.Integer),
        sa.column('patient_id', sa.Integer),
        sa.column('patient_name', sa.String),
        sa.column('patient_age', sa.Integer),
        sa.column('patient_age_value', sa.Integer),
        sa.column('patient_age_unit', sa.String),
        sa.column('patient_dob', sa.Date),
        sa.column('patient_gender', sa.String),
        sa.column('patient_phone', sa.String),
        sa.column('patient_email', sa.String),
        sa.column('patient_address', sa.Text),
        sa.column('patient_blood_group', sa.String),
    )
    patients = sa.table(
        'patients',
        sa.column('id', sa.Integer),
        sa.column('full_name', sa.String),
        sa.column('age', sa.Integer),
        sa.column('age_value', sa.Integer),
        sa.column('age_unit', sa.String),
        sa.column('date_of_birth', sa.Date),
        sa.column('gender', sa.String),
        sa.column('phone', sa.String),
        sa.column('email', sa.String),
        sa.column('address', sa.Text),
        sa.column('blood_group', sa.String),
    )
    rows = bind.execute(
        sa.select(patients).where(patients.c.id.in_(
            sa.select(orders.c.patient_id)
        ))
    ).fetchall()
    by_id = {r.id: r for r in rows}
    for o in bind.execute(sa.select(orders.c.id, orders.c.patient_id)).fetchall():
        p = by_id.get(o.patient_id)
        if not p:
            continue
        bind.execute(
            orders.update()
            .where(orders.c.id == o.id)
            .values(
                patient_name=p.full_name,
                patient_age=p.age,
                patient_age_value=p.age_value,
                patient_age_unit=p.age_unit,
                patient_dob=p.date_of_birth,
                patient_gender=p.gender,
                patient_phone=p.phone,
                patient_email=p.email,
                patient_address=p.address,
                patient_blood_group=p.blood_group,
            )
        )


def downgrade():
    op.drop_column('orders', 'patient_blood_group')
    op.drop_column('orders', 'patient_address')
    op.drop_column('orders', 'patient_email')
    op.drop_column('orders', 'patient_phone')
    op.drop_column('orders', 'patient_gender')
    op.drop_column('orders', 'patient_dob')
    op.drop_column('orders', 'patient_age_unit')
    op.drop_column('orders', 'patient_age_value')
    op.drop_column('orders', 'patient_age')
    op.drop_column('orders', 'patient_name')
