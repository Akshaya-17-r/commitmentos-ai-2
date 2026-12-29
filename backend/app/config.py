"""Settings, read from backend/.env (created on first run by run_backend scripts)."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")
    render_external_url: str = ""  # set by Render itself, e.g. https://commitmentos.onrender.com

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
    trust_proxy: bool = False  # true on a host such as Render, where a load balancer passes requests on
    serve_frontend: bool = True  # serve the built website (frontend/dist) from this server when it exists
    max_failed_logins: int = 5
    lockout_minutes: int = 15
    # Phase 17: per-network limit on wrong sign-ins (on top of the per-account lockout above)
    ip_max_failures: int = 20
    ip_window_minutes: int = 15
    # Roles that must use two-step sign-in (authenticator app), e.g. "hr" or "hr,manager". Empty = optional for everyone.
    require_2fa_roles: str = ""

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
    # Phase 11: planning core (paper Eq. 2-5). Lunch is taken out of each working day.
    lunch_start: str = "13:00"
    lunch_minutes: int = 60
    default_task_hours: float = 2.0  # effort for a task with no estimate
    hours_per_point: float = 4.0  # Jira story point -> hours
    daily_focus_cap_hours: float = 6.0  # most task hours the planner puts on one day
    # Delegation weights (K skill, A availability, C spare capacity, P reliability): "tuned" = 0.40,0.10,0.50,0.00
    # (best in the paper's study), "default" = 0.40,0.25,0.25,0.10, or four numbers like "0.4,0.1,0.5,0".
    delegation_weights: str = "tuned"
    # Leave handover (Algorithm 1): propose moving work that can't be finished before leave.
    handover_enabled: bool = True

    # Phase 16: Zoom links for meetings (Server-to-Server OAuth app, scope meeting:write:meeting:admin).
    zoom_account_id: str = ""
    zoom_client_id: str = ""
    zoom_client_secret: str = ""
    zoom_host: str = ""  # email of the Zoom user who hosts; empty = the app's owner
    # Phase 16: Notion export (internal integration token; share the parent page with the integration).
    notion_token: str = ""
    notion_parent_page_id: str = ""
    # Phase 16: what Microsoft sign-in may read: any of chat, mail, calendar (comma-separated).
    ms_features: str = "chat,mail,calendar"
    # Phase 16: let people save reports to Google Drive (adds the drive.file scope at Google sign-in).
    google_drive_enabled: bool = True

    # Where people open the app; used for links in Slack and Teams messages.
    app_url: str = "http://localhost:5173"

    # Phase 12: Slack. Bot token (xoxb-) for messages; app-level token (xapp-) for Socket Mode, which receives
    # /commitment, buttons and messages over an outgoing connection, so no public URL is needed.
    slack_bot_token: str = ""
    slack_app_token: str = ""
    slack_digest_channel: str = ""  # channel ID, e.g. C0123ABCD
    slack_read_channels: str = ""  # comma-separated channel IDs whose messages the AI reads for tasks
    slack_digest_time: str = "09:15"

    # Phase 12: Microsoft Teams. A Teams Workflow (Power Automate) webhook posts cards to people and channels;
    # Microsoft sign-in (Graph, delegated Chat.Read) lets each person turn their Teams chats into tasks.
    teams_workflow_url: str = ""
    teams_digest_channel_name: str = ""  # shown in the app only; the workflow decides where digests go
    ms_client_id: str = ""
    ms_client_secret: str = ""
    ms_tenant: str = "organizations"
    ms_redirect_uri: str = "http://localhost:5173/api/teams/callback"
    teams_sync_minutes: int = 10
    # Phase 7: Jira Cloud. One account's API token that can see the projects to sync.
    jira_base_url: str = ""  # e.g. https://yourcompany.atlassian.net
    jira_email: str = ""
    jira_api_token: str = ""
    # Which issues to bring in (JQL). Default: open issues, plus anything finished in the last 14 days.
    jira_jql: str = "statusCategory != Done OR resolved >= -14d"
    jira_sync_minutes: int = 15

    @property
    def slack_configured(self) -> bool:
        return self.slack_bot_token.startswith("xoxb-")

    @property
    def slack_socket(self) -> bool:
        return self.slack_configured and self.slack_app_token.startswith("xapp-")

    @property
    def teams_graph_configured(self) -> bool:
        return bool(self.ms_client_id and self.ms_client_secret and self.token_encryption_key)

    @property
    def jira_configured(self) -> bool:
        return bool(self.jira_base_url and self.jira_email and self.jira_api_token)

    # Phase 9: n8n. Events go to this webhook (e.g. http://localhost:5678/webhook/commitmentos),
    # signed with N8N_SECRET. n8n can create tasks by calling /api/integrations/tasks with N8N_INTAKE_KEY.
    n8n_webhook_url: str = ""
    n8n_secret: str = ""
    n8n_intake_key: str = ""
    # Jira issues with no assignee but a label like owner-meera-iyer go to the employee "Meera Iyer".
    jira_owner_label_prefix: str = "owner-"

    # Time zone used to read "tomorrow", "Friday" and so on in emails.
    timezone: str = "Asia/Kolkata"

    @property
    def gmail_configured(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret and self.token_encryption_key)

    # Which AI to use: "gemini" (Google, needs GEMINI_API_KEY) or "ollama" (runs on this computer).
    ai_provider: str = "gemini"
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen3:8b"
    # With AI_PROVIDER=ollama: use Gemini when Ollama isn't running (only if GEMINI_API_KEY is set).
    ai_fallback_to_gemini: bool = True
    # More Gemini models to try when the first one is busy or out of free quota (each has its own allowance).
    gemini_fallback_models: str = "gemini-2.5-flash-lite,gemini-2.0-flash,gemini-2.0-flash-lite"
    # Free backups used when Gemini is busy or over its limit (keys from console.groq.com and openrouter.ai).
    groq_api_key: str = ""
    ai_discover_models: bool = True  # ask each AI service which models it offers now
    groq_models: str = "llama-3.3-70b-versatile,llama-3.1-8b-instant"
    openrouter_api_key: str = ""
    openrouter_models: str = "meta-llama/llama-3.3-70b-instruct:free,google/gemma-3-27b-it:free"

    @property
    def ai_configured(self) -> bool:
        if self.ai_provider.lower() == "ollama":
            return True  # checked when used; the Integrations page shows if Ollama is running
        return bool(self.gemini_api_key or self.groq_api_key or self.openrouter_api_key)


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if len(s.jwt_secret) < 32:
        raise RuntimeError(
            "JWT_SECRET is missing or too short in backend/.env. "
            "Run the setup step in the README, which creates a random one for you."
        )
    return _use_public_url(s)


def _use_public_url(s: Settings) -> Settings:
    """On Render the app's public address is known at run time, so the website address, cookie
    origin and Google redirect follow it unless they were set by hand."""
    base = s.render_external_url.rstrip("/")
    if base:
        if s.app_url == "http://localhost:5173":
            s.app_url = base
        if s.frontend_origin == "http://localhost:5173":
            s.frontend_origin = base
        if s.google_redirect_uri == "http://localhost:5173/api/gmail/callback":
            s.google_redirect_uri = base + "/api/gmail/callback"
        if base.startswith("https://"):
            s.cookie_secure = True
            s.trust_proxy = True
    return s

