"""Database connection: one engine for the app, one Session per unit of work."""
import os

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg://absa:absa_password@localhost:5432/absa",
)


def make_engine(url: str = DATABASE_URL):
    engine = create_engine(url, future=True)
    if url.startswith("sqlite"):
        # SQLite ignores foreign keys unless asked (SQLite is only used for quick local tests).
        @event.listens_for(engine, "connect")
        def _fk_on(dbapi_conn, _):
            dbapi_conn.execute("PRAGMA foreign_keys=ON")

    return engine


engine = make_engine()
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)