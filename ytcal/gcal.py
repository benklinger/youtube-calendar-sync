"""Google Calendar access.

Two ways to sign in (the first one found wins):

1. Service account (recommended): data/google_service_account.json.
   You share your "YouTube" calendar with the service account's email and
   save the calendar ID with `python -m ytcal set-calendar <id>`.
   No consent screen, nothing expires.
2. OAuth user token: data/google_token.json from `python -m ytcal google-auth`.
   The app creates the "YouTube" calendar itself. Note: if the OAuth app is in
   "Testing" mode, Google expires the token after 7 days.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Optional

from google.auth.transport.requests import Request
from google.oauth2 import service_account
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

log = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/calendar"]
CALENDAR_NAME = "YouTube"


def authorize(data_dir: Path) -> None:
    """Interactive one-time OAuth login. Opens a browser. Run on the Mac, not in Docker."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    secrets = data_dir / "google_client_secret.json"
    if not secrets.exists():
        raise SystemExit(f"Missing {secrets}. See README.")
    flow = InstalledAppFlow.from_client_secrets_file(str(secrets), SCOPES)
    creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
    (data_dir / "google_token.json").write_text(creds.to_json())
    print(f"Saved {data_dir / 'google_token.json'}")


def service_account_email(data_dir: Path) -> Optional[str]:
    f = data_dir / "google_service_account.json"
    return json.loads(f.read_text()).get("client_email") if f.exists() else None


class Calendar:
    def __init__(self, data_dir: Path, store):
        self.data_dir = data_dir
        self.store = store
        self.service = None
        self.calendar_id: Optional[str] = None

        sa_file = data_dir / "google_service_account.json"
        token = data_dir / "google_token.json"
        if sa_file.exists():
            self.mode = "service_account"
            self.creds = service_account.Credentials.from_service_account_file(str(sa_file), scopes=SCOPES)
            if not store.get("calendar_id"):
                raise SystemExit("No calendar ID saved. Run: python -m ytcal set-calendar <calendar id>")
        elif token.exists():
            self.mode = "oauth"
            self.creds = Credentials.from_authorized_user_file(str(token), SCOPES)
        else:
            raise SystemExit(f"No Google credentials in {data_dir}. See README.")
        log.info("Google Calendar sign-in: %s", self.mode)

    def _svc(self):
        if not self.creds.valid:
            self.creds.refresh(Request())
            if self.mode == "oauth":
                (self.data_dir / "google_token.json").write_text(self.creds.to_json())
            self.service = None
        if self.service is None:
            self.service = build("calendar", "v3", credentials=self.creds, cache_discovery=False)
        return self.service

    def check(self) -> str:
        """Return the calendar name. Raises if the calendar is not reachable."""
        cal = self._svc().calendars().get(calendarId=self._calendar()).execute()
        return cal["summary"]

    def _calendar(self) -> str:
        if self.calendar_id:
            return self.calendar_id
        cid = self.store.get("calendar_id")
        if self.mode == "service_account":
            self.calendar_id = cid
            return cid
        svc = self._svc()
        if cid:
            try:
                svc.calendars().get(calendarId=cid).execute()
                self.calendar_id = cid
                return cid
            except Exception:
                log.warning("Saved calendar %s is gone, creating a new one", cid)
        cal = svc.calendars().insert(body={"summary": CALENDAR_NAME}).execute()
        self.calendar_id = cal["id"]
        self.store.set("calendar_id", cal["id"])
        log.info("Created calendar %r", CALENDAR_NAME)
        return cal["id"]

    @staticmethod
    def _body(title: str, description: str, start: datetime, end: datetime) -> dict:
        return {
            "summary": title,
            "description": description,
            "start": {"dateTime": start.isoformat()},
            "end": {"dateTime": end.isoformat()},
            "transparency": "transparent",  # don't show as busy
        }

    def create(self, title: str, description: str, start: datetime, end: datetime) -> str:
        ev = self._svc().events().insert(
            calendarId=self._calendar(), body=self._body(title, description, start, end)
        ).execute()
        return ev["id"]

    def update(self, event_id: str, title: str, description: str, start: datetime, end: datetime) -> None:
        self._svc().events().patch(
            calendarId=self._calendar(), eventId=event_id,
            body=self._body(title, description, start, end),
        ).execute()
