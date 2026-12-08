"""complaint source refs, research disclosures, enforced Claude API budget

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-08
"""
from alembic import op
import sqlalchemy as sa


revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('ai_usage',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('month', sa.String(length=7), nullable=False),
    sa.Column('actor', sa.String(length=64), nullable=False),
    sa.Column('purpose', sa.String(length=200), nullable=False),
    sa.Column('model', sa.String(length=64), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('estimate_micros', sa.Integer(), nullable=False),
    sa.Column('actual_micros', sa.Integer(), nullable=True),
    sa.Column('input_tokens', sa.Integer(), nullable=True),
    sa.Column('output_tokens', sa.Integer(), nullable=True),
    sa.Column('cache_write_tokens', sa.Integer(), nullable=True),
    sa.Column('cache_read_tokens', sa.Integer(), nullable=True),
    sa.Column('ledger_id', sa.Integer(), nullable=True),
    sa.Column('note', sa.Text(), nullable=False),
    sa.ForeignKeyConstraint(['ledger_id'], ['ledger.id'], name='fk_ai_usage_ledger_id'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('ai_usage', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_ai_usage_month'), ['month'], unique=False)
    with op.batch_alter_table('complaints', schema=None) as batch_op:
        batch_op.add_column(sa.Column('source_ref', sa.Text(), server_default='', nullable=False))
    with op.batch_alter_table('creative_research', schema=None) as batch_op:
        batch_op.add_column(sa.Column('disclosures', sa.JSON(), server_default='[]', nullable=False))


def downgrade():
    with op.batch_alter_table('creative_research', schema=None) as batch_op:
        batch_op.drop_column('disclosures')
    with op.batch_alter_table('complaints', schema=None) as batch_op:
        batch_op.drop_column('source_ref')
    with op.batch_alter_table('ai_usage', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_ai_usage_month'))
    op.drop_table('ai_usage')
