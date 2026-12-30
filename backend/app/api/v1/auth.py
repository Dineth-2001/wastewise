from collections.abc import Callable
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.api.auth_errors import NO_STORE, auth_responses
from app.api.browser_guard import ambiguous_credentials, browser_settings, cookie_values
from app.api.deps import get_session
from app.core.security import AuthError, AuthSettings
from app.models import User
from app.schemas.auth import Login, Profile, Refresh, Tokens
from app.services import auth, authorization

router = APIRouter(prefix="/auth", tags=["auth"])
DB = Annotated[Session, Depends(get_session)]


def settings(request: Request) -> AuthSettings:
    return cast(AuthSettings, request.app.state.auth_settings)


Config = Annotated[AuthSettings, Depends(settings)]


def bearer(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
    ],
) -> str:
    if not credentials:
        raise AuthError
    return credentials.credentials


Bearer = Annotated[str, Depends(bearer)]


def current_user(db: DB, cfg: Config, token: Bearer) -> User:
    return auth.authenticated(db, cfg, token)[0]


Current = Annotated[User, Depends(current_user)]


def require_org(permission: str) -> Callable[..., None]:
    def check(organization_id: UUID, db: DB, user: Current) -> None:
        authorization.authorize(db, user, organization_id, permission)

    return check


def require_store(permission: str) -> Callable[..., None]:
    def check(organization_id: UUID, store_id: UUID, db: DB, user: Current) -> None:
        authorization.authorize(db, user, organization_id, permission, store_id)

    return check


@router.post("/login", responses={200: {"headers": NO_STORE}, **auth_responses(401, 422)})
def login(body: Login, response: Response, db: DB, cfg: Config) -> Tokens:
    response.headers["Cache-Control"] = "no-store"
    return auth.login(db, cfg, body.email, body.password.get_secret_value())


@router.post("/refresh", responses={200: {"headers": NO_STORE}, **auth_responses(400, 401, 422)})
def refresh(body: Refresh, request: Request, response: Response, db: DB, cfg: Config) -> Tokens:
    config = browser_settings(request)
    if config.browser_auth_mode != "disabled" and cookie_values(
        request, config.browser_cookie_name
    ):
        raise ambiguous_credentials()
    response.headers["Cache-Control"] = "no-store"
    return auth.rotate(db, cfg, body.refresh_token.get_secret_value())


@router.post(
    "/logout",
    status_code=204,
    responses={204: {"headers": NO_STORE}, **auth_responses(401, challenge=True)},
)
def logout(response: Response, db: DB, cfg: Config, token: Bearer) -> None:
    auth.logout(db, cfg, token, all_sessions=False)
    response.headers["Cache-Control"] = "no-store"


@router.post(
    "/logout-all",
    status_code=204,
    responses={204: {"headers": NO_STORE}, **auth_responses(401, challenge=True)},
)
def logout_all(response: Response, db: DB, cfg: Config, token: Bearer) -> None:
    auth.logout(db, cfg, token, all_sessions=True)
    response.headers["Cache-Control"] = "no-store"


@router.get("/me", responses={200: {"headers": NO_STORE}, **auth_responses(401, challenge=True)})
def me(response: Response, db: DB, user: Current) -> Profile:
    response.headers["Cache-Control"] = "no-store"
    return authorization.profile(db, user)
