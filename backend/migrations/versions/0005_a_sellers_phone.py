"""A seller's phone number, and whether it is on WhatsApp (2026-12-18).

Asked for at signup, optional. Stored as "+" and the digits, country code first.

Revision ID: 0005
Revises: 0004
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # (a value for the accounts that are there; the app gives every new one its own)
    op.add_column('user', sa.Column('phone', sa.String(), nullable=False, server_default=''))
    op.add_column('user', sa.Column('phone_is_whatsapp', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.alter_column('user', 'phone', server_default=None)
    op.alter_column('user', 'phone_is_whatsapp', server_default=None)


def downgrade() -> None:
    op.drop_column('user', 'phone_is_whatsapp')
    op.drop_column('user', 'phone')
