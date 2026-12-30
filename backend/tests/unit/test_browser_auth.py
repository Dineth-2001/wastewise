import asyncio
import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta, tzinfo
from email.utils import parsedate_to_datetime
from typing import Any, Self
from unittest.mock import Mock
from uuid import UUID

import psycopg
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError, TimeoutError
from starlette.types import Message, Scope

from app.api.v1 import browser_auth
from app.core.config import Settings
from app.core.security import AuthError
from app.main import create_app
from app.services import auth

PREFIX = "/api/v1/auth"
BROWSER = PREFIX + "/browser"
ORIGIN = "https://example.test"
HEADERS = {"Origin": ORIGIN, "X-WasteWise-Browser": "1", "Content-Type": "application/json"}
COOKIE = "__Host-ww_refresh"
LOGIN = {"email": "fixture@example.test", "password": "sentinel password"}
ACCESS = "synthetic-access-secret"
REFRESH = "x" * 43
SID = UUID(int=1)


def config(**kwargs: Any) -> Settings:
    return Settings(
        _env_file=None,
        database_url="postgresql+psycopg://unused@localhost/unused",
        **kwargs,
    )


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(
        create_app(config(browser_auth_mode="https", browser_auth_origin=ORIGIN)),
        base_url=ORIGIN,
    ) as session:
        yield session


def pair(deadline: datetime) -> auth.IssuedTokens:
    return auth.IssuedTokens(
        access_token=ACCESS,
        refresh_token=REFRESH,
        expires_in=900,
        session_expires_at=deadline,
        session_id=SID,
    )


@pytest.mark.parametrize(
    ("mode", "origin", "environment"),
    [
        ("https", "", "production"),
        ("https", "http://example.test", "production"),
        ("https", "https://Example.test", "production"),
        ("https", "https://example.test:443", "production"),
        ("https", "https://example.test:0", "production"),
        ("https", "https://example.test/", "production"),
        ("https", "https://example.test?", "production"),
        ("https", "https://example.test#fragment", "production"),
        ("https", "https://name@example.test", "production"),
        ("https", "https://*.example.test", "production"),
        ("https", "https://example.test\t", "production"),
        ("https", "https://[::1%25test]", "production"),
        ("https", "https://0177.0.0.1", "production"),
        ("loopback", "http://localhost:5173", "production"),
        ("loopback", "http://example.test:5173", "development"),
        ("loopback", "https://localhost:5173", "development"),
    ],
)
def test_invalid_origin_config(mode: str, origin: str, environment: str) -> None:
    with pytest.raises(ValidationError):
        config(browser_auth_mode=mode, browser_auth_origin=origin, environment=environment)


def test_loopback_requires_explicit_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    with pytest.raises(ValidationError):
        config(browser_auth_mode="loopback", browser_auth_origin="http://localhost")


@pytest.mark.parametrize(
    "origin", ["http://localhost:5173", "http://127.0.0.1:5173", "http://[::1]"]
)
def test_loopback_configuration(origin: str) -> None:
    cfg = config(
        environment="development", browser_auth_mode="loopback", browser_auth_origin=origin
    )
    assert cfg.browser_cookie_name == "ww_refresh_dev"


@pytest.mark.parametrize("path", ["login", "refresh", "logout", "logout-all"])
def test_disabled_browser_mode(path: str) -> None:
    with TestClient(create_app(config()), base_url=ORIGIN) as client:
        response = client.post(f"{BROWSER}/{path}", headers=HEADERS, json={})
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "not_found"
    assert response.headers["cache-control"] == "no-store"
    assert "set-cookie" not in response.headers


