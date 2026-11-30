from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import EmailStr


ENV_PATH = Path(__file__).resolve().parent / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_PATH,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    debug: bool = False
    gmail: EmailStr
    pass_evn: str
    gemini_api_key: str
    port: int = 80
    ngrok_authtoken: str | None = None
    firm_name: str
    accountant_email: EmailStr

    # Postgres connection string, e.g. the one Neon gives you:
    # postgresql://user:password@host/dbname?sslmode=require
    database_url: str

    # Gmail push notifications (users.watch)
    # Full Pub/Sub topic name: projects/<gcp-project-id>/topics/<topic-name>
    pubsub_topic: str
    # Gmail label the filter puts invoices into; only this label is watched/processed
    gmail_label_id: str = "Label_2314963774244779182"

    # Shared secret for scheduled calls (e.g. daily watch renewal). Sent as the X-Cron-Secret header.
    cron_secret: str

    # OAuth token for Gmail. Either the JSON content itself (handy on Render, where the
    # filesystem is wiped on every deploy) or a path to token.json.
    google_token_json: str | None = None
    google_token_file: str = "token.json"


settings = Settings() # pyright: ignore[reportCallIssue] -> since it warns about a wrong thing here
