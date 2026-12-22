"""Settings, read from backend/.env (created on first run by run_backend scripts)."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "CommitmentOS AI"
    # MongoDB: local server (mongodb://localhost:27017) or a MongoDB Atlas connection string.
    mongodb_uri: str = "mongodb://localhost:27017"
    mongodb_db: str = "commitmentos"
    # Secret used to sign login sessions. Must be long and random; never commit it.
    jwt_secret: str = ""
    session_hours: int = 8
    # The frontend address allowed to call the API (Vite dev server).
    frontend_origin: str = "http://localhost:5173"
    # Set to true only when the site is served over https.
    cookie_secure: bool = False
    max_failed_logins: int = 5
    lockout_minutes: int = 15


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if len(s.jwt_secret) < 32:
        raise RuntimeError(
            "JWT_SECRET is missing or too short in backend/.env. "
            "Run the setup step in the README, which creates a random one for you."
        )
    return s
