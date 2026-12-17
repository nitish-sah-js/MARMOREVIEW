"""The app keeps only what the admin and the sellers own (2026-12-15).

Gone: the saved-tile library, the history, the room shares, the settings table, and
everything of the visitor without an account (their sessions, the tiles they
uploaded). From here on a product always has an owner and a session always has a user.

Revision ID: 0002
Revises: 0001
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # What a visitor without an account left: their own tiles, their sessions.
    op.execute("DELETE FROM marble WHERE source = 'customer'")
    op.execute("DELETE FROM authsession WHERE kind <> 'user' OR user_id IS NULL")
    # A product from before the sellers is the admin's: the admin the settings table
    # names, else the first one there is. Without an admin nobody could ever see it
    # again (there is no hand-over after this): it goes.
    op.execute("""
        UPDATE marble SET owner_id = COALESCE(
            (SELECT u.id FROM "user" u JOIN appsetting a ON a.value = u.id
              WHERE a.key = 'admin_owner_id'),
            (SELECT id FROM "user" WHERE role = 'admin' ORDER BY created_at, id LIMIT 1))
        WHERE owner_id IS NULL""")
    op.execute("DELETE FROM marble WHERE owner_id IS NULL")

    op.drop_column('marble', 'source')
    op.drop_column('marble', 'session_id')
    op.alter_column('marble', 'owner_id', existing_type=sa.String(), nullable=False)
    op.drop_column('authsession', 'kind')
    op.alter_column('authsession', 'user_id', existing_type=sa.String(), nullable=False)

    op.drop_index(op.f('ix_savedtile_owner_id'), table_name='savedtile')
    op.drop_table('savedtile')
    op.drop_index(op.f('ix_event_owner_id'), table_name='event')
    op.drop_table('event')
    op.drop_index(op.f('ix_roomshare_token_hash'), table_name='roomshare')
    op.drop_index(op.f('ix_roomshare_room_id'), table_name='roomshare')
    op.drop_index(op.f('ix_roomshare_owner_id'), table_name='roomshare')
    op.drop_table('roomshare')
    op.drop_table('appsetting')


def downgrade() -> None:
    raise NotImplementedError("the rows this revision deleted cannot be brought back")
