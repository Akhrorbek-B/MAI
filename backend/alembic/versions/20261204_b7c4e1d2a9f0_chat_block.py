"""chat block (Play Market: foydalanuvchini bloklash)

Revision ID: b7c4e1d2a9f0
Revises: af8d25119866
Create Date: 2026-12-04 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b7c4e1d2a9f0'
down_revision: Union[str, Sequence[str], None] = 'af8d25119866'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('conversations') as batch:
        batch.add_column(sa.Column('blocked_by', sa.Uuid(), nullable=True))
        batch.create_foreign_key(
            'fk_conversations_blocked_by_users', 'users', ['blocked_by'], ['id'], ondelete='SET NULL'
        )


def downgrade() -> None:
    with op.batch_alter_table('conversations') as batch:
        batch.drop_constraint('fk_conversations_blocked_by_users', type_='foreignkey')
        batch.drop_column('blocked_by')
