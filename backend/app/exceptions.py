"""Domain exceptions and FastAPI exception handlers.

Every domain error carries an HTTP status code and a stable machine-readable
`code` so API clients (and the AI assistant) can react deterministically.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)


class DomainError(Exception):
    """Base class for expected, business-level errors."""

    status_code = 400
    code = "bad_request"

    def __init__(self, message: str, code: Optional[str] = None, **details: Any):
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        self.details: Dict[str, Any] = details

    def to_dict(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"code": self.code, "message": self.message}
        if self.details:
            payload["details"] = self.details
        return payload


class NotFoundError(DomainError):
    status_code = 404
    code = "not_found"


class ConflictError(DomainError):
    status_code = 409
    code = "conflict"


class AuthenticationError(DomainError):
    status_code = 401
    code = "unauthorized"


class AuthorizationError(DomainError):
    status_code = 403
    code = "forbidden"


class ValidationDomainError(DomainError):
    status_code = 422
    code = "validation_error"


class RateLimitError(DomainError):
    status_code = 429
    code = "rate_limited"


class ServiceUnavailableError(DomainError):
    status_code = 503
    code = "service_unavailable"


class LLMUnavailableError(DomainError):
    status_code = 503
    code = "llm_unavailable"


# --------------------------------------------------------------------------- #
# Handlers
# --------------------------------------------------------------------------- #
def _json_safe(errors: Any) -> Any:
    """Pydantic v2 errors may contain non-JSON-serialisable ctx values."""
    import json

    try:
        json.dumps(errors)
        return errors
    except (TypeError, ValueError):
        return [
            {"loc": list(e.get("loc", ())), "msg": str(e.get("msg", "")), "type": str(e.get("type", ""))}
            for e in errors
        ]


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def _domain_error_handler(request: Request, exc: DomainError) -> JSONResponse:
        if exc.status_code >= 500:
            logger.exception("Domain error on %s %s: %s", request.method, request.url.path, exc)
        else:
            logger.info(
                "Domain error on %s %s -> %s (%s): %s",
                request.method, request.url.path, exc.status_code, exc.code, exc.message,
            )
        return JSONResponse(status_code=exc.status_code, content={"error": exc.to_dict()})

    @app.exception_handler(RequestValidationError)
    async def _validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "Request validation failed",
                    "details": {"errors": _json_safe(exc.errors())},
                }
            },
        )

    from starlette.exceptions import HTTPException as StarletteHTTPException

    @app.exception_handler(StarletteHTTPException)
    async def _http_exception_handler(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        # Keep the same {"error": {...}} envelope for 404/405/etc.
        code = {
            404: "not_found",
            405: "method_not_allowed",
            401: "unauthorized",
            403: "forbidden",
            429: "rate_limited",
        }.get(exc.status_code, "http_error")
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": code,
                    "message": str(exc.detail),
                }
            },
        )

    @app.exception_handler(Exception)
    async def _unhandled_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "internal_error",
                    "message": "An unexpected internal error occurred",
                }
            },
        )
