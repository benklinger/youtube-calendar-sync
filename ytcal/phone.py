"""Receives watch reports from the phone app (the SmartTubeIOS fork) over HTTP.

The app sends the same small JSON every ~30 s while a video plays:

    {"session": "...", "video_id": "...", "started_at": 1764700000.0,
     "updated_at": 1764700030.0, "watched": 30.0, "duration": 600.0,
     "device": "iPhone"}

`watched` is cumulative for the session, so a lost or repeated report does no
harm. `PhoneSessions` turns the reports into WatchSessions for the Syncer.
"""

from __future__ import annotations

import copy
import hmac
import logging
import re
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from aiohttp import web

from .tracker import WatchSession

log = logging.getLogger(__name__)

PORT = 8787
IDLE = timedelta(minutes=3)  # no report for this long = the video stopped
KEEP = timedelta(days=1)
MAX_BODY = 4096
_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_SESSION = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")


def load_token(data_dir: Path) -> str:
    """The shared secret of the phone app. Made on the first call."""
    f = data_dir / "phone_token"
    if not f.exists():
        f.write_text(secrets.token_urlsafe(32))
        f.chmod(0o600)
    return f.read_text().strip()


def _ts(value) -> datetime:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("time must be a number")
    return datetime.fromtimestamp(value, timezone.utc)


class PhoneSessions:
    """Keeps the open phone sessions and hands finished parts to `on_finish`.

    A session is flushed when it ends: no report for IDLE, or a newer session
    from the same device. Only the part not flushed before is handed over, so
    a video that continues after a pause extends its event.
    """

    def __init__(self, store, on_finish: Callable[[WatchSession], None]):
        self.store = store
        self.on_finish = on_finish
        # Own copy: the Syncer thread also saves the store.
        self.sessions: dict = copy.deepcopy(store.get("phone_sessions", {}))

    def report(self, p: dict, now: datetime) -> None:
        sid, video_id = p.get("session"), p.get("video_id")
        if not isinstance(sid, str) or not _SESSION.match(sid):
            raise ValueError("bad session")
        if not isinstance(video_id, str) or not _VIDEO_ID.match(video_id):
            raise ValueError("bad video_id")
        watched = p.get("watched")
        if isinstance(watched, bool) or not isinstance(watched, (int, float)) or not 0 <= watched <= 86400:
            raise ValueError("bad watched")
        started, updated = _ts(p.get("started_at")), _ts(p.get("updated_at"))
        duration = p.get("duration")
        if isinstance(duration, bool) or not isinstance(duration, (int, float)) or duration <= 0:
            duration = None
        device = p.get("device")
        device = device.strip()[:40] if isinstance(device, str) and device.strip() else "iPhone"

        s = self.sessions.get(sid)
        if s is None:
            s = {"video_id": video_id, "start": started.isoformat(), "watched": 0.0,
                 "flushed": 0.0, "source": device}
            self.sessions[sid] = s
        elif s["video_id"] != video_id:
            raise ValueError("session belongs to another video")
        if duration:
            s["duration"] = duration
            watched = min(watched, duration + 60)  # same cap as the TV tracker
        s["watched"] = max(s["watched"], float(watched))
        if "updated" not in s or updated > datetime.fromisoformat(s["updated"]):
            s["updated"] = updated.isoformat()
        s["seen"] = now.isoformat()

        # A newer video on the same device ends the older ones.
        start = datetime.fromisoformat(s["start"])
        for other_id, other in self.sessions.items():
            if (other_id != sid and other["source"] == device
                    and datetime.fromisoformat(other["start"]) < start):
                self._flush(other)
        self._save()

    def tick(self, now: datetime) -> None:
        changed = False
        for sid, s in list(self.sessions.items()):
            age = now - datetime.fromisoformat(s["seen"])
            if age >= IDLE and s["watched"] > s["flushed"]:
                self._flush(s)
                changed = True
            if age >= KEEP:
                del self.sessions[sid]
                changed = True
        if changed:
            self._save()

    def flush_all(self) -> None:
        for s in self.sessions.values():
            self._flush(s)
        self._save()

    def _flush(self, s: dict) -> None:
        delta = s["watched"] - s["flushed"]
        if delta <= 0:
            return
        end = datetime.fromisoformat(s["updated"])
        # First part: the start the phone measured. Later parts: when this part began.
        start = datetime.fromisoformat(s["start"]) if s["flushed"] == 0 else end - timedelta(seconds=delta)
        s["flushed"] = s["watched"]
        self.on_finish(WatchSession(video_id=s["video_id"], start=start, watched=delta,
                                    duration=s.get("duration"), last_activity=end,
                                    source=s["source"]))

    def _save(self) -> None:
        self.store.set("phone_sessions", copy.deepcopy(self.sessions))


def make_app(sessions: PhoneSessions, token: str) -> web.Application:
    async def report(request: web.Request) -> web.Response:
        given = request.headers.get("Authorization", "")
        if not hmac.compare_digest(given.encode(), f"Bearer {token}".encode()):
            return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
        try:
            payload = await request.json()
            if not isinstance(payload, dict):
                raise ValueError("body must be a JSON object")
            if payload.get("test") is True:  # "Test connection" in the app
                log.info("Phone app test: OK")
                return web.json_response({"ok": True})
            sessions.report(payload, datetime.now(timezone.utc))
        except (ValueError, OverflowError, OSError) as e:
            return web.json_response({"ok": False, "error": str(e)}, status=400)
        log.debug("Phone report: %s %.0fs", payload["video_id"], payload["watched"])
        return web.json_response({"ok": True})

    app = web.Application(client_max_size=MAX_BODY)
    app.router.add_post("/phone", report)
    return app


async def serve(sessions: PhoneSessions, token: str, port: int = PORT) -> web.AppRunner:
    runner = web.AppRunner(make_app(sessions, token), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", port).start()
    log.info("Phone webhook listens on port %d", port)
    return runner
