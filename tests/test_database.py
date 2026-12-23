import os
from decimal import Decimal

import psycopg
import pytest
from dotenv import load_dotenv

load_dotenv()
DATABASE_URL = os.environ.get("DATABASE_URL", "").replace("postgresql+psycopg://", "postgresql://")

pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL not set")

@pytest.fixture
def db_connection():
    with psycopg.connect(DATABASE_URL) as conn:
        yield conn
        conn.rollback()  # Rollback any changes made during the test to keep the database clean


@pytest.fixture
def post_id(db_connection):
    """A store and post to hang deals on, created inside the test's transaction."""
    with db_connection.cursor() as cur:
        cur.execute("insert into store (naam) values ('test') returning id")
        store_id = cur.fetchone()[0]
        cur.execute(
            "insert into post (store_id, sha256, opslag_pad) values (%s, 'x', 'x') returning id",
            (store_id,),
        )
        return cur.fetchone()[0]


def insert_deal(conn, post_id, prijs):
    with conn.cursor() as cur:
        cur.execute(
            "insert into deal (post_id, product_ruw, prijs) values (%s, 'Test Product', %s) returning prijs",
            (post_id, prijs),
        )
        return cur.fetchone()[0]


@pytest.mark.parametrize("prijs", [Decimal(0), Decimal("-10.00")])
def test_rejects_non_positive_price(db_connection, post_id, prijs):
    with pytest.raises(psycopg.errors.CheckViolation, match="deal_prijs_positive"):
        insert_deal(db_connection, post_id, prijs)
