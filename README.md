# YouTube → Google Calendar

Every YouTube video you watch on your Apple TVs, in the SmartTube app on your iPhone or in Chrome on
your computer becomes an event in a "YouTube" calendar.

- Event time = when you started, length = how long it actually played (pauses and ads not counted).
- Event notes = the video URL, channel and watch time.
- Skips videos watched under 1 minute and videos in the Music category.
- Rewatching the same video within 30 minutes extends the same event.

How it works: the listener pairs with the YouTube app on the TV like a phone remote
(the "Lounge" API, same as iSponsorBlockTV) and receives play/pause/video events.

## Setup (one time)

1. Set up the Python environment:

   ```bash
   python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
   ```

2. Create a Google service account (a robot account that writes to your calendar):
   1. Open https://console.cloud.google.com/ and pick your project.
   2. Enable the **Google Calendar API**:
      https://console.cloud.google.com/apis/library/calendar-json.googleapis.com
   3. Open https://console.cloud.google.com/iam-admin/serviceaccounts/create,
      name it `ytcal`, click **Create and continue**, then **Done** (no roles needed).
   4. Click the new service account → **Keys** → **Add key** → **Create new key** → JSON.
      Save the file as `data/google_service_account.json`.

3. Create the calendar and share it with the service account:
   1. In Google Calendar (web), **Other calendars → + → Create new calendar**, name it `YouTube`.
   2. Open its settings → **Share with specific people** → add the service account email
      (`client_email` in the JSON) with **Make changes to events**.
   3. Copy the **Calendar ID** from **Integrate calendar**, then:

      ```bash
      .venv/bin/python -m ytcal set-calendar <calendar id>
      ```

   (Alternative: OAuth with `google-auth` and `data/google_client_secret.json`. Only use it if
   the OAuth app is published; in "Testing" mode Google expires the sign-in after 7 days.)

4. Pair each Apple TV: in the YouTube app open **Settings → Link with TV code**, then:

   ```bash
   .venv/bin/python -m ytcal pair 123456789012 --name "Living room"
   ```

   Repeat for each TV with its own code and name. The name shows in the event notes.
   List paired TVs with `.venv/bin/python -m ytcal tvs`. Pairing again replaces that TV's entry.
   Works side by side with iSponsorBlockTV.

## iPhone (optional)

The official YouTube app on the iPhone gives no events. Use the fork of SmartTubeIOS
(https://github.com/benklinger/SmartTubeIOS, branch `ytcal`) to watch on the phone. The fork
sends the watch time of each video to the webhook of this service (`POST /phone`, port 8787).

```mermaid
flowchart LR
    APP[SmartTube fork<br/>on the iPhone] -->|HTTPS, token| CF[Cloudflare Tunnel<br/>your hostname]
    CF --> WH[Webhook in ytcal<br/>port 8787]
    WH --> RULES[Same rules as the TVs]
    RULES --> CAL[Google Calendar]
```

The phone and the computer must reach the webhook over HTTPS from anywhere. One way is a
Cloudflare Tunnel (free, no open port on your router):

1. Add a domain to Cloudflare, then create a tunnel and a public hostname, for example
   `ytcal.example.com` → `http://<ytcal host>:8787`, with your own domain.
2. Make only the path `/phone` public (the webhook has no other paths, but this keeps it small).

Any other HTTPS reverse proxy (Tailscale Funnel, Caddy, nginx) works the same way.

Then:

1. Print the token of the webhook (made on the first run, kept in `data/phone_token`):

   ```bash
   docker exec ytcal python -m ytcal phone-token
   ```

2. In the app open **Settings → Calendar sync** and set:
   - **Webhook URL**: `https://<your hostname>/phone`
   - **Token**: the token from step 1
   - **Device name**: the name for the event notes (default `iPhone`)
3. Tap **Test connection**. It shows `OK` and the time.

Notes:

- The app sends a report about every 30 s while a video plays. Reports are cumulative, so a
  lost report does no harm. The app keeps unsent reports and sends them when the network is back.
- An event is written about 3 minutes after the video stops, or when the next video starts.
- Nothing is sent in Incognito or when watch history is off in the app.
- Keep the token secret. Anyone with the token can add events to your calendar.

## Computer (Chrome extension, optional)

The extension in `chrome-extension/` sends the watch time of YouTube videos in Chrome to the
same webhook as the iPhone app. It uses the same token and the same rules.

1. Open `chrome://extensions` and turn on **Developer mode** (top right).
2. Click **Load unpacked** and select the `chrome-extension` folder of this repository.
3. Click the extension icon (pin it from the puzzle menu) and set:
   - **Webhook URL**: `https://<your hostname>/phone`
   - **Token**: the token from `docker exec ytcal python -m ytcal phone-token`
   - **Device name**: the name for the event notes (default `Chrome`)
4. Click **Test connection** and allow access to the server. It shows `Last OK` and the time.

Notes:

- It counts only the main player and Shorts on youtube.com (also embedded players), not the muted
  previews on the home page. Ads, pauses and seeks are not counted. At 2x speed it counts real time.
- It sends a report about every 30 s and when the video pauses, ends or the tab closes.
  Unsent reports are kept and sent again every minute.
- Nothing is sent from Incognito windows.
- After a `git pull`, click the reload icon of the extension in `chrome://extensions`.
- Tests: `node --test chrome-extension/session.test.js`

## Run

Locally (to try it):

```bash
.venv/bin/python -m ytcal run
```

Always on, in Docker (on any computer that is always on, e.g. a Mac mini or a NAS):

```bash
docker compose up -d --build
docker compose logs -f
```

All state lives in `data/` (Google key, TV pairings in `tvs.json`, phone token, calendar ID, recent sessions).

## Tests

```bash
.venv/bin/python -m pytest -q
```
