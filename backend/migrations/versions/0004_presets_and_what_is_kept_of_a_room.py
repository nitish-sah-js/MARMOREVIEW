"""Preset rooms, the tiles laid on a room, and its last finished picture (2026-12-15).

A room can be a preset (its owner's own, or the admin's for every seller) and says
which room it was copied from. `tileuse` records each tile laid on a surface of a room,
once. A room knows its last finished picture, and whether its two large files were
dropped (`files`).

Revision ID: 0004
Revises: 0003
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # (a value for the rooms that are there; the app gives every new room its own)
    op.add_column('room', sa.Column('preset', sa.String(), nullable=False, server_default='none'))
    op.add_column('room', sa.Column('preset_name', sa.String(), nullable=False, server_default=''))
    op.add_column('room', sa.Column('copied_from', sa.String(), nullable=True))
    op.add_column('room', sa.Column('last_render', sa.String(), nullable=True))
    op.add_column('room', sa.Column('files', sa.String(), nullable=False, server_default='full'))
    for column in ('preset', 'preset_name', 'files'):
        op.alter_column('room', column, server_default=None)
    op.create_index(op.f('ix_room_preset'), 'room', ['preset'], unique=False)
    op.create_foreign_key(op.f('room_copied_from_fkey'), 'room', 'room', ['copied_from'], ['id'], ondelete='SET NULL')

    op.create_table('tileuse',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('room_id', sa.String(), nullable=False),
    sa.Column('owner_id', sa.String(), nullable=False),
    sa.Column('marble_id', sa.String(), nullable=False),
    sa.Column('marble_name', sa.String(), nullable=False),
    sa.Column('surface', sa.String(), nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['owner_id'], ['user.id'], ),
    sa.ForeignKeyConstraint(['room_id'], ['room.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('room_id', 'surface', 'marble_id')
    )
    op.create_index(op.f('ix_tileuse_at'), 'tileuse', ['at'], unique=False)
    op.create_index(op.f('ix_tileuse_marble_id'), 'tileuse', ['marble_id'], unique=False)
    op.create_index(op.f('ix_tileuse_owner_id'), 'tileuse', ['owner_id'], unique=False)
    op.create_index(op.f('ix_tileuse_room_id'), 'tileuse', ['room_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_tileuse_room_id'), table_name='tileuse')
    op.drop_index(op.f('ix_tileuse_owner_id'), table_name='tileuse')
    op.drop_index(op.f('ix_tileuse_marble_id'), table_name='tileuse')
    op.drop_index(op.f('ix_tileuse_at'), table_name='tileuse')
    op.drop_table('tileuse')
    op.drop_constraint(op.f('room_copied_from_fkey'), 'room', type_='foreignkey')
    op.drop_index(op.f('ix_room_preset'), table_name='room')
    for column in ('files', 'last_render', 'copied_from', 'preset_name', 'preset'):
        op.drop_column('room', column)
