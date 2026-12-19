from collections.abc import Callable, Coroutine
from typing import Any

import psycopg
from fastapi import Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from app.api.auth_errors import safe_response
from app.core.security import AuthError
from app.services.authorization import Forbidden, ScopeHidden
from app.services.catalogue_access import CatalogueError


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    detail: ErrorDetail


def unique_query(request: Request) -> None:
    pairs = request.query_params.multi_items()
    if len(pairs) != len(request.query_params):
        raise CatalogueError(422, "invalid_request", "Repeated query parameters are unsupported")


class CatalogueRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def handle(request: Request) -> Response:
            try:
                return await handler(request)
            except RequestValidationError:
                return safe_response(422, "invalid_request", "Invalid request")
            except (
                AuthError,
                ScopeHidden,
                Forbidden,
                CatalogueError,
                SQLAlchemyError,
                psycopg.Error,
                HTTPException,
            ):
                raise
            except Exception:
                return safe_response(500, "internal_error", "Internal server error")

        return handle
