from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal, final

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


@final
class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(Path(__file__).resolve().parent.parent / ".env"),),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    MODE: Literal["DEV", "TEST", "PROD"] = "DEV"
    LOG_LEVEL: str = "INFO"

    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/courier"

    ALLOWED_HOSTS: str = "localhost,0.0.0.0,127.0.0.1,test"
    BASE_URL: str = "https://dev.courier.ru"
    WEBAPP_URL: str = "https://labhealth.pro/webapp/"

    SECRET_KEY: str = "xxx"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRES_MINUTES: int = 15 * 24 * 60  # 15 days
    URL_TOKEN_EXPIRE_SECONDS: int = 60 * 60  # 1 hour
    URL_TOKEN_SALT: str = "zzz"

    REFRESH_COOKIE_NAME: str = "refresh"
    SUB: str = "sub"
    EXP: str = "exp"
    IAT: str = "iat"
    JTI: str = "jti"

    BOT_TOKEN: SecretStr
    SUPPORT_GROUP_ID: int
    SUPPORT_GROUP_ADMIN_IDS: Annotated[tuple[int, ...], NoDecode]
    TELEGRAM_SECRET_TOKEN: str = "abcdefghijklmnopqrstuvwxyz"

    # Support chat translation, through any OpenAI-compatible API. Needs both the URL and the key.
    OPENAI_BASE_URL: str | None = None
    OPENAI_KEY: SecretStr | None = None
    OPENAI_MODEL: str = "deepseek-v4.1-flash"
    # Voice and video messages are transcribed by OpenAI itself.
    OPENAI_TRANSCRIPTION_KEY: SecretStr | None = None
    OPENAI_TRANSCRIPTION_MODEL: str = "gpt-4o-mini-transcribe"

    TELEGRAM_LOGIN_CLIENT_ID: int | None = None
    TELEGRAM_LOGIN_CLIENT_SECRET: str | None = None

    DEV_CHAT_ID: int | None = None
    TELEGRAM_AUTH_MAX_AGE_SECONDS: int = 300
    MAX_ACTIVE_REQUESTS_PER_USER: int = 5

    # Daily dumps are also copied to Google Drive, encrypted, when all four are set.
    GOOGLE_CLIENT_ID: str | None = None
    GOOGLE_CLIENT_SECRET: SecretStr | None = None
    GOOGLE_REFRESH_TOKEN: SecretStr | None = None
    BACKUP_AGE_RECIPIENT: str | None = None

    @model_validator(mode="after")
    def use_test_database(self) -> "Settings":
        if self.MODE == "TEST":
            self.DATABASE_URL = "sqlite+aiosqlite:///:memory:"
        return self

    @field_validator("SUPPORT_GROUP_ADMIN_IDS", mode="before")
    @classmethod
    def parse_admin_ids(cls, value: object) -> object:
        """Accept a comma-separated list in environment files."""
        if isinstance(value, str):
            return tuple(int(item.strip()) for item in value.split(",") if item.strip())
        return value


@lru_cache()
def get_settings() -> Settings:
    # BaseSettings resolves required values from environment sources at runtime.
    return Settings()  # pyright: ignore[reportCallIssue]
