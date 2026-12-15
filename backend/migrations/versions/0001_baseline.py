"""The first tables: what the app kept on 2026-12-15.

Revision ID: 0001
Revises:
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = '0001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('appsetting',
    sa.Column('key', sa.String(), nullable=False),
    sa.Column('value', sa.String(), nullable=False),
    sa.PrimaryKeyConstraint('key')
    )
    op.create_table('authsession',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('token_hash', sa.String(), nullable=False),
    sa.Column('user_id', sa.String(), nullable=True),
    sa.Column('kind', sa.String(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('revoked', sa.Boolean(), nullable=False),
    sa.Column('user_agent', sa.String(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_authsession_token_hash'), 'authsession', ['token_hash'], unique=True)
    op.create_index(op.f('ix_authsession_user_id'), 'authsession', ['user_id'], unique=False)
    op.create_table('event',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('kind', sa.String(), nullable=False),
    sa.Column('what', sa.String(), nullable=False),
    sa.Column('tile_id', sa.String(), nullable=True),
    sa.Column('image_url', sa.String(), nullable=True),
    sa.Column('details', sa.String(), nullable=False),
    sa.Column('owner_id', sa.String(), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_event_owner_id'), 'event', ['owner_id'], unique=False)
    op.create_table('marble',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('name', sa.String(), nullable=False),
    sa.Column('width_mm', sa.Float(), nullable=False),
    sa.Column('height_mm', sa.Float(), nullable=False),
    sa.Column('finish', sa.String(), nullable=False),
    sa.Column('image', sa.String(), nullable=False),
    sa.Column('surfaces', sa.String(), nullable=False),
    sa.Column('source', sa.String(), nullable=False),
    sa.Column('session_id', sa.String(), nullable=True),
    sa.Column('owner_id', sa.String(), nullable=True),
    sa.Column('thickness_mm', sa.Float(), nullable=False),
    sa.Column('overhang_mm', sa.Float(), nullable=False),
    sa.Column('edge_profile', sa.String(), nullable=False),
    sa.Column('source_px_per_mm', sa.Float(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_marble_owner_id'), 'marble', ['owner_id'], unique=False)
    op.create_table('room',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('image', sa.String(), nullable=False),
    sa.Column('width', sa.Integer(), nullable=False),
    sa.Column('height', sa.Integer(), nullable=False),
    sa.Column('focal_px', sa.Float(), nullable=False),
    sa.Column('focal_source', sa.String(), nullable=False),
    sa.Column('focal_exif_px', sa.Float(), nullable=True),
    sa.Column('exif_head_received', sa.Boolean(), nullable=False),
    sa.Column('scale', sa.Float(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('roomshare',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('token_hash', sa.String(), nullable=False),
    sa.Column('room_id', sa.String(), nullable=False),
    sa.Column('marble_ids', sa.String(), nullable=False),
    sa.Column('owner_id', sa.String(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_roomshare_owner_id'), 'roomshare', ['owner_id'], unique=False)
    op.create_index(op.f('ix_roomshare_room_id'), 'roomshare', ['room_id'], unique=False)
    op.create_index(op.f('ix_roomshare_token_hash'), 'roomshare', ['token_hash'], unique=True)
    op.create_table('savedtile',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('name', sa.String(), nullable=False),
    sa.Column('width_mm', sa.Float(), nullable=False),
    sa.Column('height_mm', sa.Float(), nullable=False),
    sa.Column('finish', sa.String(), nullable=False),
    sa.Column('image', sa.String(), nullable=False),
    sa.Column('surfaces', sa.String(), nullable=False),
    sa.Column('thickness_mm', sa.Float(), nullable=False),
    sa.Column('overhang_mm', sa.Float(), nullable=False),
    sa.Column('edge_profile', sa.String(), nullable=False),
    sa.Column('owner_id', sa.String(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_savedtile_owner_id'), 'savedtile', ['owner_id'], unique=False)
    op.create_table('user',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('email', sa.String(), nullable=False),
    sa.Column('password_hash', sa.String(), nullable=False),
    sa.Column('role', sa.String(), nullable=False),
    sa.Column('display_name', sa.String(), nullable=False),
    sa.Column('shop_name', sa.String(), nullable=False),
    sa.Column('is_active', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_login_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_user_email'), 'user', ['email'], unique=True)


def downgrade() -> None:
    op.drop_index(op.f('ix_user_email'), table_name='user')
    op.drop_table('user')
    op.drop_index(op.f('ix_savedtile_owner_id'), table_name='savedtile')
    op.drop_table('savedtile')
    op.drop_index(op.f('ix_roomshare_token_hash'), table_name='roomshare')
    op.drop_index(op.f('ix_roomshare_room_id'), table_name='roomshare')
    op.drop_index(op.f('ix_roomshare_owner_id'), table_name='roomshare')
    op.drop_table('roomshare')
    op.drop_table('room')
    op.drop_index(op.f('ix_marble_owner_id'), table_name='marble')
    op.drop_table('marble')
    op.drop_index(op.f('ix_event_owner_id'), table_name='event')
    op.drop_table('event')
    op.drop_index(op.f('ix_authsession_user_id'), table_name='authsession')
    op.drop_index(op.f('ix_authsession_token_hash'), table_name='authsession')
    op.drop_table('authsession')
    op.drop_table('appsetting')
