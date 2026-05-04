from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["development", "staging", "production"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Runtime
    environment: Environment = "development"
    debug: bool = False
    log_level: LogLevel = "INFO"

    # CORS
    frontend_origin: str = "http://localhost:3000"

    # Database — async URL; alembic env.py uses the same value
    database_url: str = Field(
        default="postgresql+asyncpg://signet:signet@localhost:5432/signet",
        min_length=1,
    )

    # Cache
    redis_url: str = "redis://localhost:6379/0"

    # Clerk
    clerk_secret_key: SecretStr = SecretStr("")
    clerk_authorized_parties: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000"]
    )

    # Symmetric encryption key for at-rest user secrets (Fernet).
    # See app/core/crypto.py for generation instructions.
    backend_encryption_key: SecretStr = SecretStr("")

    # Mono.co
    mono_secret_key: SecretStr = SecretStr("")
    mono_public_key: str = ""
    mono_webhook_secret: SecretStr = SecretStr("")

    # Moralis (on-chain)
    moralis_api_key: SecretStr = SecretStr("")

    # OpenAI
    openai_api_key: SecretStr = SecretStr("")

    # Anthropic — for Claude Sonnet 4.6 narrative generation
    anthropic_api_key: SecretStr = SecretStr("")

    # openexchangerates.org — daily FX snapshots
    openexchangerates_app_id: SecretStr = SecretStr("")

    # Paystack
    paystack_secret_key: SecretStr = SecretStr("")
    paystack_webhook_secret: SecretStr = SecretStr("")

    # Signet credential issuer — Ed25519 PKCS8 PEM. Generate with:
    #   python -c "from cryptography.hazmat.primitives.asymmetric.ed25519 import \
    #     Ed25519PrivateKey; from cryptography.hazmat.primitives import serialization; \
    #     k=Ed25519PrivateKey.generate(); \
    #     print(k.private_bytes(serialization.Encoding.PEM, \
    #       serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode())"
    signet_issuer_private_key: SecretStr = SecretStr("")
    # Days a SignetTrustScore VC remains valid after issuance.
    credential_validity_days: int = 90

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings: Settings = get_settings()