@pytest.mark.parametrize(
    ("name", "values", "status"),
    [
        ("Origin", [], 403),
        ("Origin", ["null"], 403),
        ("Origin", ["https://sibling.example.test"], 403),
        ("Origin", [ORIGIN + "/"], 403),
        ("Origin", [ORIGIN, ORIGIN], 403),
        ("Origin", [ORIGIN + ", " + ORIGIN], 403),
        ("X-WasteWise-Browser", [], 403),
        ("X-WasteWise-Browser", ["0"], 403),
        ("X-WasteWise-Browser", ["1", "1"], 403),
        ("Sec-Fetch-Site", ["same-site"], 403),
        ("Sec-Fetch-Site", ["same-origin", "cross-site"], 403),
        ("Content-Type", [], 415),
        ("Content-Type", ["application/x-www-form-urlencoded"], 415),
        ("Content-Type", ["text/plain"], 415),
        ("Content-Type", ["multipart/form-data"], 415),
        ("Content-Type", ["application/json; charset=latin1"], 415),
        ("Content-Type", ["application/json", "text/plain"], 400),
        ("Content-Type", ["application/json, text/plain"], 400),
        ("Authorization", ["Bearer " + ACCESS], 400),
        ("Authorization", ["Bearer " + ACCESS, "Bearer " + ACCESS], 400),
        ("Cookie", [f"{COOKIE}={REFRESH}", f"{COOKIE}={REFRESH}"], 400),
        ("Cookie", [f"{COOKIE}={REFRESH}; {COOKIE}=other"], 400),
    ],
)
def test_request_guard_precedes_auth(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, name: str, values: list[str], status: int
) -> None:
    login = Mock()
    monkeypatch.setattr(auth, "login", login)
    headers = [(k, v) for k, v in HEADERS.items() if k != name]
    headers.extend((name, v) for v in values)
    response = client.post(BROWSER + "/login", headers=headers, content=json.dumps(LOGIN))
    assert response.status_code == status
    assert response.headers["cache-control"] == "no-store"
    assert "set-cookie" not in response.headers
    assert set(response.json()["detail"]) == {"code", "message"}
    assert ACCESS not in response.text and REFRESH not in response.text
    login.assert_not_called()


def test_duplicate_bearer_on_logout_all(client: TestClient) -> None:
    headers = [*HEADERS.items(), ("Authorization", "Bearer x"), ("Authorization", "Bearer y")]
    assert client.post(BROWSER + "/logout-all", headers=headers, json={}).status_code == 400


def test_insecure_asgi_scheme_is_rejected_even_with_forwarded_headers(client: TestClient) -> None:
    response = client.post(
        "http://example.test" + BROWSER + "/login",
        headers=HEADERS | {"X-Forwarded-Proto": "https", "Forwarded": "proto=https"},
        json=LOGIN,
    )
    assert response.status_code == 403
    assert "set-cookie" not in response.headers


@pytest.mark.parametrize("length", [None, "1"])
def test_stream_limit_uses_actual_chunks(
    monkeypatch: pytest.MonkeyPatch, length: str | None
) -> None:
    login = Mock()
    monkeypatch.setattr(auth, "login", login)
    app = create_app(config(browser_auth_mode="https", browser_auth_origin=ORIGIN))
    raw = [(name.lower().encode(), value.encode()) for name, value in HEADERS.items()]
    if length is not None:
        raw.append((b"content-length", length.encode()))
    scope: Scope = {
        "type": "http",
        "http_version": "1.1",
        "scheme": "https",
        "method": "POST",
        "path": BROWSER + "/login",
        "query_string": b"",
        "headers": raw,
    }
    incoming = iter(
        [
            {"type": "http.request", "body": b"{" + b" " * 4095, "more_body": True},
            {"type": "http.request", "body": b" " * 4097, "more_body": True},
        ]
    )
    sent: list[Message] = []

    async def receive() -> Message:
        return next(incoming)

    async def send(message: Message) -> None:
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    assert sent[0]["status"] == 413
    assert json.loads(sent[1]["body"])["detail"]["code"] == "request_too_large"
    assert (b"cache-control", b"no-store") in sent[0]["headers"]
    assert not any(name == b"set-cookie" for name, _ in sent[0]["headers"])
    login.assert_not_called()


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("login", b"{"),
        ("login", json.dumps(LOGIN | {"unexpected": REFRESH}).encode()),
        ("refresh", json.dumps({"refresh_token": REFRESH}).encode()),
        ("refresh", b'{"expected_session_id":null}'),
        ("logout", b"{}"),
    ],
)
def test_invalid_body_is_redacted(
    client: TestClient, caplog: pytest.LogCaptureFixture, path: str, body: bytes
) -> None:
    headers = HEADERS | {"Cookie": f"{COOKIE}={REFRESH}"}
    response = client.post(f"{BROWSER}/{path}", headers=headers, content=body)
    assert response.status_code == 422
    assert response.json() == {
        "detail": {"code": "invalid_request", "message": "Invalid request"},
    }
    assert "set-cookie" not in response.headers
    for sentinel in (LOGIN["password"], REFRESH, ACCESS):
        assert sentinel not in response.text + caplog.text


