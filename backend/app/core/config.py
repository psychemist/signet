from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Runtime
    environment: Literal["development", "staging", "production"] = "development"
    debug: bool = False
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # CORS
    frontend_origin: str = "http://localhost:3000"

    # Database
    database_url: str = Field(
        default="postgresql+asyncpg://signet:signet@localhost:5432/signet"
    )

    # Cache
    redis_url: str = "redis://localhost:6379/0"

    # Clerk
    clerk_secret_key: str = ""
    clerk_authorized_parties: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])

    # Data integrations
    mono_secret_key: str = ""
    mono_public_key: str = ""
    mono_webhook_secret: str = ""

    moralis_api_key: str = ""

    # AI
    openai_api_key: str = ""

    # Payments
    paystack_secret_key: str = ""
    paystack_webhook_secret: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
