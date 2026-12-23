from fastapi import FastAPI, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from grocery_store_deals.database import engine

app = FastAPI()

@app.get("/health")
def health():
    try:
        with engine.connect() as conn:
            conn.execute(text("select 1"))
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503,
            detail="database unavailable"
        ) from exc

    return {"status": "ok"}
