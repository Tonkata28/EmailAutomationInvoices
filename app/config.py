from datetime import date
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import AliasChoices, EmailStr, Field, ValidationError


ENV_PATH = Path(__file__).resolve().parent / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_PATH,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    debug: bool = False
    # your own Gmail address (the inbox the invoices arrive in); used as "From" and as the efaktura.bg login
    gmail: EmailStr
    # efaktura.bg password for the EVN invoices (without it /api/v1/evn/scrape returns an error, the rest works)
    pass_evn: str | None = None
    # efaktura.bg username, if it is not the same as GMAIL
    evn_username: str | None = None
    # gemini-2.5-flash was retired for new users in Dec 2026
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_api_key: str
    port: int = 80
    ngrok_authtoken: str | None = None
    firm_name: str
    accountant_email: EmailStr

    # First day the app handles invoices for. Invoice emails received and EVN invoices delivered
    # before this date are ignored (they were sent to the accountant by hand).
    # December 2026 was sent by hand, so the app starts with January 2027.
    start_date: date = Field(default=date(2027, 1, 1), validation_alias=AliasChoices("START_DATE", "EVN_START_DATE"))

    # How many invoices each provider sends per month; the monthly draft waits until all are in.
    # ВиК sends 8 a month, ЕВН 2 (one per electricity meter). Env example: EXPECTED_INVOICES={"vivacom": 1, "vik": 8, "evn": 2}
    expected_invoices: dict[str, int] = {"vivacom": 1, "vik": 8, "evn": 2}

    # Safety switch: while false, invoice emails to the accountant are only saved as Gmail DRAFTS.
    send_emails: bool = False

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


def load_settings() -> Settings:
    """
    Loads the settings from environment variables (or app/.env).
    On error prints only which variables are missing/invalid, never their values
    (pydantic's default message would print all values, including secrets, into the logs).
    """
    try:
        return Settings() # pyright: ignore[reportCallIssue] -> since it warns about a wrong thing here
    except ValidationError as e:
        problems = []
        for err in e.errors():
            name = "_".join(str(part) for part in err["loc"]).upper()
            reason = "missing" if err["type"] == "missing" else f"invalid ({err['msg']})"
            problems.append(f"  - {name}: {reason}")

        raise SystemExit("Invalid environment variables:\n" + "\n".join(problems)) from None


settings = load_settings()
