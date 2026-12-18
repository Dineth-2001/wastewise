from pathlib import Path

from pydantic import Field, SecretStr, field_validator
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
