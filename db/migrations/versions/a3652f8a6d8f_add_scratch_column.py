"""Add scratch column

Revision ID: a3652f8a6d8f
Revises: 4b0a79453d0a
Create Date: 2026-12-24 09:22:07.674241

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a3652f8a6d8f'
down_revision: Union[str, Sequence[str], None] = '4b0a79453d0a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("deal", sa.Column("scratch", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("deal", "scratch")