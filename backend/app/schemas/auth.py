from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from pydantic.json_schema import SkipJsonSchema


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=1, max_length=255)
    password: SecretStr = Field(min_length=1, max_length=128)

    @field_validator("password")
    @classmethod
    def byte_limit(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value().encode()) > 512:
            raise ValueError("Password exceeds byte limit")
        return value


class Refresh(BaseModel):
    model_config = ConfigDict(extra="forbid")
    refresh_token: SecretStr = Field(min_length=43, max_length=43)


class Access(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    session_expires_at: datetime


class Tokens(Access):
    refresh_token: str


class BrowserAccess(Access):
    session_id: UUID


class BrowserRefresh(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_session_id: UUID | SkipJsonSchema[None] = Field(default_factory=lambda: None)

    @field_validator("expected_session_id")
    @classmethod
    def omit_instead_of_null(cls, value: UUID | None) -> UUID:
        if value is None:
            raise ValueError("Omit expected_session_id when the session is unknown")
        return value


class BrowserLogout(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_session_id: UUID | None


class BrowserLogoutAll(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_session_id: UUID


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    detail: ErrorDetail


class OrgGrant(BaseModel):
    organization_id: UUID
    name: str
    role: str


class StoreGrant(BaseModel):
    organization_id: UUID
    store_id: UUID
    name: str
    role: str


class Profile(BaseModel):
    id: UUID
    full_name: str
    email: str
    organizations: list[OrgGrant]
    stores: list[StoreGrant]
