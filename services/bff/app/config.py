from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="BFF_", extra="ignore")

    env: str = "dev"
    public_origin: str = "http://localhost:8080"

    # GitHub App
    github_app_id: str = ""
    github_client_id: str = ""
    github_client_secret: str = ""
    github_installation_id: str = ""
    github_app_private_key_path: Path = Path("/run/secrets/github-app/private-key.pem")

    # Internal JWT keypair
    internal_jwt_private_key_path: Path = Path("/run/secrets/bff-jwt/private.pem")
    internal_jwt_public_key_path: Path = Path("/run/secrets/bff-jwt/public.pem")
    internal_jwt_kid_path: Path = Path("/run/secrets/bff-jwt/kid")

    # Stores
    redis_url: str = "redis://redis:6379/0"
    postgres_dsn: str = "postgresql+asyncpg://console:console@postgres:5432/console"

    # Roles
    role_mappings_json: str = Field(default='{"platform-admins":"access-admin","devops":"build-operator","developers":"developer"}')

    # Downstream services
    repo_service_url: str = "http://repo-service:8081"
    build_service_url: str = "http://build-service:8082"
    access_service_url: str = "http://access-service:8083"

    # Sessions
    session_cookie_name: str = "sid"
    session_ttl_seconds: int = 8 * 3600


settings = Settings()
