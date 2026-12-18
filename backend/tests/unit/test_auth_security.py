import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from pwdlib.hashers.argon2 import Argon2Hasher
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.security import AuthError, AuthSettings, decode, digest, issue, passwords
from scripts.bootstrap_admin import bootstrap


@pytest.mark.parametrize(
    "change",
    [
        "expired",
        "future",
        "aud",
        "iss",
        "sid",
        "sub",
        "signature",
        "type",
        "alg",
        "missing",
        "long",
        "malformed",
        "string_date",
        "boolean_date",
        "extra_header",
        "extra_claim",
    ],
)
def test_jwt_contract(change: str) -> None:
    cfg = AuthSettings()
    now = datetime.now(UTC)
    uid, sid = uuid4(), uuid4()
    token, ttl = issue(cfg, uid, sid, now, now + timedelta(seconds=10))
    assert 1 <= ttl <= 10
    assert decode(cfg, token) == (uid, sid)
    claims = jwt.decode(token, options={"verify_signature": False})
    headers = {"typ": "at+jwt"}
    key = cfg.key()
    alg = "HS256"
    match change:
        case "expired":
            claims.update(iat=int(now.timestamp()) - 10, exp=int(now.timestamp()) - 1)
        case "future":
            claims.update(iat=int(now.timestamp()) + 20, exp=int(now.timestamp()) + 40)
        case "aud" | "iss":
            claims[change] = "another-service"
        case "sid" | "sub":
            claims[change] = 123
        case "signature":
            key = secrets.token_bytes(32)
        case "type":
            headers["typ"] = "JWT"
        case "alg":
            alg = "HS384"
            key = secrets.token_bytes(48)
        case "missing":
            del claims["sid"]
        case "long":
            claims["exp"] = claims["iat"] + 901
        case "string_date":
            claims["exp"] = str(claims["exp"])
        case "boolean_date":
            claims["iat"] = True
        case "extra_header":
            headers["kid"] = "unknown"
        case "extra_claim":
            claims["role"] = "organization_admin"
    invalid = (
        "invalid"
        if change == "malformed"
        else jwt.encode(claims, key, algorithm=alg, headers=headers)
    )
    with pytest.raises(AuthError):
        decode(cfg, invalid)


def test_no_issuance_past_session_expiry() -> None:
    now = datetime.now(UTC)
    with pytest.raises(AuthError):
        issue(AuthSettings(), uuid4(), uuid4(), now, now)


def test_token_lifetime_defaults_and_maximum(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ACCESS_TTL_SECONDS", raising=False)
    monkeypatch.delenv("SESSION_TTL_SECONDS", raising=False)
    cfg = AuthSettings(_env_file=None)
    assert cfg.access_ttl_seconds == 900
    assert cfg.session_ttl_seconds == 604800

    now = datetime.now(UTC)
    uid, sid = uuid4(), uuid4()
    token, ttl = issue(cfg, uid, sid, now, now + timedelta(days=7))
    assert ttl == 900
    assert decode(cfg, token) == (uid, sid)


def test_access_lifetime_rejects_environment_override_above_maximum(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ACCESS_TTL_SECONDS", "901")
    with pytest.raises(ValidationError, match="access_ttl_seconds"):
        AuthSettings(session_ttl_seconds=604800)


def test_access_lifetime_cannot_exceed_session_lifetime() -> None:
    with pytest.raises(ValidationError, match="Access lifetime exceeds session lifetime"):
        AuthSettings(access_ttl_seconds=900, session_ttl_seconds=899)


@pytest.mark.parametrize("weak", ["short", "A" * 43, "", "a" * 45])
def test_signing_configuration_rejects_invalid_secret(
    monkeypatch: pytest.MonkeyPatch, weak: str
) -> None:
    monkeypatch.setenv("JWT_SECRET", weak)
    with pytest.raises(ValidationError) as exc:
        AuthSettings()
    if weak:
        assert weak not in str(exc.value)


def test_password_upgrade_and_random_salts() -> None:
    password = "  " + secrets.token_urlsafe(20) + " café "
    legacy = Argon2Hasher(time_cost=1, memory_cost=8192).hash(password)
    ok, replacement = passwords.verify_and_update(password, legacy)
    assert ok and replacement and replacement.startswith("$argon2id$")
    assert passwords.verify_and_update(password, replacement) == (True, None)
    assert not passwords.verify(password.strip(), replacement)
    assert passwords.hash(password) != replacement


@pytest.mark.parametrize("value", ["short", "administrator123", "a" * 129, " " * 16])
def test_bootstrap_rejects_weak_password(value: str) -> None:
    with Session() as db, pytest.raises(ValueError, match="password"):
        bootstrap(
            db,
            organization="Test",
            business_type="other",
            currency="USD",
            name="Test",
            email="test@example.test",
            password=value,
        )


def test_refresh_digest_format() -> None:
    raw = secrets.token_urlsafe(32)
    assert len(digest(raw)) == 32
    with pytest.raises(AuthError):
        digest(raw + "=")
