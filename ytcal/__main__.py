"""CLI: python -m ytcal [pair CODE | google-auth | phone-token | run]"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import signal
from datetime import datetime, timezone
from pathlib import Path

from . import gcal, phone, tv, video_info
from .store import Store
from .sync import Syncer
from .tracker import Tracker, WatchSession

log = logging.getLogger("ytcal")


async def run(data_dir: Path) -> None:
    store = Store(data_dir / "state.json")
    syncer = Syncer(store, gcal.Calendar(data_dir, store), video_info.fetch)
    queue: asyncio.Queue[WatchSession] = asyncio.Queue()
    tvs = tv.load_tvs(data_dir)
    if not tvs:
        raise SystemExit("No TV paired. Run: python -m ytcal pair <TV code>")
    trackers = [Tracker(on_finish=queue.put_nowait, source=t["name"]) for t in tvs]
    phones = phone.PhoneSessions(store, queue.put_nowait)

    async def worker():
        while True:
            s = await queue.get()
            log.info("Session done on %s: %s, %.0fs", s.source, s.video_id, s.watched)
            for attempt in range(5):
                try:
                    await asyncio.to_thread(syncer.process, s)
                    break
                except Exception:
                    log.exception("Calendar write failed (try %d)", attempt + 1)
                    await asyncio.sleep(30 * (attempt + 1))
            queue.task_done()

    async def ticker():
        while True:
            await asyncio.sleep(10)
            for tracker in trackers:
                tracker.tick(datetime.now(timezone.utc))
            phones.tick(datetime.now(timezone.utc))

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)

    coros = [worker(), ticker()] + [tv.listen(data_dir, t, tr) for t, tr in zip(tvs, trackers)]
    tasks = [asyncio.create_task(c) for c in coros]
    webhook = await phone.serve(phones, phone.load_token(data_dir))
    log.info("Running for %s. Data folder: %s", ", ".join(t["name"] for t in tvs), data_dir)
    await stop.wait()

    log.info("Stopping, saving open sessions")
    await webhook.cleanup()
    for tracker in trackers:
        tracker.stopped(datetime.now(timezone.utc))
    phones.flush_all()
    try:
        await asyncio.wait_for(queue.join(), timeout=20)
    except asyncio.TimeoutError:
        log.warning("Could not save the last session in time")
    for t in tasks:
        t.cancel()


def main() -> None:
    p = argparse.ArgumentParser(prog="ytcal")
    p.add_argument("--data", default=os.environ.get("YTCAL_DATA", "data"))
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("pair", help="Pair with the TV using its 'Link with TV code'")
    sp.add_argument("code")
    sp.add_argument("--name", help="Name to show in event notes, e.g. 'Living room'")
    sub.add_parser("tvs", help="List paired TVs")
    sub.add_parser("google-auth", help="Sign in to Google with OAuth (opens a browser)")
    sc = sub.add_parser("set-calendar", help="Save the calendar ID (service account mode) and test access")
    sc.add_argument("calendar_id")
    sub.add_parser("phone-token", help="Print the token for the phone app")
    sub.add_parser("run", help="Listen to the TVs and the phone app and sync to Calendar")
    a = p.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if a.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("googleapiclient").setLevel(logging.WARNING)
    data_dir = Path(a.data)
    data_dir.mkdir(parents=True, exist_ok=True)

    if a.cmd == "pair":
        asyncio.run(tv.pair(data_dir, a.code, a.name))
    elif a.cmd == "tvs":
        for t in tv.load_tvs(data_dir) or []:
            print(f"- {t['name']}  (screen {t['auth']['screenId'][:12]}…)")
    elif a.cmd == "google-auth":
        gcal.authorize(data_dir)
    elif a.cmd == "set-calendar":
        store = Store(data_dir / "state.json")
        store.set("calendar_id", a.calendar_id.strip())
        try:
            name = gcal.Calendar(data_dir, store).check()
        except Exception as e:
            email = gcal.service_account_email(data_dir)
            raise SystemExit(
                f"Saved, but the calendar is not reachable: {e}\n"
                f"Share the calendar with {email} and pick 'Make changes to events'."
            )
        print(f"OK: can write to calendar {name!r}")
    elif a.cmd == "phone-token":
        print(phone.load_token(data_dir))
    else:
        asyncio.run(run(data_dir))


if __name__ == "__main__":
    main()
