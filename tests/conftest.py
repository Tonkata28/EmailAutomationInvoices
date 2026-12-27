"""Test settings: fake values for the required environment variables, and a throwaway SQLite database."""
import os
import tempfile

_db = os.path.join(tempfile.mkdtemp(), "test.db")

for key, value in {
    "GMAIL": "inbox@example.com", "ACCOUNTANT_EMAIL": "acc@example.com", "GEMINI_API_KEY": "x",
    "FIRM_NAME": "Фирма", "DATABASE_URL": f"sqlite:///{_db}", "PUBSUB_TOPIC": "x",
    "CRON_SECRET": "secret", "START_DATE": "2027-01-01", "PASS_EVN": "x",
    "EXPECTED_INVOICES": '{"vivacom": 1, "vik": 2, "evn": 1}',
}.items():
    os.environ[key] = value
