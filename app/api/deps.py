"""Shared FastAPI dependencies: one DB session per request, and "who is acting"."""
from typing import Iterator

from fastapi import Header, HTTPException
from sqlalchemy.orm import Session

from app.db.session import SessionLocal


def get_db() -> Iterator[Session]:
    """One Session per request. Write endpoints call db.commit() themselves."""
    with SessionLocal() as session:
        yield session


def acting_admin_id(x_admin_id: int | None = Header(default=None)) -> int:
    """Temporary identity: the dashboard sends the chosen admin's id in the X-Admin-Id header.

    There is NO password check yet. That is fine on your own PC for the internship demo;
    replace this one function with real login (JWT / session) before anyone else uses it.
    """
    if x_admin_id is None:
        raise HTTPException(status_code=401, detail="Missing X-Admin-Id header (choose who you are in the top bar)")
    return x_admin_id