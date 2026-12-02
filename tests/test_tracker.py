from datetime import datetime, timedelta, timezone

from ytcal.sync import Syncer
from ytcal.tracker import Tracker
from ytcal.video_info import VideoInfo

T0 = datetime(2026, 11, 21, 20, 0, tzinfo=timezone.utc)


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


def make(category=None):
    done, cal = [], FakeCal()
    syncer = Syncer(FakeStore(), cal, lambda v: VideoInfo(f"Title {v}", "Chan", category))
    tr = Tracker(on_finish=lambda s: (done.append(s), syncer.process(s)))
    return tr, done, cal


def test_pause_time_not_counted():
    tr, done, cal = make()
    tr.now_playing("A", True, at(0))
    tr.state(False, at(5))   # pause
    tr.state(True, at(15))   # resume after 10 min
    tr.now_playing("B", True, at(20))  # switch video
    assert done[0].video_id == "A" and done[0].watched == 10 * 60
    title, desc, start, end = cal.events["e0"]
    assert start == at(0) and end == at(10)
    assert "https://www.youtube.com/watch?v=A" in desc


def test_under_one_minute_skipped():
    tr, done, cal = make()
    tr.now_playing("A", True, at(0))
    tr.now_playing("B", True, at(0, 40))
    assert done[0].watched == 40 and cal.events == {}


def test_rewatch_within_30_min_merges():
    tr, done, cal = make()
    tr.now_playing("A", True, at(0))
    tr.now_playing("B", True, at(5))
    tr.now_playing("A", True, at(10))
    tr.stopped(at(13))
    assert len([e for e in cal.events.values() if e[0] == "Title A"]) == 1
    a = next(e for e in cal.events.values() if e[0] == "Title A")
    assert a[3] - a[2] == timedelta(minutes=8)


def test_idle_timeout_finishes_session():
    tr, done, cal = make()
    tr.now_playing("A", True, at(0))
    tr.state(False, at(3))
    tr.tick(at(20))
    assert not done
    tr.tick(at(33))
    assert done and done[0].watched == 180


def test_connection_lost_stops_clock():
    tr, done, cal = make()
    tr.now_playing("A", True, at(0))
    tr.connection_lost(at(4))   # TV turned off
    tr.tick(at(40))
    assert done[0].watched == 240


def test_music_skipped():
    tr, done, cal = make(category="Music")
    tr.now_playing("A", True, at(0))
    tr.stopped(at(5))
    assert cal.events == {}


def test_capped_at_video_length():
    tr, done, cal = make()
    tr.now_playing("A", True, at(0), duration=120)
    tr.stopped(at(10))
    assert done[0].watched == 180


def test_two_tvs_name_in_notes():
    cal = FakeCal()
    syncer = Syncer(FakeStore(), cal, lambda v: VideoInfo(f"Title {v}", "Chan", None))
    living = Tracker(on_finish=syncer.process, source="Living room")
    bedroom = Tracker(on_finish=syncer.process, source="Bedroom")
    living.now_playing("A", True, at(0))
    bedroom.now_playing("B", True, at(1))
    living.stopped(at(5))
    bedroom.stopped(at(9))
    notes = {e[0]: e[1] for e in cal.events.values()}
    assert "on Living room" in notes["Title A"]
    assert "on Bedroom" in notes["Title B"]
