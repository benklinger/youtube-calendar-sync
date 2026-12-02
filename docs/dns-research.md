# Can DNS replace per-device pairing for ytcal?

Research date: 2026-11-21. Written in ASD-STE100 Simplified Technical English.

## 1. Short answer

**No.** DNS cannot give the video ID. DNS can only show that a device talks to YouTube, and when.
A network method that sees the video ID (TLS interception) does not work on the YouTube apps for tvOS and iOS.

A hybrid is possible:

- Keep the Lounge listener for the 2 Apple TVs (best data).
- Get video IDs for the phone from the YouTube watch history of the account.
- Get the phone watch time from an iOS Shortcut automation (app open / app close), or from DNS or traffic timing as a weaker option.

```mermaid
flowchart LR
    subgraph Today
      ATV[2 Apple TVs] -->|Lounge API: video ID + play state| YT[ytcal]
    end
    subgraph "DNS only"
      ANY[Any device] -->|hostname + time + client IP| DNS[Resolver]
      DNS -.->|NO video ID| X((gap))
    end
    subgraph "Hybrid for phone"
      PH[iPhone] -->|Shortcut: app opened / closed| YT
      HIST[Watch history<br/>video ID + start time] --> YT
    end
    YT --> CAL[Google Calendar]
```

## 2. What a DNS resolver can see

| Data | DNS resolver sees it? | Note |
|---|---|---|
| Client IP (which device) | Yes | Only if the device uses the local resolver. |
| Hostname, e.g. `rr3---sn-xxx.googlevideo.com` | Yes | Video stream servers. |
| Hostname `i.ytimg.com`, `youtubei.googleapis.com` | Yes | Thumbnails, app API. |
| Time of the query | Yes | Only when the cache is empty. |
| URL path, e.g. `/vi/<videoId>/hqdefault.jpg` | **No** | Encrypted inside HTTPS. |
| Video ID, title, play / pause | **No** | Inside encrypted app traffic. |

### Thumbnail URLs (`i.ytimg.com/vi/<videoId>/…`)

- The video ID is in the URL path.
- HTTPS encrypts the full URL path. DNS sees only `i.ytimg.com`.
- TLS SNI also shows only the hostname, not the path.
- ECH (Encrypted Client Hello, RFC 9849, March 2026) can hide the hostname as well.
- Result: **no DNS or SNI method can read a video ID.**

### Devices that do not use the local resolver

- **Encrypted DNS (DoH / DoT):** An iOS or tvOS configuration profile can send DNS to an external DoH server. Then the local resolver sees nothing. Apple devices also try to upgrade to encrypted DNS through `_dns.resolver.arpa`. Pi-hole blocks that name to keep control.
- **iCloud Private Relay (iPhone, Mac):** It sends DNS queries to Apple relays. The local resolver sees nothing. You can turn it off for one Wi-Fi network ("Limit IP Address Tracking" off also helps).
- **VPN on a device:** All DNS goes into the tunnel.
- **Mobile data (phone outside home):** The home resolver sees nothing. This is a large gap for a phone.
- **Hard-coded DNS:** Some apps and devices ignore DHCP DNS. You can force it with a router rule (redirect port 53, block known DoH hosts). That is router work, not Docker work.

## 3. Can DNS timing show "watching now" and for how long?

Partly. The accuracy is low.

```mermaid
sequenceDiagram
    participant TV as Device
    participant R as Local resolver
    participant G as googlevideo.com
    TV->>R: rr3---sn-xx.googlevideo.com ? (first query)
    R-->>TV: IP, TTL ~ 5 min
    TV->>G: video data (many minutes)
    Note over R: No new query while the cache is valid
    TV->>R: new query after TTL or server change
    Note over TV,G: Player buffers ahead, then pauses traffic
```

Problems:

1. **Caching.** The device caches the answer for the TTL. You see a query at the start, then gaps. A short TTL helps, but the device can still keep the connection open.
2. **Buffering.** The player loads 30 s to several minutes ahead. Traffic stops before playback stops.
3. **Pause is invisible.** A paused player and a buffered player look the same.
4. **Background noise.** The YouTube app, Home screen previews and autoplay previews also contact `googlevideo.com`. Short previews look like short views.
5. **No video borders.** Video 1 and video 2 use the same hosts. DNS cannot show where one video stops.

Estimated accuracy, DNS timing only:

| Value | Accuracy |
|---|---|
| "YouTube session on device X" | Good (±1–5 min at start and end) |
| Session length | ±10–30 % |
| Number of videos | Not available |
| Watch time per video | Not available |

**Better than DNS:** measure traffic bytes per client IP to Google video address ranges. Tools: router flow logs (NetFlow / sFlow), or `ntopng`. Bytes per minute show "stream active" more clearly than DNS queries. This needs the Mac mini as gateway, or a router that exports flow data. Buffering and pause problems stay the same.

## 4. Combine timing with watch history for video IDs

YouTube has no watch-history API in the YouTube Data API. Three other sources exist:

| Source | Video ID | Start time | Delay | Problems |
|---|---|---|---|---|
| myactivity.google.com, scraped with a signed-in headless browser | Yes | Yes (minute) | Minutes | Google bot checks, 2FA, cookies expire, page layout changes, ToS grey zone. Can break without warning. |
| Google Data Portability API (`myactivity.youtube`) | Yes | Yes | Up to 24 h per export | Made for EEA users. Needs app verification for restricted scopes. Check if your country is supported. Not near real time. |
| Google Takeout | Yes | Yes | Days | Manual or every 2 months. Not useful for a live calendar. |

