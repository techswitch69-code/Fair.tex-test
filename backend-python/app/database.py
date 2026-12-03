"""SQLAlchemy engine, session factory and declarative Base.

Uses the psycopg (v3) driver. The DATABASE_URL from the environment is accepted
in either the plain `postgresql://` form (as the Node app uses) or the explicit
`postgresql+psycopg://` form; the plain form is normalised to psycopg here.
"""
from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings


def _normalise_url(url: str) -> str:
    if url.startswith("postgresql+"):
        return url
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+psycopg://", 1)
    return url


engine = create_engine(
    _normalise_url(settings.database_url),
    pool_pre_ping=True,       # drop dead connections (cloud DBs close idle ones)
    pool_recycle=1800,        # recycle connections every 30 min
    pool_size=settings.db_pool_size,
    max_overflow=settings.db_max_overflow,
    future=True,
)

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, class_=Session)


class Base(DeclarativeBase):
    pass


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency: a request-scoped session that always closes."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
