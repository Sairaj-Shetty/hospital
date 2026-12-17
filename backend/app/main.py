"""FastAPI application factory."""

from __future__ import annotations

import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.app.api.routers import admin, appointments, auth, catalog, chat, health, knowledge
from backend.app.config import get_settings
from backend.app.exceptions import register_exception_handlers
from backend.app.logging_config import configure_logging

logger = logging.getLogger(__name__)

DESCRIPTION = """\
Production-style **Hospital AI Assistant** backend.

* Conversational AI with real tool calling (booking, rescheduling, cancellation)
* Retrieval-augmented answers over an approved hospital knowledge base
* JWT auth, role-based admin access, rate limiting, OpenAPI docs at `/docs`

> Demo system with clearly-labelled synthetic sample data. Not connected to
> any real hospital or EMR.
"""


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    settings.validate_for_startup()

    @asynccontextmanager
    async def lifespan(_: FastAPI):  # pragma: no cover - exercised via TestClient
        logger.info(
            "Starting %s (%s) — LLM provider: %s, vector store: %s, DB: %s",
            settings.app_name,
            settings.environment,
            "offline" if settings.uses_offline_llm else settings.llm_model,
            settings.vector_store,
            _db_label(settings.database_url),
        )
        if settings.uses_offline_llm:
            logger.warning(
                "No LLM_API_KEY configured — using the offline rule-based provider. "
                "Set LLM_API_KEY to enable LLM-powered conversations."
            )
        yield

    app = FastAPI(
        title=settings.app_name,
        description=DESCRIPTION,
        version="1.0.0",
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def request_logging(request: Request, call_next):
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        start = time.perf_counter()
        response = await call_next(request)
        duration_ms = (time.perf_counter() - start) * 1000
        response.headers["X-Request-ID"] = request_id
        logger.info(
            "%s %s -> %s (%.1f ms) rid=%s",
            request.method,
            request.url.path,
            response.status_code,
            duration_ms,
            request_id,
        )
        return response

    register_exception_handlers(app)

    prefix = settings.api_prefix
    app.include_router(health.router, prefix=prefix)
    app.include_router(auth.router, prefix=prefix)
    app.include_router(catalog.router, prefix=prefix)
    app.include_router(appointments.router, prefix=prefix)
    app.include_router(knowledge.router, prefix=prefix)
    app.include_router(chat.router, prefix=prefix)
    app.include_router(admin.router, prefix=prefix)

    @app.get("/", include_in_schema=False)
    def root() -> JSONResponse:
        return JSONResponse(
            {
                "app": settings.app_name,
                "docs": "/docs",
                "health": f"{prefix}/health",
                "api_prefix": prefix,
            }
        )

    return app


def _db_label(url: str) -> str:
    if url.startswith("sqlite"):
        return "sqlite"
    if "postgres" in url:
        return "postgresql"
    return "other"


app = create_app()
