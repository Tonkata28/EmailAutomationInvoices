"""
Generates token.json for the Gmail API (run locally, it opens a browser for Google sign-in).

1. Google Cloud Console -> APIs & Services -> Credentials -> your OAuth client ID
   (type "Desktop app") -> Download JSON. Save it in the repo root as gcp-credentials.json
   (it is gitignored).
2. pip install google-auth-oauthlib
3. python tools/generate_token.py
4. Copy the printed JSON into Render as the GOOGLE_TOKEN_JSON environment variable.

Run it again after moving the OAuth app from "Testing" to "In production",
because refresh tokens issued in Testing mode expire after 7 days.
"""
import sys
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",  # read invoices + users.watch / history.list
    "https://www.googleapis.com/auth/gmail.compose",   # create drafts (and send, once SEND_EMAILS=true)
]

ROOT = Path(__file__).resolve().parent.parent
client_file = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "gcp-credentials.json"

flow = InstalledAppFlow.from_client_secrets_file(str(client_file), SCOPES)
# access_type=offline + prompt=consent make Google always return a refresh_token
creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")

token_json = creds.to_json()
(ROOT / "token.json").write_text(token_json)

print(f"Saved {ROOT / 'token.json'}")
print("Paste this into Render as GOOGLE_TOKEN_JSON:\n")
print(token_json)
