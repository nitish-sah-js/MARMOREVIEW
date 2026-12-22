"""The admin's demo rooms and who has them, and the phone's visit (2026-12-22).

`presetgrant` says which seller has which demo room; `room.category` is a demo room's kind of
room. `authsession.guest` is the short session of a phone that scanned a seller's QR, and
`room.guest_id` the visit a room was made for.

Revision ID: 0007
Revises: 0006
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'presetgrant',
        sa.Column('room_id', sa.String(), sa.ForeignKey('room.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('user_id', sa.String(), sa.ForeignKey('user.id', ondelete='CASCADE'), primary_key=True))
    op.create_index(op.f('ix_presetgrant_user_id'), 'presetgrant', ['user_id'])
    # (a value for the rows that are there; the app gives every new one its own)
    op.add_column('room', sa.Column('category', sa.String(), nullable=False, server_default=''))
    op.alter_column('room', 'category', server_default=None)
    op.add_column('authsession', sa.Column('guest', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.alter_column('authsession', 'guest', server_default=None)
    op.add_column('room', sa.Column('guest_id', sa.String(), nullable=True))
    op.create_index(op.f('ix_room_guest_id'), 'room', ['guest_id'])
    op.create_foreign_key(op.f('room_guest_id_fkey'), 'room', 'authsession', ['guest_id'], ['id'],
                          ondelete='SET NULL')


def downgrade() -> None:
    op.drop_constraint(op.f('room_guest_id_fkey'), 'room', type_='foreignkey')
    op.drop_index(op.f('ix_room_guest_id'), table_name='room')
    op.drop_column('room', 'guest_id')
    op.drop_column('authsession', 'guest')
    op.drop_column('room', 'category')
    op.drop_table('presetgrant')
