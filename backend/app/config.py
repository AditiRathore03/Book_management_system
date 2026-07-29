from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


# Central configuration class for the application
class Settings(BaseSettings):

    # Load values from .env file if available
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )

    # Database connection URL (default: SQLite)
    database_url: str = "sqlite+aiosqlite:///./book_api.db"

    # JWT authentication settings
    jwt_secret: str = "dev-secret-change-me-before-deploying"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 2
    refresh_token_expire_days: int = 7

    # Reservation strategy (atomic = safe, naive = demo/testing)
    reservation_strategy: Literal["atomic", "naive"] = "atomic"

    # Allowed frontend origins for CORS
    cors_origins: list[str] = ["http://localhost:5173"]

    # Check whether the configured database is SQLite
    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


# Global settings object used throughout the project
settings = Settings()