"""Look up title, channel and category for a video. No API key needed."""

from __future__ import annotations

import json
import logging
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Optional

log = logging.getLogger(__name__)

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"


@dataclass
class VideoInfo:
    title: str
    channel: Optional[str]
    category: Optional[str]


def _get(url: str) -> str:
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept-Language": "en-US,en;q=0.9",
        "Cookie": "CONSENT=YES+1",
    })
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.read().decode("utf-8", "replace")


def fetch(video_id: str) -> VideoInfo:
    url = f"https://www.youtube.com/watch?v={video_id}"
    title, channel, category = f"YouTube video {video_id}", None, None

    try:
        o = json.loads(_get("https://www.youtube.com/oembed?format=json&url=" + urllib.parse.quote(url)))
        title = o.get("title") or title
        channel = o.get("author_name")
    except Exception as e:  # private / removed videos fail here
        log.warning("oEmbed failed for %s: %s", video_id, e)

    try:
        m = re.search(r'"category":"([^"]+)"', _get(url))
        if m:
            category = m.group(1)
    except Exception as e:
        log.warning("Category lookup failed for %s: %s", video_id, e)

    return VideoInfo(title=title, channel=channel, category=category)
