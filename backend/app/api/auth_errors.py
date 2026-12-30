from typing import Any

import psycopg
from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError, SQLAlchemyError, TimeoutError

from app.core.security import AuthError
from app.db.diagnostics import DatabaseDiagnosticError
from app.schemas.auth import ErrorResponse
from app.services.authorization import Forbidden, ScopeHidden
from app.services.catalogue_access import CatalogueError

NO_STORE = {"Cache-Control": {"schema": {"type": "string", "const": "no-store"}}}
BEARER_CHALLENGE = {"WWW-Authenticate": {"schema": {"type": "string", "const": "Bearer"}}}
COOKIE_RESPONSE = {"Set-Cookie": {"schema": {"type": "string"}}}


def auth_responses(*statuses: int, challenge: bool = False) -> dict[int | str, dict[str, Any]]:
    return {
        status: {
            "model": ErrorResponse,
            "headers": NO_STORE | (BEARER_CHALLENGE if status == 401 and challenge else {}),
        }
        for status in (*statuses, 500, 503)
    }


def safe_response(status: int, code: str, message: str, *, challenge: bool = False) -> JSONResponse:
    headers = {"Cache-Control": "no-store"}
    if challenge:
        headers["WWW-Authenticate"] = "Bearer"
    return JSONResponse(
        {"detail": {"code": code, "message": message}}, status_code=status, headers=headers
    )


def transient_database_error(exc: Exception) -> bool:
    if isinstance(exc, (DatabaseDiagnosticError, TimeoutError)):
        return True
    if isinstance(exc, DBAPIError) and exc.connection_invalidated:
        return True
    driver_error = exc.orig if isinstance(exc, DBAPIError) else exc
    sqlstate = driver_error.sqlstate if isinstance(driver_error, psycopg.Error) else None
    return bool(
        sqlstate
        and (
            sqlstate.startswith("08")
            or sqlstate in {"40001", "40P01", "53300", "55P03", "57014", "57P01", "57P02", "57P03"}
        )
    )


def configure_errors(app: FastAPI) -> None:
    @app.exception_handler(AuthError)
    async def invalid(request: Request, exc: AuthError) -> JSONResponse:
        return safe_response(
            401,
            "unauthenticated",
            "Invalid credentials",
            challenge=request.url.path not in {"/api/v1/auth/login", "/api/v1/auth/refresh"},
        )

    @app.exception_handler(ScopeHidden)
    async def hidden(request: Request, exc: ScopeHidden) -> JSONResponse:
        return safe_response(404, "not_found", "Resource not found")

    @app.exception_handler(Forbidden)
    async def forbidden(request: Request, exc: Forbidden) -> JSONResponse:
        return safe_response(403, "forbidden", "Permission denied")

    @app.exception_handler(CatalogueError)
    async def catalogue_error(request: Request, exc: CatalogueError) -> JSONResponse:
        return safe_response(exc.status, exc.code, exc.message)

    @app.exception_handler(psycopg.Error)
    @app.exception_handler(SQLAlchemyError)
    async def database_error(request: Request, exc: Exception) -> JSONResponse:
        if transient_database_error(exc):
            return safe_response(503, "unavailable", "Service unavailable")
        return safe_response(500, "internal_error", "Internal server error")

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request: Request, exc: RequestValidationError) -> JSONResponse:
        if request.url.path.startswith("/api/v1/auth/"):
            return safe_response(422, "invalid_request", "Invalid request")
        return await request_validation_exception_handler(request, exc)
