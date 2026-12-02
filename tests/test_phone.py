import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from aiohttp.test_utils import TestClient, TestServer

from ytcal import phone
from ytcal.sync import Syncer
from ytcal.video_info import VideoInfo

T0 = datetime(2026, 12, 2, 20, 0, tzinfo=timezone.utc)
VID = "dQw4w9WgXcQ"
VID2 = "aaaaaaaaaaa"


def at(minutes, seconds=0):
    return T0 + timedelta(minutes=minutes, seconds=seconds)


class FakeStore(dict):
    def get(self, k, d=None):
        return super().get(k, d)

    def set(self, k, v):
        self[k] = v


class FakeCal:
    def __init__(self):
        self.events = {}

    def create(self, title, desc, start, end):
        eid = f"e{len(self.events)}"
        self.events[eid] = (title, desc, start, end)
        return eid

    def update(self, eid, title, desc, start, end):
        self.events[eid] = (title, desc, start, end)


def report(session="s1", video_id=VID, started=at(0), updated=at(0), watched=0.0, **extra):
    return {"session": session, "video_id": video_id, "started_at": started.timestamp(),
            "updated_at": updated.timestamp(), "watched": watched, "duration": 600.0,
            "device": "iPhone", **extra}


def make():
    done = []
    return phone.PhoneSessions(FakeStore(), done.append), done


def test_session_is_flushed_once_after_idle():
    sessions, done = make()
    sessions.report(report(updated=at(0, 30), watched=30), at(0, 30))
    sessions.report(report(updated=at(5), watched=290), at(5))
    sessions.tick(at(6))
    assert done == []  # still inside the idle time
    sessions.tick(at(8))
    sessions.tick(at(9))
    assert len(done) == 1
    s = done[0]
    assert (s.video_id, s.start, s.watched, s.source) == (VID, at(0), 290, "iPhone")
    assert s.end_wallclock() == at(5)


def test_repeated_and_late_reports_do_not_count_twice():
    sessions, done = make()
    sessions.report(report(updated=at(2), watched=120), at(2))
    sessions.report(report(updated=at(2), watched=120), at(2, 5))  # retry of the same report
    sessions.report(report(updated=at(1), watched=60), at(2, 6))  # old report arrives late
    sessions.tick(at(6))
    assert [s.watched for s in done] == [120]
    assert done[0].end_wallclock() == at(2)


def test_resume_after_pause_hands_over_only_the_new_part():
    sessions, done = make()
    sessions.report(report(updated=at(2), watched=120), at(2))
    sessions.tick(at(6))
    sessions.report(report(updated=at(12), watched=300), at(12))
    sessions.tick(at(16))
    assert [s.watched for s in done] == [120, 180]
    assert done[1].start == at(9)  # 180 s before the last report


def test_next_video_on_same_device_ends_the_older_one():
    sessions, done = make()
    sessions.report(report(updated=at(2), watched=120), at(2))
    sessions.report(report("s2", VID2, started=at(2, 10), updated=at(2, 40), watched=30), at(2, 40))
    assert [(s.video_id, s.watched) for s in done] == [(VID, 120)]


def test_open_sessions_survive_a_restart():
    sessions, done = make()
    sessions.report(report(updated=at(2), watched=120), at(2))
    sessions.tick(at(6))
    again = phone.PhoneSessions(sessions.store, done.append)
    again.report(report(updated=at(8), watched=200), at(8))
    again.flush_all()
    assert [s.watched for s in done] == [120, 80]


def test_watched_is_capped_by_the_video_length():
    sessions, done = make()
    sessions.report(report(updated=at(30), watched=5000), at(30))
    sessions.flush_all()
    assert done[0].watched == 660


@pytest.mark.parametrize("bad", [
    {"video_id": "../../etc"},
    {"video_id": None},
    {"session": "x" * 65},
    {"session": 5},
    {"watched": -1},
    {"watched": "12"},
    {"watched": True},
    {"started_at": "now"},
    {"updated_at": None},
])
def test_bad_reports_are_refused(bad):
    sessions, done = make()
    with pytest.raises(ValueError):
        sessions.report(report(**bad), at(1))
    assert sessions.sessions == {}


def test_session_cannot_change_its_video():
    sessions, _ = make()
    sessions.report(report(watched=10), at(0))
    with pytest.raises(ValueError):
        sessions.report(report(video_id=VID2, watched=20), at(1))


def test_phone_and_calendar_end_to_end():
    store, cal = FakeStore(), FakeCal()
    syncer = Syncer(store, cal, lambda vid: VideoInfo("Some title", "Some channel", "Education"))
    sessions = phone.PhoneSessions(store, syncer.process)
    sessions.report(report(updated=at(4), watched=240), at(4))
    sessions.tick(at(8))
    sessions.report(report(updated=at(14), watched=540), at(14))  # continued after a pause
    sessions.tick(at(18))
    assert len(cal.events) == 1
    title, desc, start, end = cal.events["e0"]
    assert (title, start, end) == ("Some title", at(0), at(9))
    assert "Watched 9 min on iPhone" in desc


def test_http_needs_the_token(tmp_path):
    async def run():
        sessions, done = make()
        token = phone.load_token(tmp_path)
        assert phone.load_token(tmp_path) == token  # stable after the first call
        async with TestClient(TestServer(phone.make_app(sessions, token))) as client:
            body = report(updated=at(1), watched=60)
            assert (await client.post("/phone", json=body)).status == 401
            wrong = {"Authorization": "Bearer wrong"}
            assert (await client.post("/phone", json=body, headers=wrong)).status == 401
            assert sessions.sessions == {}
            ok = {"Authorization": f"Bearer {token}"}
            assert (await client.post("/phone", json=body, headers=ok)).status == 200
            assert (await client.post("/phone", json={"test": True}, headers=ok)).status == 200
            assert (await client.post("/phone", json={"test": True}, headers=wrong)).status == 401
            assert (await client.post("/phone", data=b"not json", headers=ok)).status == 400
            assert (await client.post("/phone", json=[1], headers=ok)).status == 400
            assert (await client.post("/phone", json={**body, "video_id": "x"}, headers=ok)).status == 400
            assert (await client.post("/phone", data=b"x" * 10000, headers=ok)).status == 413
            assert (await client.get("/phone")).status == 405
            assert list(sessions.sessions) == ["s1"]

    asyncio.run(run())
