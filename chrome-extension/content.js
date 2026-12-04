// Watches the YouTube player in this page and sends the cumulative watch time
// of each playback to the background worker (which posts it to ytcal).
// Uses YtcalSession from session.js.

(() => {
  const SAMPLE_MS = 1000;
  const REPORT_EVERY = 30; // seconds between reports while a video plays
  const VIDEO_ID = /^[A-Za-z0-9_-]{11}$/;

  let current = null; // { s: YtcalSession, video: HTMLVideoElement, lastSent: number }
  let alive = true;

  const now = () => Date.now() / 1000;
  const newSessionId = () =>
    "c-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 10);

  function pickVideo() {
    // Only the main player and the Shorts player. Not the muted hover previews.
    const videos = [...document.querySelectorAll("#movie_player video, #shorts-player video")];
    return videos.find((v) => !v.paused && !v.ended && v.readyState >= 2) || current?.video || null;
  }

  function videoIdFor(video) {
    const url = new URL(location.href);
    let id = null;
    if (video.closest("#shorts-player, ytd-shorts, ytd-reel-video-renderer")) {
      id = url.pathname.match(/^\/shorts\/([^/?#]+)/)?.[1];
    } else if (url.pathname === "/watch") {
      id = url.searchParams.get("v");
    } else {
      id = url.pathname.match(/^\/(?:embed|live|shorts)\/([^/?#]+)/)?.[1];
    }
    // Miniplayer: the page moved on, the watch page still knows the video.
    if (!id) id = document.querySelector("ytd-watch-flexy[video-id]")?.getAttribute("video-id");
    return id && VIDEO_ID.test(id) ? id : null;
  }

  function adShowing(video) {
    return !!video.closest(".html5-video-player")?.classList.contains("ad-showing");
  }

  function send(force) {
    if (!current || !alive) return;
    const r = current.s.report();
    if (!r) return;
    const t = now();
    if (!force && t - current.lastSent < REPORT_EVERY) return;
    if (r.watched === current.lastWatched) return; // nothing new
    current.lastSent = t;
    current.lastWatched = r.watched;
    try {
      chrome.runtime.sendMessage({ type: "report", report: r }).catch(() => {});
    } catch {
      alive = false; // the extension was reloaded; this old script is orphaned
      clearInterval(timer);
    }
  }

  function close() {
    send(true);
    current = null;
  }

  function sample() {
    const video = pickVideo();
    if (!video) return;
    const id = videoIdFor(video);
    const t = now();
    if (!id) return;
    if (!current || current.s.videoId !== id || current.video !== video) {
      if (current) close();
      current = { s: new YtcalSession(newSessionId(), id, t), video, lastSent: 0, lastWatched: 0 };
      video.addEventListener("pause", onPause);
      video.addEventListener("ended", onEnded);
    }
    if (adShowing(video)) {
      current.s.reset(t);
      return;
    }
    current.s.advance(video.currentTime, video.duration, t);
    send(false);
  }

  function onPause(e) {
    if (current && e.target === current.video) {
      sample();
      send(true);
    }
  }

  // A replay after the end is a new playback.
  function onEnded(e) {
    if (current && e.target === current.video) {
      sample();
      close();
    }
  }

  const timer = setInterval(sample, SAMPLE_MS);
  addEventListener("pagehide", () => send(true));
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") send(true);
  });
})();
