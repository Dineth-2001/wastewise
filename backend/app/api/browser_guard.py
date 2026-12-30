import re
from collections.abc import Callable, Coroutine
from typing import Any, cast

import psycopg
from fastapi import Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.requests import ClientDisconnect
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.auth_errors import safe_response, transient_database_error
from app.core.config import Settings
from app.core.security import AuthError
from app.services.auth import BrowserSessionChanged
from app.services.catalogue_access import CatalogueError

BODY_LIMIT = 8192
JSON_MEDIA = re.compile(r'application/json(?:[ \t]*;[ \t]*charset[ \t]*=[ \t]*(?:utf-8|"utf-8"))?')


class BrowserNoStore:
    """Cover framework responses as well as responses from the four browser routes."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and (
            scope["path"] == "/api/v1/auth/browser"
            or scope["path"].startswith("/api/v1/auth/browser/")
        ):

            async def no_store(message: Message) -> None:
                if message["type"] == "http.response.start":
                    MutableHeaders(scope=message)["Cache-Control"] = "no-store"
                await send(message)

            await self.app(scope, receive, no_store)
        else:
            await self.app(scope, receive, send)


def browser_settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.configuration)


def cookie_values(request: Request, name: str) -> list[str]:
    # ASGI can carry multiple Cookie headers. Preserve every occurrence of the
    # reserved name before a framework cookie dictionary could collapse them.
    values = []
    for header in request.headers.getlist("cookie"):
        for item in header.split(";"):
            key, _, value = item.strip().partition("=")
            if key.strip() == name:
                values.append(value)
    return values


def ambiguous_credentials() -> CatalogueError:
    return CatalogueError(400, "ambiguous_credentials", "Ambiguous credentials or headers")


def check_browser_request(request: Request, *, allow_bearer: bool) -> None:
    settings = browser_settings(request)
    if settings.browser_auth_mode == "disabled":
        raise CatalogueError(404, "not_found", "Resource not found")
    scheme = "https" if settings.browser_auth_mode == "https" else "http"
    headers = request.headers
    fetch_site = headers.getlist("sec-fetch-site")
    if (
        request.scope["scheme"] != scheme
        or headers.getlist("origin") != [settings.browser_auth_origin]
        or headers.getlist("x-wastewise-browser") != ["1"]
        or (fetch_site and fetch_site != ["same-origin"])
    ):
        raise CatalogueError(403, "browser_request_rejected", "Browser request rejected")
    cookie = cookie_values(request, settings.browser_cookie_name)
    authorization = headers.getlist("authorization")
    media = headers.getlist("content-type")
    if (
        len(cookie) > 1
        or len(authorization) > 1
        or (authorization and (not allow_bearer or "," in authorization[0]))
        or len(media) > 1
        or (media and "," in media[0])
    ):
        raise ambiguous_credentials()
    if not media or not JSON_MEDIA.fullmatch(media[0].strip().lower()):
        raise CatalogueError(415, "unsupported_media_type", "Use application/json")
    request.state.browser_refresh_cookie = cookie[0] if cookie else None


class BrowserRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        route = super().get_route_handler()
        requires_bearer = self.path.endswith("/logout-all")

        async def handle(request: Request) -> Response:
            try:
                check_browser_request(request, allow_bearer=requires_bearer)
                body = bytearray()
                async for chunk in request.stream():
                    if len(body) + len(chunk) > BODY_LIMIT:
                        return safe_response(413, "request_too_large", "Browser request too large")
                    body.extend(chunk)
                delivered = False

                async def receive() -> Message:
                    nonlocal delivered
                    if delivered:
                        return await request.receive()
                    delivered = True
                    return {"type": "http.request", "body": bytes(body), "more_body": False}

                return await route(Request(request.scope, receive))
            except (RequestValidationError, ClientDisconnect, HTTPException):
                return safe_response(422, "invalid_request", "Invalid request")
            except CatalogueError as exc:
                return safe_response(exc.status, exc.code, exc.message)
            except BrowserSessionChanged:
                return safe_response(409, "browser_session_changed", "Browser session changed")
            except AuthError:
                return safe_response(
                    401, "unauthenticated", "Invalid credentials", challenge=requires_bearer
                )
            except (psycopg.Error, SQLAlchemyError) as exc:
                driver = exc.orig if isinstance(exc, DBAPIError) else exc
                if transient_database_error(exc) or (
                    isinstance(driver, psycopg.OperationalError) and driver.sqlstate is None
                ):
                    return safe_response(503, "unavailable", "Service unavailable")
                return safe_response(500, "internal_error", "Internal server error")
            except Exception:
                return safe_response(500, "internal_error", "Internal server error")

        return handle
