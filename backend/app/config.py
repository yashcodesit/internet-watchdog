from pathlib import Path

from pydantic import EmailStr, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[2] / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    postgres_user: str
    postgres_host: str = "127.0.0.1"
    postgres_db: str
    postgres_password: SecretStr = Field(min_length=1)
    postgres_cloud: bool = False
    postgres_port: int = Field(default=5433, ge=1, le=65535)
    telegram_bot_username: str | None = Field(
        default=None, pattern=r"^[A-Za-z0-9_]{5,32}$"
    )
    telegram_bot_token: SecretStr | None = None
    serpapi_key: SecretStr | None = None
    amazon_client_id: SecretStr | None = None
    amazon_client_secret: SecretStr | None = None
    amazon_partner_tag: str | None = None
    amazon_tracking_approved: bool = False
    smtp_host: str | None = None
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_from: EmailStr | None = None
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
