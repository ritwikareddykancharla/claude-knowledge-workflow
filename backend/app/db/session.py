"""SQLAlchemy 2.0 engine and session management with PostgreSQL + SQLite fallback."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings

logger = logging.getLogger(__name__)

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def _build_engine(url: str) -> Engine:
    connect_args: dict[str, Any] = {}
    if url.startswith("sqlite"):
        if url != "sqlite:///:memory:":
            db_path = url.replace("sqlite:///", "", 1)
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        connect_args["check_same_thread"] = False
        return create_engine(url, connect_args=connect_args, future=True)

    return create_engine(
        url,
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=20,
        future=True,
    )


def configure_database(database_url: str | None = None) -> Engine:
    """Initialize or reconfigure the global SQLAlchemy engine with automatic SQLite fallback."""
    global _engine, _session_factory
    settings = get_settings()
    primary_url = database_url or settings.resolved_database_url

    engine = _build_engine(primary_url)
    if not primary_url.startswith("sqlite"):
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            logger.info("Connected to primary database: %s", primary_url.split("@")[-1])
        except Exception as exc:
            logger.warning(
                "Primary PostgreSQL unreachable (%s); falling back to SQLite at %s",
                exc,
                settings.sqlite_fallback_path,
            )
            fallback_url = f"sqlite:///{settings.sqlite_fallback_path}"
            engine = _build_engine(fallback_url)

    _engine = engine
    _session_factory = sessionmaker(
        bind=_engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )
    return _engine


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        return configure_database()
    return _engine


def SessionLocal() -> Session:
    global _session_factory
    if _session_factory is None:
        configure_database()
    assert _session_factory is not None
    return _session_factory()


def init_db(database_url: str | None = None) -> Engine:
    """Create all tables on the configured engine."""
    from app.db.models import Base

    engine = configure_database(database_url)
    Base.metadata.create_all(bind=engine)
    return engine
