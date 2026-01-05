"""Application configuration."""

from typing import List, Optional
from pydantic_settings import BaseSettings
from functools import lru_cache


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    # App
    app_name: str = "CloudFileIndex"
    debug: bool = False

    # Database (SQLite for local, PostgreSQL for production)
    database_url: str = "sqlite+aiosqlite:///./cloudfileindex.db"

    # Redis
    redis_url: str = "redis://localhost:6379/0"

    # Auth
    jwt_secret_key: str = "change-me-in-production"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30

    # Anthropic
    anthropic_api_key: Optional[str] = None

    # Microsoft OneDrive
    microsoft_client_id: Optional[str] = None
    microsoft_client_secret: Optional[str] = None
    microsoft_tenant_id: str = "common"

    # Google Drive
    google_client_id: Optional[str] = None
    google_client_secret: Optional[str] = None

    # iDrive (S3-compatible)
    idrive_access_key: Optional[str] = None
    idrive_secret_key: Optional[str] = None
    idrive_endpoint: Optional[str] = None

    # Server
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    cors_origins: List[str] = ["http://localhost:3000"]

    class Config:
        env_file = ".env"
        case_sensitive = False


@lru_cache()
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()
