"""Turns a stream of TV playback events into finished watch sessions.

Pure logic: no network, the current time is passed in. Easy to test.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable, Optional


@dataclass
class WatchSession:
    video_id: str
    start: datetime  # wall-clock time playback first started
    watched: float = 0.0  # seconds actually spent in the Playing state
    duration: Optional[float] = None  # video length in seconds, if known
    last_activity: datetime = field(default=None)  # type: ignore[assignment]
    playing_since: Optional[datetime] = None
    source: str = "TV"  # which screen played it

    def end_wallclock(self) -> datetime:
        return self.last_activity or self.start


class Tracker:
    """Tracks one screen.

    Call `now_playing` / `state` for every event, `connection_lost` when the
    link to the TV drops, and `tick` every few seconds. Finished sessions are
    handed to `on_finish`.
    """

    def __init__(
        self,
        on_finish: Callable[[WatchSession], None],
        idle_timeout: timedelta = timedelta(minutes=30),
        source: str = "TV",
    ):
        self.on_finish = on_finish
        self.source = source
        self.idle_timeout = idle_timeout
        self.current: Optional[WatchSession] = None

    # --- events -----------------------------------------------------------

    def now_playing(self, video_id: Optional[str], playing: bool, now: datetime,
                    duration: Optional[float] = None) -> None:
        if not video_id:
            self.stopped(now)
            return
        if self.current and self.current.video_id != video_id:
            self._finish(now)
        if not self.current:
            self.current = WatchSession(video_id=video_id, start=now, last_activity=now,
                                        source=self.source)
        if duration:
            self.current.duration = duration
        self.state(playing, now)

    def state(self, playing: bool, now: datetime) -> None:
        s = self.current
        if not s:
            return
        if playing and s.playing_since is None:
            s.playing_since = now
        elif not playing and s.playing_since is not None:
            s.watched += (now - s.playing_since).total_seconds()
            s.playing_since = None
        s.last_activity = now

    def stopped(self, now: datetime) -> None:
        self._finish(now)

    def connection_lost(self, now: datetime) -> None:
        # Stop the clock; the session stays open so a quick reconnect continues it.
        self.state(False, now)

    def tick(self, now: datetime) -> None:
        s = self.current
        if s and s.playing_since is None and now - s.last_activity >= self.idle_timeout:
            self._finish(now)

    # --- internals --------------------------------------------------------

    def _finish(self, now: datetime) -> None:
        s = self.current
        if not s:
            return
        self.state(False, now)
        self.current = None
        if s.duration:
            # Never more than the video length (+1 min slack for seeking back a bit).
            s.watched = min(s.watched, s.duration + 60)
        if s.watched > 0:
            self.on_finish(s)
