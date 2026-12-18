from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from app.core.security import AuthError
from app.services.authorization import Forbidden, ScopeHidden


def configure_errors(app: FastAPI) -> None:
    def response(status: int, code: str, message: str, *, challenge: bool = False) -> JSONResponse:
        headers = {"Cache-Control": "no-store"}
        if challenge:
            headers["WWW-Authenticate"] = "Bearer"
        return JSONResponse(
            {"detail": {"code": code, "message": message}}, status_code=status, headers=headers
        )

    @app.exception_handler(AuthError)
    async def invalid(request: Request, exc: AuthError) -> JSONResponse:
        return response(
            401,
            "unauthenticated",
            "Invalid credentials",
            challenge=request.url.path not in {"/api/v1/auth/login", "/api/v1/auth/refresh"},
        )

    @app.exception_handler(ScopeHidden)
    async def hidden(request: Request, exc: ScopeHidden) -> JSONResponse:
        return response(404, "not_found", "Resource not found")

    @app.exception_handler(Forbidden)
    async def forbidden(request: Request, exc: Forbidden) -> JSONResponse:
        return response(403, "forbidden", "Permission denied")

    @app.exception_handler(SQLAlchemyError)
    async def unavailable(request: Request, exc: SQLAlchemyError) -> JSONResponse:
        return response(503, "unavailable", "Service unavailable")

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request: Request, exc: RequestValidationError) -> JSONResponse:
        if request.url.path.startswith("/api/v1/auth/"):
            return response(422, "invalid_request", "Invalid request")
        return await request_validation_exception_handler(request, exc)
