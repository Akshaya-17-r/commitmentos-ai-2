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

    # Phase 2: Gmail and AI. Leave empty to run without them; the app shows how to set them up.
    # Google Cloud OAuth client (type "Web application"); its redirect URI must be google_redirect_uri.
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:5173/api/gmail/callback"
    # Gemini API key from https://aistudio.google.com/apikey and the model to use.
    gemini_api_key: str = ""
    gemini_model: str = "gemini-flash-latest"
    # Key that encrypts Gmail refresh tokens in the database (setup creates it).
    token_encryption_key: str = ""
    # How often to check connected mailboxes for new mail, in minutes (0 turns it off).
    gmail_sync_minutes: int = 10
    # Minutes between follow-up rounds (reminders, overdue chasers). 0 turns them off.
    followup_minutes: int = 15
    # Working hours used when suggesting meeting times (24-hour HH:MM, local time).
    work_start: str = "09:30"
    work_end: str = "18:30"
    # Time zone used to read "tomorrow", "Friday" and so on in emails.
    timezone: str = "Asia/Kolkata"

    @property
    def gmail_configured(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret and self.token_encryption_key)

    @property
    def ai_configured(self) -> bool:
        return bool(self.gemini_api_key)


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if len(s.jwt_secret) < 32:
        raise RuntimeError(
            "JWT_SECRET is missing or too short in backend/.env. "
            "Run the setup step in the README, which creates a random one for you."
        )
    return s
