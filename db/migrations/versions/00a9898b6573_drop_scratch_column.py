"""drop scratch column

Revision ID: 00a9898b6573
Revises: a3652f8a6d8f
Create Date: 2026-12-24 09:29:49.880798

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '00a9898b6573'
down_revision: Union[str, Sequence[str], None] = 'a3652f8a6d8f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_column("deal", "scratch")


def downgrade() -> None:
    """Downgrade schema."""
    op.add_column("deal", sa.Column("scratch", sa.Text(), nullable=True))
