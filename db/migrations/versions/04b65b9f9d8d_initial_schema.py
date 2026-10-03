"""initial schema

Revision ID: 04b65b9f9d8d
Revises: 
Create Date: 2026-10-03 15:28:22.886732

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '04b65b9f9d8d'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("""
        create table store (
            id                serial primary key,
            naam              text not null,
            instagram_handle  text
        );

        create table post (
            id            serial primary key,
            store_id      int not null references store(id) on delete cascade,
            sha256        text not null,
            opslag_pad    text not null,
            status        text not null default 'new'
                            check (status in ('new','processed','failed')),
            fout          text,                          -- sanitised: no keys, no URLs, truncated

            geldig_van    date,                          -- flyer validity, nullable
            geldig_tot    date,

            model         text,                          -- per-call provenance lives here, not on deal
            prompt_versie text,
            kosten_eur    numeric(10,6),
            latentie_ms   int,

            aangemaakt    timestamptz not null default now(),

            unique (store_id, sha256, geldig_van)
        );

        create table deal (
            id                serial primary key,
            post_id           int not null references post(id) on delete cascade,
            product_ruw       text not null,             -- as printed on the flyer
            product_category  text,                      -- inferred by the model; NULL = not classified
            prijs             numeric(8,2),
            normale_prijs     numeric(8,2),              -- the crossed-out price, if the flyer prints one
            btw_inbegrepen    boolean,
            eenheid           text,                      -- as printed: "500g", "per kg", "1L"
            basis_eenheid     text check (basis_eenheid in ('kg','l','stuk')),
            prijs_per_eenheid numeric(8,2),              -- price per ONE basis_eenheid; NULL is normal
            actie_type        text check (actie_type in
                                ('2e_halve_prijs','x_voor_y','korting_pct','vaste_prijs')),

            -- Gemini's box, 0-1000 scale, resolution-independent. NULL = extracted but not located.
            -- Written already cleaned: sorted, clamped, never zero-area.
            bbox_ymin         smallint check (bbox_ymin between 0 and 1000),
            bbox_xmin         smallint check (bbox_xmin between 0 and 1000),
            bbox_ymax         smallint check (bbox_ymax between 0 and 1000),
            bbox_xmax         smallint check (bbox_xmax between 0 and 1000),
            check (num_nulls(bbox_ymin, bbox_xmin, bbox_ymax, bbox_xmax) in (0, 4)),
            check (bbox_ymax > bbox_ymin and bbox_xmax > bbox_xmin),

            -- crop_pad       text,   -- only for Optional Option A; Option B needs no column
            aangemaakt        timestamptz not null default now(),

            -- Must match src/extraction/schemas.py::ProductCategory. Named so a later migration can
            -- drop and re-add it when the category list changes.
            constraint deal_product_category_check check (product_category in (
                'produce','meat','fish','dairy','bakery','frozen','ready_meals','pantry','snacks',
                'beverages','alcohol','household','personal_care','pet_food','baby','electronics',
                'kitchen','garden','clothing','toys','seasonal','other'
            ))
        );

        create index on deal (post_id);
        create index on post (store_id, geldig_tot);""")


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("""
        drop table deal;
        drop table post;
        drop table store;""")
