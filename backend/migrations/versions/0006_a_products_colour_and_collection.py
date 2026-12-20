"""A product's colour and the collection it belongs to (2026-12-18).

Both said by the seller, both optional ("" for none): they are what the shop's filters offer.

Revision ID: 0006
Revises: 0005
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # (a value for the products that are there; the app gives every new one its own)
    op.add_column('marble', sa.Column('colour', sa.String(), nullable=False, server_default=''))
    op.add_column('marble', sa.Column('collection', sa.String(), nullable=False, server_default=''))
    op.alter_column('marble', 'colour', server_default=None)
    op.alter_column('marble', 'collection', server_default=None)


def downgrade() -> None:
    op.drop_column('marble', 'collection')
    op.drop_column('marble', 'colour')
