from fastapi import FastAPI, HTTPException

app = FastAPI()

@app.get("/health")
async def health():
    raise HTTPException(status_code=500)