Important facts about watch history:

- It records the **start time** of each video. It does **not** record watch time.
- It is per Google account, not per device. TV views and phone views are in the same list.
- It must be on ("YouTube History" in Google account settings).

Reconstruction algorithm:

1. Get history entries: video ID + start time.
2. Remove entries that the Lounge listener already logged (same video ID, start within ±2 min). These are TV views.
3. Group the other entries into phone sessions. Use session start and end from the Shortcut or DNS / traffic timing.
4. Duration of a video = next video start − this video start. Cap it with the video length and the session end.
5. Apply the existing rules: skip < 1 min, skip Music, merge rewatches within 30 min.

Estimated accuracy of this hybrid for the phone:

| Value | Accuracy |
|---|---|
| Video ID | Very good (if history is on) |
| Start time | ±1 min |
| Duration | ±1–3 min per video. Pauses are counted as watch time. Last video in a session depends on the session end. |
| Delay until the calendar event | 5–30 min (scraper) |

## 5. TLS interception (mitmproxy with a custom CA)

This is the only network method that can see URLs and video IDs. It does not work for this case.

| Point | Result |
|---|---|
| Certificate pinning | Most Google apps, YouTube included, pin certificates or reject user CAs. The app refuses the proxy and plays nothing. |
| tvOS custom CA | tvOS has no easy way to trust a custom root CA. It needs a profile and supervision (Apple Configurator). Pinning still blocks it. |
| iOS custom CA | Possible (profile + "Certificate Trust Settings"). Pinning still blocks the YouTube app. Safari / web YouTube works. |
| Pinning bypass | Needs a jailbreak or a modified app (Frida, patched IPA). Breaks after app updates. |
| QUIC / HTTP 3 | YouTube prefers QUIC (UDP 443). You must block UDP 443 to force TCP. |
| Security | You hold a root CA that can read all traffic of all devices, banking included. A leak of that key is a serious risk. |
| ToS / legal | Modifying the YouTube app and bypassing protections breaks the YouTube Terms of Service. In your own home on your own devices, legal risk is low. Do not intercept other people's traffic without consent. |

Conclusion: **do not use TLS interception.**

## 6. Recommendation

Use per-source methods. Do not use DNS as the main source.

```mermaid
flowchart TB
    subgraph Mac mini - Docker
      L[Lounge listener<br/>existing] --> M[Merge + rules<br/>skip <1 min, Music,<br/>merge 30 min]
      H[History poller<br/>myactivity scraper] --> D[Dedupe against<br/>Lounge events]
      W[Webhook endpoint<br/>phone app open/close] --> D
      D --> M
      M --> C[Google Calendar API]
    end
    ATV[Apple TV x2] --> L
    IP[iPhone Shortcut<br/>automation] --> W
    GA[Google account<br/>watch history] --> H
    MAC[Mac browser] -.->|optional: extension or same history poller| H
```

| Device | Method | Quality |
|---|---|---|
| 2 Apple TVs | Lounge listener (keep) | Exact video ID and play time |
| iPhone | Watch history (video ID) + Shortcut "YouTube opened / closed" → webhook on Mac mini (session time) | Good ID, ±1–3 min duration |
| Mac | Browser extension that reads the player state, or the same history poller | Extension: exact. History: like iPhone |
| DNS / traffic timing | Optional fallback for session start / end | Weak |

Why a Shortcut is better than DNS for the phone:

- It works on mobile data, with Private Relay, and with encrypted DNS.
- It shows when the app is in the foreground. DNS shows only network traffic.
- iOS Personal Automation "App is opened / closed" can run without a prompt. It can send an HTTP request ("Get Contents of URL").
- The webhook must be reachable from outside the home if you want mobile-data coverage (e.g. Tailscale).

Main risk of the recommendation: the myactivity scraper. Google can block it or change the page. Plan for failures: log errors, alert, and keep the TV path independent.

## Sources

- [RFC 9849: TLS Encrypted Client Hello](https://rfc-editor.org/rfc/rfc9849)
- [SANS ISC: Encrypted Client Hello ready for prime time](https://isc.sans.edu/diary/Encrypted+Client+Hello+Ready+for+Prime+Time/32778)
- [Pi-hole discourse: Apple TV encrypted DNS / `_dns.resolver.arpa`](https://discourse.pi-hole.net/t/apple-tv-4k-2022-lots-of-blocked-queries-when-its-asleep/80860)
- [NextDNS: Apple TV and profiles](https://help.nextdns.io/t/35hncsv/apple-tv-and-profiles-an-easy-install)
- [MacRumors: DNS over HTTPS on tvOS](https://forums.macrumors.com/threads/is-it-possible-to-use-dns-over-https-on-tvos.2320756)
- [Privaxy issue: Google apps use certificate pinning](https://www.github.com/Barre/privaxy/issues/96)
- [Google Data Portability API overview](https://developers.google.com/data-portability/user-guide/overview)
- [Data Portability API policy (EEA)](https://developers.google.com/data-portability/policy)
- [My Activity schema reference](https://developers.google.com/data-portability/schema-reference/my_activity)

Not verified with a source: current pinning in the YouTube tvOS / iOS build (community reports only), and the supported countries for the Data Portability API.
