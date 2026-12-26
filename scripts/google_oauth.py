"""Run interactively on the host; never embed OAuth browser consent in the service."""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from google_auth_oauthlib.flow import InstalledAppFlow

from app.config import Settings
from app.integrations.google import save_token, token_path

SCOPES = {
    "gmail-read": "https://www.googleapis.com/auth/gmail.readonly",
    "gmail-draft": "https://www.googleapis.com/auth/gmail.compose",
    "gmail-send": "https://www.googleapis.com/auth/gmail.send",
    "drive": "https://www.googleapis.com/auth/drive.file",
    "drive-read-all": "https://www.googleapis.com/auth/drive.readonly",
    "sheets": "https://www.googleapis.com/auth/spreadsheets",
    "calendar-read": "https://www.googleapis.com/auth/calendar.events.readonly",
    "calendar-write": "https://www.googleapis.com/auth/calendar.events",
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--client-secret", required=True)
    parser.add_argument("--owner", default="admin", help="admin or tg:YOUR_NUMERIC_TELEGRAM_ID")
    parser.add_argument("--scopes", nargs="+", choices=SCOPES, required=True)
    args = parser.parse_args()
    settings = Settings()
    if not settings.google_token_key.get_secret_value():
        raise SystemExit("Set GOOGLE_TOKEN_KEY first")
    flow = InstalledAppFlow.from_client_secrets_file(args.client_secret, [SCOPES[s] for s in args.scopes],
                                                    autogenerate_code_verifier=True)
    credentials = flow.run_local_server(host="localhost", port=0, open_browser=True,
                                        access_type="offline", prompt="consent")
    data = json.loads(credentials.to_json())
    data["access_token"] = credentials.token
    data["expires_at"] = time.time() + 3000
    save_token(token_path(settings.data_dir, args.owner), settings.google_token_key.get_secret_value(), data)
    print("Encrypted OAuth credentials saved for " + args.owner)


if __name__ == "__main__":
    main()