@pytest.mark.parametrize("secure", [True, False])
def test_cookie_lifetime_rounds_down_and_clears_matching_scope(
    monkeypatch: pytest.MonkeyPatch, secure: bool
) -> None:
    now = datetime(2026, 12, 30, tzinfo=UTC, microsecond=600_000)

    class Clock(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> Self:
            return cls.fromtimestamp(now.timestamp(), tz)

    monkeypatch.setattr(browser_auth, "datetime", Clock)
    deadline = now + timedelta(seconds=3, microseconds=600_000)
    result = Mock(return_value=pair(deadline))
    monkeypatch.setattr(auth, "login", result)
    origin = ORIGIN if secure else "http://localhost:5173"
    cfg = config(
        environment="development",
        browser_auth_mode="https" if secure else "loopback",
        browser_auth_origin=origin,
    )
    with TestClient(create_app(cfg), base_url=origin) as client:
        headers = HEADERS | {"Origin": origin, "Content-Type": 'application/json; Charset="UTF-8"'}
        name = cfg.browser_cookie_name
        response = client.post(BROWSER + "/login", headers=headers, json=LOGIN)
        assert response.status_code == 200
        assert response.json() == {
            "access_token": ACCESS,
            "expires_in": 900,
            "session_id": str(SID),
            "session_expires_at": deadline.isoformat().replace("+00:00", "Z"),
            "token_type": "bearer",
        }
        cookie = response.headers["set-cookie"]
        assert cookie.startswith(f"{name}={REFRESH};")
        assert "Max-Age=3" in cookie and "Path=/" in cookie
        assert "HttpOnly" in cookie and "SameSite=strict" in cookie
        assert ("Secure" in cookie) == secure and "Domain" not in cookie
        expires = next(
            part.split("=", 1)[1] for part in cookie.split("; ") if part.startswith("expires=")
        )
        assert parsedate_to_datetime(expires) == deadline.replace(microsecond=0)
        conflict = client.post(
            BROWSER + "/login",
            headers=headers | {"Cookie": f"{name}={REFRESH}"},
            json=LOGIN,
        )
        assert conflict.status_code == 409 and "set-cookie" not in conflict.headers
        result.assert_called_once()
        monkeypatch.setattr(auth, "logout_browser", Mock())
        cleared = client.post(
            BROWSER + "/logout", headers=headers, json={"expected_session_id": None}
        )
        assert cleared.status_code == 204
        deletion = cleared.headers["set-cookie"]
        assert deletion.startswith(f'{name}="";')
        assert "Max-Age=0" in deletion and "Path=/" in deletion and "1970" in deletion
        assert "HttpOnly" in deletion and "SameSite=strict" in deletion and "Domain" not in deletion
        assert ("Secure" in deletion) == secure


def test_refresh_with_less_than_one_second_remaining_clears_cookie(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        auth, "rotate", Mock(return_value=pair(datetime.now(UTC) + timedelta(milliseconds=900)))
    )
    rejected = client.post(
        BROWSER + "/refresh",
        headers=HEADERS | {"Cookie": f"{COOKIE}={REFRESH}"},
        json={},
    )
    assert rejected.status_code == 401
    assert "Max-Age=0" in rejected.headers["set-cookie"]
    assert ACCESS not in rejected.text and REFRESH not in rejected.text


@pytest.mark.parametrize(
    ("failure", "status"),
    [(TimeoutError, 503), (psycopg.OperationalError, 503), (SQLAlchemyError, 500)],
)
def test_uncertain_refresh_failure_does_not_retry_or_set_cookie(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failure: type[Exception],
    status: int,
) -> None:
    rotate = Mock(side_effect=failure(REFRESH))
    monkeypatch.setattr(auth, "rotate", rotate)
    response = client.post(
        BROWSER + "/refresh",
        headers=HEADERS | {"Cookie": f"{COOKIE}={REFRESH}"},
        json={},
    )
    assert response.status_code == status and "set-cookie" not in response.headers
    assert "www-authenticate" not in response.headers
    assert REFRESH not in response.text + caplog.text
    rotate.assert_called_once()


def test_cookie_only_cannot_access_business_routes(client: TestClient) -> None:
    cookie = {"Cookie": f"{COOKIE}={REFRESH}"}
    for path in (PREFIX + "/me", "/api/v1/organizations"):
        response = client.get(path, headers=cookie)
        assert response.status_code == 401
        assert response.headers["www-authenticate"] == "Bearer"
    assert (
        client.options(
            BROWSER + "/refresh", headers={"Origin": "https://untrusted.test"}
        ).headers.get("access-control-allow-origin")
        is None
    )


def test_auth_openapi_matches_runtime(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    schema = client.get("/openapi.json").json()
    paths = schema["paths"]
    methods = {"get", "post", "put", "patch", "delete", "options", "head", "trace"}
    ids = [op["operationId"] for p in paths.values() for verb, op in p.items() if verb in methods]
    assert len(ids) == len(set(ids)) == 87 and len(paths) == 69
    for method, path, status in (
        ("post", "/login", 200),
        ("post", "/refresh", 200),
        ("post", "/logout", 204),
        ("post", "/logout-all", 204),
        ("get", "/me", 200),
    ):
        op = paths[PREFIX + path][method]
        body_endpoint = path in {"/login", "/refresh"}
        errors = {401, 500, 503} | ({422} if body_endpoint else set())
        if path == "/refresh":
            errors.add(400)
        assert set(op["responses"]) == {str(s) for s in errors | {status}}
        assert "Cache-Control" in op["responses"][str(status)]["headers"]
        for code in errors:
            entry = op["responses"][str(code)]
            assert entry["content"]["application/json"]["schema"]["$ref"].endswith("/ErrorResponse")
            assert "Cache-Control" in entry["headers"]
            assert ("WWW-Authenticate" in entry["headers"]) == (code == 401 and not body_endpoint)
        if body_endpoint:
            invalid = client.post(PREFIX + path, json={})
            assert invalid.status_code == 422 and invalid.headers["cache-control"] == "no-store"
            assert invalid.json()["detail"]["code"] == "invalid_request"
        else:
            invalid = client.request(method, PREFIX + path)
            assert invalid.status_code == 401 and invalid.headers["www-authenticate"] == "Bearer"
    assert paths[BROWSER + "/logout-all"]["post"]["security"] == [
        {"HTTPBearer": [], "BrowserRefreshCookie": []},
    ]
    assert "refresh_token" not in schema["components"]["schemas"]["BrowserAccess"]["properties"]
    monkeypatch.setattr(auth, "login", Mock(side_effect=AuthError))
    failure = client.post(PREFIX + "/login", json=LOGIN)
    assert failure.status_code == 401 and "www-authenticate" not in failure.headers
    assert failure.json()["detail"]["code"] == "unauthenticated"
    monkeypatch.setattr(auth, "login", Mock(side_effect=SQLAlchemyError(REFRESH)))
    assert client.post(PREFIX + "/login", json=LOGIN).json()["detail"]["code"] == "internal_error"
    monkeypatch.setattr(auth, "login", Mock(side_effect=TimeoutError(REFRESH)))
    assert client.post(PREFIX + "/login", json=LOGIN).json()["detail"]["code"] == "unavailable"
    rotate = Mock(return_value=pair(datetime.now(UTC) + timedelta(minutes=5)))
    monkeypatch.setattr(auth, "rotate", rotate)
    mixed = client.post(
        PREFIX + "/refresh",
        json={"refresh_token": REFRESH},
        headers={"Cookie": f"{COOKIE}={REFRESH}"},
    )
    assert mixed.status_code == 400 and mixed.json()["detail"]["code"] == "ambiguous_credentials"
    rotate.assert_not_called()
    legacy = client.post(PREFIX + "/refresh", json={"refresh_token": REFRESH})
    assert legacy.status_code == 200
    assert set(legacy.json()) == {
        "access_token",
        "refresh_token",
        "expires_in",
        "token_type",
        "session_expires_at",
    }
    assert "set-cookie" not in legacy.headers
