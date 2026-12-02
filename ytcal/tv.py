"""Connects to the TVs' YouTube apps over the Lounge API (like a phone remote).

Paired TVs are kept in data/tvs.json. Each TV gets its own connection and Tracker.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path

from pyytlounge import (
    DisconnectedEvent,
    EventListener,
    NowPlayingEvent,
    PlaybackStateEvent,
    State,
    YtLoungeApi,
)

from pyytlounge.api import api_base
from pyytlounge.util import as_aiter

from .tracker import Tracker

log = logging.getLogger(__name__)

DEVICE_NAME = "Calendar Sync"
IOS_APP = "ytios-phone-20.15.1"


class LoungeApi(YtLoungeApi):
    """Connects like the iPhone YouTube app.

    Newer Apple TV YouTube apps answer the default connect with 401
    "Connection denied. User must be logged in to cast to this device".
    Connecting with iOS app parameters (iSponsorBlockTV issue #301) avoids that.

    We never connect as a LOUNGE_SCREEN: a stand-in screen takes over the TV's
    lounge, and then no remote (this app, iSponsorBlockTV) gets events until
    YouTube is force-closed on the TV. We only detect that state and warn.
    """

    needs_force_close = False
    stand_in_screen: str | None = None  # name of a screen without device info
    last_event = 0.0  # time.monotonic() of the last event from the TV

    async def _process_event(self, event_type, args):
        if event_type == "loungeStatus":
            screens = [d for d in json.loads(args[0]["devices"]) if d.get("type") == "LOUNGE_SCREEN"]
            fake = [d for d in screens if not json.loads(d.get("deviceInfo") or "null")]
            self.stand_in_screen = fake[0].get("name", "?") if fake else None
        await super()._process_event(event_type, args)

    async def _process_events(self, events):
        self.last_event = time.monotonic()
        await super()._process_events(events)

    def _common_connection_parameters(self):
        return {**super()._common_connection_parameters(), "app": IOS_APP}

    def _connect_body(self, device: str, device_id: str) -> dict:
        body = {
            "id": device_id,
            "mdx-version": "3",
            "TYPE": "xmlhttp",
            "theme": "cl",
            "sessionSource": "MDX_SESSION_SOURCE_UNKNOWN",
            "connectParams": '{"setStatesParams": "{"playbackSpeed":0}"}',
            "RID": "1",
            "CVER": "1",
            "capabilities": "que,dsdtr,atp,vsp",
            "ui": "false",
            "app": IOS_APP,
            "pairing_type": "manual",
            "VER": "8",
            "loungeIdToken": self.auth.lounge_id_token,
            "device": device,
            "name": self.device_name,
        }
        return body

    async def connect(self) -> bool:
        body = self._connect_body("REMOTE_CONTROL", self.auth.device_id)
        async with self._required_session.post(url=f"{api_base}/bc/bind", data=body) as resp:
            text = await resp.text()
            if resp.status == 401 and "Connection denied" in text:
                self.needs_force_close = True
                return False
            if resp.status == 401:
                self._lounge_token_expired()
                return False
            if resp.status != 200:
                self._logger.warning("Unknown reply to connect %i %s", resp.status, resp.reason)
                return False
            async for events in self._parse_event_chunks(as_aiter(text.splitlines())):
                await self._process_events(events)
            self._command_offset = 1
            self.needs_force_close = False
            return self.connected()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _tvs_file(data_dir: Path) -> Path:
    return data_dir / "tvs.json"


def load_tvs(data_dir: Path) -> list[dict]:
    f = _tvs_file(data_dir)
    return json.loads(f.read_text()) if f.exists() else []


def _save_tvs(data_dir: Path, tvs: list[dict]) -> None:
    _tvs_file(data_dir).write_text(json.dumps(tvs, indent=2))


class _Listener(EventListener):
    def __init__(self, tracker: Tracker, name: str):
        super().__init__()
        self.tracker = tracker
        self.log = logging.getLogger(f"{__name__}[{name}]")
        self.last_video = None

    async def now_playing_changed(self, e: NowPlayingEvent) -> None:
        self.log.debug("nowPlaying %s %s %s", e.video_id, e.state, e.current_time)
        if e.video_id != self.last_video:
            self.log.info("Now playing: %s", e.video_id or "nothing")
            self.last_video = e.video_id
        self.tracker.now_playing(e.video_id, e.state == State.Playing, _now(), e.duration)

    async def playback_state_changed(self, e: PlaybackStateEvent) -> None:
        self.log.debug("state %s %s/%s", e.state, e.current_time, e.duration)
        self.tracker.state(e.state == State.Playing, _now())

    async def disconnected(self, e: DisconnectedEvent) -> None:
        self.log.info("TV disconnected")
        self.tracker.connection_lost(_now())


async def pair(data_dir: Path, code: str, name: str | None = None) -> None:
    quiet = logging.getLogger(f"{__name__}.pair")
    quiet.setLevel(logging.CRITICAL)
    async with YtLoungeApi(DEVICE_NAME, logger=quiet) as api:
        try:
            ok = await api.pair(code.replace(" ", "").replace("-", ""))
        except Exception:
            ok = False
        if not ok:
            raise SystemExit(
                "Pairing failed: YouTube does not know this code.\n"
                "Keep the 'Link with TV code' screen open on the TV and use the code it shows now."
            )
        auth = api.store_auth_state()
        tv_name = name or api.screen_name or "TV"

    tvs = [t for t in load_tvs(data_dir) if t["auth"]["screenId"] != auth["screenId"]]
    tvs.append({"name": tv_name, "auth": auth})
    _save_tvs(data_dir, tvs)
    print(f"Paired with {tv_name!r}. {len(tvs)} TV(s) in {_tvs_file(data_dir)}")


def _update_auth(data_dir: Path, screen_id: str, auth: dict) -> None:
    tvs = load_tvs(data_dir)
    for t in tvs:
        if t["auth"]["screenId"] == screen_id:
            t["auth"] = auth
    _save_tvs(data_dir, tvs)


SILENCE_LIMIT = 90  # seconds; the TV sends a noop about every 27 s


async def _subscribe(api: LoungeApi, tlog: logging.Logger) -> None:
    """Long-poll for events. Restart it when the TV is silent for too long.

    A dead connection can hang without an error. The noop events tell us it is alive.
    """
    api.last_event = time.monotonic()
    task = asyncio.create_task(api.subscribe())
    try:
        while not task.done():
            await asyncio.wait({task}, timeout=15)
            if not task.done() and time.monotonic() - api.last_event > SILENCE_LIMIT:
                tlog.warning("No events for %d s, reconnecting", SILENCE_LIMIT)
                task.cancel()
                api._connection_lost()  # forces a fresh connect
                break
    finally:
        if not task.done():
            task.cancel()
    if task.done() and not task.cancelled() and task.exception():
        raise task.exception()


async def listen(data_dir: Path, tv: dict, tracker: Tracker) -> None:
    name = tv["name"]
    tlog = logging.getLogger(f"{__name__}[{name}]")
    lib_log = logging.getLogger(f"{__name__}[{name}].lounge")
    lib_log.setLevel(logging.WARNING)  # the library logs tokens at INFO
    async with LoungeApi(DEVICE_NAME, _Listener(tracker, name), logger=lib_log) as api:
        api.load_auth_state(tv["auth"])
        screen_id = tv["auth"]["screenId"]
        was_online = None
        failed_connects = 0
        warned_stand_in = None
        while True:
            try:
                if not api.linked():
                    await api.refresh_auth()
                    _update_auth(data_dir, screen_id, api.store_auth_state())
                online = await api.is_available()
                if online != was_online:
                    tlog.info("TV is %s", "online" if online else "offline")
                    was_online = online
                if not online:
                    tracker.connection_lost(_now())
                    await asyncio.sleep(20)
                    continue
                if not api.connected():
                    if not await api.connect():
                        failed_connects += 1
                        if api.needs_force_close and failed_connects == 1:
                            tlog.warning(
                                "ACTION NEEDED: force close the YouTube app on this TV "
                                "(double-press the TV button, swipe YouTube up), then open it again."
                            )
                        elif failed_connects == 3:
                            tlog.warning(
                                "TV refuses the connection. Make sure the YouTube app on this TV "
                                "is signed in to your account. Will keep trying every 2 min."
                            )
                        await asyncio.sleep(10 if failed_connects < 3 or api.needs_force_close else 120)
                        continue
                    failed_connects = 0
                    tlog.info("Connected")
                    warned_stand_in = None
                    await api.get_now_playing()
                if api.stand_in_screen != warned_stand_in:
                    warned_stand_in = api.stand_in_screen
                    if warned_stand_in:
                        tlog.warning(
                            "ACTION NEEDED: the TV link has a stand-in screen %r, so no videos "
                            "arrive. Force close the YouTube app on this TV, then open it again.",
                            warned_stand_in,
                        )
                await _subscribe(api, tlog)
            except asyncio.CancelledError:
                raise
            except Exception:
                tlog.exception("Lounge error, retry in 15 s")
                tracker.connection_lost(_now())
                await asyncio.sleep(15)
