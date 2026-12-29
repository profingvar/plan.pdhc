"""add archived flag to concepts

Same shape as b3a1f7c9d401 (plan definitions, questionnaires, form
definitions). Deliberately NOT Concept.status, which #841 retired.

Additive with a server default, so the previous release keeps working against
the migrated table.

Revision ID: a7b8c9d0e1f2
Revises: a1c2e3f4b5d6
Create Date: 2026-12-29
"""
from alembic import op
import sqlalchemy as sa


revision = 'a7b8c9d0e1f2'
down_revision = 'a1c2e3f4b5d6'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('concepts', sa.Column(
        'archived', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    op.drop_column('concepts', 'archived')
