"""A room has an owner, and the database holds its own links (2026-12-15).

Every room belongs to whoever uploaded it. No room had an owner before: the rooms
that are there go to the admin (the first one), or go when there is no admin. A
product's owner, a room's owner and a session's user must be users that exist.

Revision ID: 0003
Revises: 0002
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None

# The first admin there is: who takes what nobody else can own.
_ADMIN = """(SELECT id FROM "user" WHERE role = 'admin' ORDER BY created_at, id LIMIT 1)"""
_NO_SUCH_USER = """NOT IN (SELECT id FROM "user")"""


def upgrade() -> None:
    op.add_column('room', sa.Column('owner_id', sa.String(), nullable=True))
    op.execute(f"UPDATE room SET owner_id = {_ADMIN}")
    op.execute("DELETE FROM room WHERE owner_id IS NULL")
    op.alter_column('room', 'owner_id', existing_type=sa.String(), nullable=False)
    op.create_index(op.f('ix_room_owner_id'), 'room', ['owner_id'], unique=False)

    # Rows that name a user who is gone: a session ends, a product goes to the admin
    # (or goes, when there is none).
    op.execute(f"DELETE FROM authsession WHERE user_id {_NO_SUCH_USER}")
    op.execute(f"UPDATE marble SET owner_id = admin.id FROM {_ADMIN} AS admin WHERE marble.owner_id {_NO_SUCH_USER}")
    op.execute(f"DELETE FROM marble WHERE owner_id {_NO_SUCH_USER}")

    op.create_foreign_key(op.f('room_owner_id_fkey'), 'room', 'user', ['owner_id'], ['id'])
    op.create_foreign_key(op.f('marble_owner_id_fkey'), 'marble', 'user', ['owner_id'], ['id'])
    op.create_foreign_key(op.f('authsession_user_id_fkey'), 'authsession', 'user', ['user_id'], ['id'])


def downgrade() -> None:
    raise NotImplementedError("the rows this revision deleted cannot be brought back")
