from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    service_name: str = "fasa-social-dashboard"
    frontend_origin: str = "http://localhost:5173"

    mysql_host: str = "localhost"
    mysql_port: int = 3306
    mysql_database: str = "fasa_social"
    mysql_user: str = "fasa_social"
    mysql_password: str = ""

    asset_storage_backend: str = "local"
    asset_storage_path: str = "/app/storage/assets"
    asset_public_base_url: str = "http://localhost:8000/public/assets"
    asset_public_verify_base_url: str | None = None
    asset_max_size_mb: int = 50

    metrics_collect_secret: str = ""
    metrics_late_tolerance_hours: int = 2
    metrics_max_attempts: int = 3
    metrics_claim_lease_minutes: int = 15
    metrics_max_windows_per_run: int = 100

    n8n_instagram_metrics_webhook_url: str = ""
    n8n_facebook_metrics_webhook_url: str = ""
    n8n_webhook_token: str = ""
    n8n_webhook_timeout_seconds: float = 30.0

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()
