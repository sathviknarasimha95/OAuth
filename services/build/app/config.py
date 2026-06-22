from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="BUILD_", extra="ignore")

    bff_url: str = "http://bff:8080"
    jwks_url: str = "http://bff:8080/.well-known/jwks.json"
    audience: str = "build-service"
    target_org: str = "acme"


settings = Settings()
