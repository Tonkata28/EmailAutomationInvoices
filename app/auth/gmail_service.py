import json

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

from app.config import settings

def load_credentials() -> Credentials:
    """
    Loads the Gmail OAuth credentials from the GOOGLE_TOKEN_JSON env var (preferred on Render)
    or from token.json. The token must contain a refresh_token, client_id and client_secret,
    so the access token is refreshed automatically on the first API call.
    """
    if settings.google_token_json:
        creds = Credentials.from_authorized_user_info(json.loads(settings.google_token_json))
    else:
        creds = Credentials.from_authorized_user_file(settings.google_token_file)

    return creds


creds = load_credentials()
# Intiialize gmail connection (google-auth refreshes the access token on its own when it expires)
gmail_service = build('gmail', 'v1', credentials=creds, cache_discovery=False)
