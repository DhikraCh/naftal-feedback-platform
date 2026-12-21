"""FastAPI app. Run from the project root:

    uvicorn app.api.main:app --reload --port 8000

Interactive docs: http://127.0.0.1:8000/docs
"""
import os

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.api.routers import comments, corrections, stats

app = FastAPI(title="Naftal Feedback Intelligence API", version="0.1.0")

origins = os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")
app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in origins], allow_methods=["*"], allow_headers=["*"])

for r in (stats.router, comments.router, corrections.router):
    app.include_router(r, prefix="/api")


@app.get("/api/health", tags=["meta"])
def health(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    return {"status": "ok"}