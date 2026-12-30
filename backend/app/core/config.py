import re
from ipaddress import IPv4Address, IPv6Address, ip_address
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT / ".env", extra="ignore", hide_input_in_errors=True
    )

    app_name: str = "WasteWise AI"
    environment: str = "development"
    database_url: SecretStr
    db_connect_timeout_seconds: int = Field(default=3, ge=1, le=300)
    db_pool_timeout_seconds: int = Field(default=5, ge=1, le=300)
    db_statement_timeout_ms: int = Field(default=3000, ge=0)
    migration_statement_timeout_ms: int = Field(default=120000, ge=1)
    browser_auth_mode: Literal["disabled", "https", "loopback"] = "disabled"
    browser_auth_origin: str = ""

    @property
    def browser_cookie_name(self) -> str:
        return "ww_refresh_dev" if self.browser_auth_mode == "loopback" else "__Host-ww_refresh"

    @model_validator(mode="after")
    def validate_browser_auth(self) -> "Settings":
        if self.browser_auth_mode == "disabled":
            return self
        loopback = self.browser_auth_mode == "loopback"
        if loopback and (
            self.environment != "development" or "environment" not in self.model_fields_set
        ):
            raise ValueError("Loopback browser authentication requires explicit development mode")
        scheme = "http" if loopback else "https"
        try:
            origin = urlsplit(self.browser_auth_origin)
            host, port = origin.hostname, origin.port
            if not host or origin.scheme != scheme or port == 0:
                raise ValueError
            address: IPv4Address | IPv6Address | None
            try:
                address = ip_address(host)
            except ValueError:
                address = None
            if address is None:
                # Require browser-serialized ASCII DNS names, including an ASCII TLD.
                labels = host.split(".")
                if len(host) > 253 or not re.fullmatch(r"[a-z].*", labels[-1]):
                    raise ValueError
                if not all(
                    re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", x) for x in labels
                ):
                    raise ValueError
                authority = host
            else:
                if "%" in host:
                    raise ValueError
                authority = f"[{address}]" if address.version == 6 else str(address)
            if loopback and host != "localhost" and not (address and address.is_loopback):
                raise ValueError
            default_port = 80 if loopback else 443
            suffix = f":{port}" if port is not None and port != default_port else ""
            if self.browser_auth_origin != f"{scheme}://{authority}{suffix}":
                raise ValueError
        except ValueError:
            raise ValueError(
                "Browser authentication requires a canonical origin for its mode"
            ) from None
        return self

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: SecretStr) -> SecretStr:
        try:
            url = make_url(value.get_secret_value())
            if url.drivername != "postgresql+psycopg":
                raise ValueError
        except Exception:
            raise ValueError("DATABASE_URL must be a postgresql+psycopg URL") from None
        return value
