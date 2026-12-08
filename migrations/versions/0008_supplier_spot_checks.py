"""owner spot-checks on supplier evidence

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-08
"""
from alembic import op
import sqlalchemy as sa


revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('supplier_findings') as b:
        b.add_column(sa.Column('spot_check', sa.String(length=8), nullable=False, server_default=''))
        b.add_column(sa.Column('spot_check_note', sa.Text(), nullable=False, server_default=''))
        b.add_column(sa.Column('spot_checked_at', sa.DateTime(timezone=True), nullable=True))


def downgrade():
    with op.batch_alter_table('supplier_findings') as b:
        b.drop_column('spot_checked_at')
        b.drop_column('spot_check_note')
        b.drop_column('spot_check')
