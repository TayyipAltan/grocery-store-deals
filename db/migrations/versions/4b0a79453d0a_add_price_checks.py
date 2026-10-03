"""add price checks

Revision ID: 4b0a79453d0a
Revises: 04b65b9f9d8d
Create Date: 2026-10-03 16:24:15.897110

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '4b0a79453d0a'
down_revision: Union[str, Sequence[str], None] = '04b65b9f9d8d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("""
        alter table deal
        add constraint deal_normale_prijs_positive     check (normale_prijs > 0),
        add constraint deal_prijs_per_eenheid_positive check (prijs_per_eenheid > 0),
        add constraint deal_prijs_positive check (prijs > 0);
    """)


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("""
        alter table deal
        drop constraint deal_normale_prijs_positive,
        drop constraint deal_prijs_per_eenheid_positive,
        drop constraint deal_prijs_positive;
    """)
