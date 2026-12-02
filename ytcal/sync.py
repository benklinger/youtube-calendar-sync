"""Applies the rules (min 1 minute, merge rewatches, skip music) and writes events."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Callable

from .tracker import WatchSession
from .video_info import VideoInfo

log = logging.getLogger(__name__)

MIN_WATCH = 60  # seconds
MERGE_GAP = timedelta(minutes=30)
KEEP_RECENT = timedelta(days=1)


def _fmt(seconds: float) -> str:
    m = round(seconds / 60)
    return f"{m // 60} h {m % 60} min" if m >= 60 else f"{m} min"


class Syncer:
    def __init__(self, store, calendar, fetch_info: Callable[[str], VideoInfo]):
        self.store = store
        self.calendar = calendar
        self.fetch_info = fetch_info

    def process(self, s: WatchSession) -> None:
        recent: dict = self.store.get("recent", {})
        now = s.end_wallclock()
        # Drop old entries.
        recent = {k: v for k, v in recent.items()
                  if now - datetime.fromisoformat(v["last_seen"]) < KEEP_RECENT}

        prev = recent.get(s.video_id)
        if prev and s.start - datetime.fromisoformat(prev["last_seen"]) <= MERGE_GAP:
            entry = prev
            entry["watched"] += s.watched
            log.info("Merging into earlier session of %s", s.video_id)
        else:
            entry = {"start": s.start.isoformat(), "watched": s.watched, "event_id": None}
        entry["last_seen"] = now.isoformat()
        sources = entry.setdefault("sources", [])
        if s.source not in sources:
            sources.append(s.source)

        if "title" not in entry:
            info = self.fetch_info(s.video_id)
            entry.update(title=info.title, channel=info.channel, category=info.category)

        recent[s.video_id] = entry

        try:
            self._write_event(s.video_id, entry)
        finally:
            self.store.set("recent", recent)

    def _write_event(self, video_id: str, e: dict) -> None:
        if e.get("category") == "Music":
            log.info("Skip music: %s", e["title"])
            return
        if e["watched"] < MIN_WATCH:
            log.info("Skip, only %.0fs: %s", e["watched"], e["title"])
            return

        start = datetime.fromisoformat(e["start"])
        end = start + timedelta(seconds=e["watched"])
        url = f"https://www.youtube.com/watch?v={video_id}"
        lines = [url, ""]
        if e.get("channel"):
            lines.append(f"Channel: {e['channel']}")
        lines.append(f"Watched {_fmt(e['watched'])} on {' + '.join(e.get('sources') or ['TV'])}")
        desc = "\n".join(lines)

        if e.get("event_id"):
            self.calendar.update(e["event_id"], e["title"], desc, start, end)
            log.info("Updated event: %s (%s)", e["title"], _fmt(e["watched"]))
        else:
            e["event_id"] = self.calendar.create(e["title"], desc, start, end)
            log.info("Created event: %s (%s)", e["title"], _fmt(e["watched"]))
