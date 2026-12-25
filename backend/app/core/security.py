import base64
import hashlib
import re
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher
from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.config import ROOT


class AuthError(Exception):
    """Invalid credentials; deliberately carries no input data."""


class AuthSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT / ".env", extra="ignore", hide_input_in_errors=True
    )
    jwt_secret: SecretStr
    jwt_issuer: str = Field(default="wastewise", min_length=1)
    jwt_audience: str = Field(default="wastewise-api", min_length=1)
    access_ttl_seconds: int = Field(default=900, ge=1, le=900)
    session_ttl_seconds: int = Field(default=604800, ge=1, le=31536000)

    @field_validator("jwt_secret")
    @classmethod
    def strong_key(cls, secret: SecretStr) -> SecretStr:
        value = secret.get_secret_value()
        if not re.fullmatch(r"[A-Za-z0-9_-]{43,128}", value):
            raise ValueError("A random unpadded base64url signing key is required")
        raw = base64.urlsafe_b64decode(value + "===")
        if (
            len(raw) < 32
            or len(set(raw)) < 8
            or base64.urlsafe_b64encode(raw).decode().rstrip("=") != value
        ):
            raise ValueError("Invalid signing key")
        return secret

    @model_validator(mode="after")
    def valid_ttl(self) -> "AuthSettings":
        if self.access_ttl_seconds > self.session_ttl_seconds:
            raise ValueError("Access lifetime exceeds session lifetime")
        return self

    def key(self) -> bytes:
        return base64.urlsafe_b64decode(self.jwt_secret.get_secret_value() + "===")


passwords = PasswordHash((Argon2Hasher(memory_cost=65536, time_cost=3, parallelism=1),))
DUMMY_HASH = passwords.hash(secrets.token_urlsafe(32))


def digest(raw: str) -> bytes:
    if (
        not re.fullmatch(r"[A-Za-z0-9_-]{43}", raw)
        or base64.urlsafe_b64encode(base64.urlsafe_b64decode(raw + "=")).decode().rstrip("=") != raw
    ):
        raise AuthError
    return hashlib.sha256(raw.encode("ascii")).digest()


def issue(
    cfg: AuthSettings, uid: UUID, sid: UUID, now: datetime, deadline: datetime
) -> tuple[str, int]:
    iat = int(now.timestamp())
    exp = int(min(now + timedelta(seconds=cfg.access_ttl_seconds), deadline).timestamp())
    if exp <= iat:
        raise AuthError
    return jwt.encode(
        dict(
            sub=str(uid), sid=str(sid), iss=cfg.jwt_issuer, aud=cfg.jwt_audience, iat=iat, exp=exp
        ),
        cfg.key(),
        algorithm="HS256",
        headers={"typ": "at+jwt"},
    ), exp - iat


def decode(
    cfg: AuthSettings, token: str, *, reference_at: datetime | None = None
) -> tuple[UUID, UUID]:
    try:
        if len(token) > 4096 or jwt.get_unverified_header(token) != {
            "alg": "HS256",
            "typ": "at+jwt",
        }:
            raise AuthError
        data = jwt.decode(
            token,
            cfg.key(),
            algorithms=["HS256"],
            issuer=cfg.jwt_issuer,
            audience=cfg.jwt_audience,
            options={
                "require": ["iat", "exp", "sub", "sid", "iss", "aud"],
                "strict_aud": True,
                "verify_iat": reference_at is None,
                "verify_exp": reference_at is None,
            },
        )
        if set(data) != {"sub", "sid", "iss", "aud", "iat", "exp"}:
            raise AuthError
        uid, sid = UUID(data["sub"]), UUID(data["sid"])
        if (
            (str(uid), str(sid)) != (data["sub"], data["sid"])
            or any(type(data[k]) is not int for k in ("iat", "exp"))
            or not 0 < data["exp"] - data["iat"] <= cfg.access_ttl_seconds
            or data["iat"] > (reference_at or datetime.now(UTC)).timestamp()
            or (reference_at is not None and data["exp"] <= reference_at.timestamp())
        ):
            raise AuthError
        return uid, sid
    except (jwt.PyJWTError, ValueError, TypeError, AttributeError, OverflowError):
        raise AuthError from None
