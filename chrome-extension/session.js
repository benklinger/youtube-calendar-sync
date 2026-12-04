// Measures how long one playback really ran, in wall-clock seconds.
// Same rules as YtcalSession in the SmartTubeIOS fork:
// between two samples the played time is min(position delta, wall-clock delta).
//   - a pause, a stall or an ad makes the position stand still;
//   - 2x speed makes the position delta larger, so the wall clock wins;
//   - a jump faster than MAX_RATE is a seek, not playback.
// Pure logic: the caller passes the time in (seconds).

class YtcalSession {
  static MAX_RATE = 4;

  constructor(session, videoId, now) {
    this.session = session;
    this.videoId = videoId;
    this.startedAt = null; // wall-clock time the first counted playback began
    this.updatedAt = now; // wall-clock time of the last sample that added watch time
    this.watched = 0;
    this.duration = 0;
    this.lastWall = now;
    this.lastPosition = null;
  }

  /** Adds the time played since the previous sample. Returns true when `watched` grew. */
  advance(position, duration, now) {
    if (now < this.lastWall) return false;
    const last = this.lastPosition;
    const wall = now - this.lastWall;
    this.lastWall = now;
    this.lastPosition = position;
    if (Number.isFinite(duration) && duration > 0) this.duration = duration;
    if (last === null) return false; // the first sample only sets the baseline
    const content = position - last;
    if (!(content > 0) || content > wall * YtcalSession.MAX_RATE + 5) return false;
    const played = Math.min(content, wall);
    if (!(played > 0)) return false;
    if (this.startedAt === null) this.startedAt = now - played;
    this.watched += played;
    this.updatedAt = now;
    return true;
  }

  /** Forgets the baseline, e.g. while an ad plays. The next sample sets a new one. */
  reset(now) {
    this.lastPosition = null;
    this.lastWall = now;
  }

  report() {
    if (this.startedAt === null || this.watched < 1) return null;
    return {
      session: this.session,
      video_id: this.videoId,
      started_at: this.startedAt,
      updated_at: this.updatedAt,
      watched: Math.round(this.watched * 10) / 10,
      duration: this.duration,
    };
  }
}

if (typeof module !== "undefined") module.exports = { YtcalSession };
