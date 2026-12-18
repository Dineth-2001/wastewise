from collections.abc import Callable
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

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


@router.post("/login")
def login(body: Login, response: Response, db: DB, cfg: Config) -> Tokens:
    response.headers["Cache-Control"] = "no-store"
    return auth.login(db, cfg, body.email, body.password.get_secret_value())


@router.post("/refresh")
def refresh(body: Refresh, response: Response, db: DB, cfg: Config) -> Tokens:
    response.headers["Cache-Control"] = "no-store"
    return auth.rotate(db, cfg, body.refresh_token.get_secret_value())


@router.post("/logout", status_code=204)
def logout(db: DB, cfg: Config, token: Bearer) -> None:
    auth.logout(db, cfg, token, all_sessions=False)


@router.post("/logout-all", status_code=204)
def logout_all(db: DB, cfg: Config, token: Bearer) -> None:
    auth.logout(db, cfg, token, all_sessions=True)


@router.get("/me")
def me(db: DB, user: Current) -> Profile:
    return authorization.profile(db, user)
