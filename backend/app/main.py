"""FastAPI application entrypoint for Claude Enterprise Knowledge & Workflow Platform."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import auth_router, packets_router, workflows_router
from app.auth import hash_password
from app.config import get_settings
from app.db.models import User
from app.db.session import SessionLocal, init_db
from app.eval.generator import seed_sample_packets_to_db
from app.providers.registry import get_provider_registry

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

DEMO_USER_EMAIL = "analyst@enterprise.demo"
DEMO_USER_PASSWORD = "EnterpriseClaude2026!"


def bootstrap_demo_data() -> None:
    """Seed default analyst account and sample multi-document enterprise packets."""
    db = SessionLocal()
    try:
        demo_user = db.query(User).filter(User.email == DEMO_USER_EMAIL).first()
        if demo_user is None:
            db.add(
                User(
                    email=DEMO_USER_EMAIL,
                    full_name="Enterprise Compliance Analyst",
                    role="lead_analyst",
                    password_hash=hash_password(DEMO_USER_PASSWORD),
                )
            )
            db.commit()
        seeded_count = seed_sample_packets_to_db(db, limit=10)
        if seeded_count:
            logger.info("Seeded %d enterprise multi-document sample packets", seeded_count)
    finally:
        db.close()


def create_app(database_url: str | None = None) -> FastAPI:
    settings = get_settings()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        init_db(database_url)
        bootstrap_demo_data()
        yield

    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description=(
            "Full-stack enterprise knowledge workflow engine supporting native Anthropic Messages API "
            "and AWS Bedrock Runtime with prompt caching, strict verbatim citation verification, "
            "and real-time typed SSE streaming."
        ),
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(auth_router, prefix=settings.api_prefix)
    app.include_router(packets_router, prefix=settings.api_prefix)
    app.include_router(workflows_router, prefix=settings.api_prefix)

    @app.get("/health", tags=["health"])
    def healthcheck() -> dict[str, object]:
        registry = get_provider_registry()
        return {
            "status": "ok",
            "active_provider": registry.active_provider_name,
            "prompt_caching_enabled": registry.prompt_caching_enabled,
        }

    return app


app = create_app()
