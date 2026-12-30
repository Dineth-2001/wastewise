from datetime import UTC, datetime
from math import floor
from typing import Annotated, cast

from fastapi import APIRouter, Request, Response, Security
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyCookie
from fastapi.security.utils import get_authorization_scheme_param
from starlette.requests import HTTPConnection

from app.api.auth_errors import COOKIE_RESPONSE, NO_STORE, auth_responses, safe_response
from app.api.browser_guard import BrowserRoute, browser_settings
from app.api.v1.auth import DB, Config
from app.core.security import AuthError
from app.schemas.auth import BrowserAccess, BrowserLogout, BrowserLogoutAll, BrowserRefresh, Login
from app.services import auth
from app.services.catalogue_access import CatalogueError

router = APIRouter(prefix="/auth/browser", tags=["browser-auth"], route_class=BrowserRoute)
GUARD_ERRORS = (400, 403, 404, 413, 415, 422)
BROWSER_PARAMETERS = [
    {
        "name": name,
        "in": "header",
        "required": True,
        "schema": schema,
        "description": description,
    }
    for name, schema, description in (
        ("Origin", {"type": "string"}, "Exact configured browser origin, supplied by the browser."),
        (
            "X-WasteWise-Browser",
            {"type": "string", "const": "1"},
            "Required browser request header.",
        ),
    )
]
GUARDED = {"parameters": BROWSER_PARAMETERS}
COOKIE_HEADERS = NO_STORE | COOKIE_RESPONSE


def presented_cookie(request: HTTPConnection) -> str | None:
    return cast(str | None, request.state.browser_refresh_cookie)


class BrowserCookie(APIKeyCookie):
    async def __call__(self, request: HTTPConnection) -> str | None:
        return presented_cookie(request)


CookieCredential = Annotated[
    str | None,
    Security(
        BrowserCookie(
            name="__Host-ww_refresh",
            scheme_name="BrowserRefreshCookie",
            description=(
                "Host-only refresh cookie. Explicit loopback development uses ww_refresh_dev."
            ),
            auto_error=False,
        )
    ),
]


def clear_cookie(request: Request, response: Response) -> None:
    config = browser_settings(request)
    response.set_cookie(
        config.browser_cookie_name,
        max_age=0,
        expires=datetime(1970, 1, 1, tzinfo=UTC),
        path="/",
        secure=config.browser_auth_mode == "https",
        httponly=True,
        samesite="strict",
    )


def browser_access(request: Request, response: Response, pair: auth.IssuedTokens) -> BrowserAccess:
    remaining = floor((pair.session_expires_at - datetime.now(UTC)).total_seconds())
    if remaining <= 0:
        raise AuthError
    config = browser_settings(request)
    response.set_cookie(
        config.browser_cookie_name,
        pair.refresh_token,
        max_age=remaining,
        expires=pair.session_expires_at.astimezone(UTC),
        path="/",
        secure=config.browser_auth_mode == "https",
        httponly=True,
        samesite="strict",
    )
    return BrowserAccess(
        access_token=pair.access_token,
        expires_in=pair.expires_in,
        session_expires_at=pair.session_expires_at,
        session_id=pair.session_id,
    )


@router.post(
    "/login",
    response_model=BrowserAccess,
    responses={200: {"headers": COOKIE_HEADERS}, **auth_responses(*GUARD_ERRORS, 401, 409)},
    openapi_extra=GUARDED,
)
def browser_login(
    body: Login, request: Request, response: Response, db: DB, cfg: Config
) -> BrowserAccess:
    if presented_cookie(request) is not None:
        raise CatalogueError(409, "browser_session_present", "Browser session already present")
    pair = auth.login(db, cfg, body.email, body.password.get_secret_value())
    return browser_access(request, response, pair)


refresh_errors = auth_responses(*GUARD_ERRORS, 401, 409)
refresh_errors[401]["headers"] = COOKIE_HEADERS


@router.post(
    "/refresh",
    response_model=BrowserAccess,
    responses={200: {"headers": COOKIE_HEADERS}, **refresh_errors},
    openapi_extra=GUARDED,
)
def browser_refresh(
    body: BrowserRefresh,
    request: Request,
    response: Response,
    db: DB,
    cfg: Config,
    cookie: CookieCredential,
) -> BrowserAccess | JSONResponse:
    try:
        if cookie is None:
            raise AuthError
        pair = auth.rotate(db, cfg, cookie, expected_session_id=body.expected_session_id)
        return browser_access(request, response, pair)
    except AuthError:
        rejected = safe_response(401, "unauthenticated", "Invalid credentials")
        clear_cookie(request, rejected)
        return rejected


@router.post(
    "/logout",
    status_code=204,
    responses={204: {"headers": COOKIE_HEADERS}, **auth_responses(*GUARD_ERRORS, 409)},
    openapi_extra=GUARDED | {"security": [{"BrowserRefreshCookie": []}, {}]},
)
def browser_logout(body: BrowserLogout, request: Request, response: Response, db: DB) -> None:
    auth.logout_browser(db, presented_cookie(request), body.expected_session_id)
    clear_cookie(request, response)


@router.post(
    "/logout-all",
    status_code=204,
    responses={
        204: {"headers": COOKIE_HEADERS},
        **auth_responses(*GUARD_ERRORS, 401, 409, challenge=True),
    },
    openapi_extra=GUARDED | {"security": [{"HTTPBearer": [], "BrowserRefreshCookie": []}]},
)
def browser_logout_all(
    body: BrowserLogoutAll,
    request: Request,
    response: Response,
    db: DB,
    cfg: Config,
) -> None:
    scheme, token = get_authorization_scheme_param(request.headers.get("authorization"))
    cookie = presented_cookie(request)
    if scheme.lower() != "bearer" or not token or cookie is None:
        raise AuthError
    auth.logout(
        db, cfg, token, all_sessions=True, browser_binding=(cookie, body.expected_session_id)
    )
    clear_cookie(request, response)
