# Bird's Eye: design

*Written 11 Dec 2026. A web UI in front of Frigate: per-person camera access and saved layouts, on the tunnel with Pocket ID. Phase 1 is live view. Recordings are phase 2.*

## 1. Why

Marc checks on the dog through Frigate, which means turning on Tailscale on his phone and using Frigate's own UI, which he doesn't like. Bird's Eye replaces that with a clean, phone-first page on the Cloudflare tunnel, behind the same sign-in as the other apps. Today it's mostly Marc. Sarah checks the cameras through Home Assistant, but Marc may move her over, so it's built for more than one person from day one, with each person seeing only the cameras Marc gives them.

**Success:** Marc taps the home-screen icon on 4G and sees the dog within a couple of seconds, without Tailscale, in his own saved layout. Sarah can be added later with, say, Kitchen, Living Room and Garden, and nothing else reaches her: not the printer cams, not the office.

## 2. Goals, non-goals, anti-goals

**Goals (phase 1)**
- Live view of Frigate's cameras, smooth enough to see what the dog is doing (about 1 s behind live).
- Per-person camera access, set by the admin, enforced on the server.
- Saved, named layouts per person, with a default one that opens first.
- Snapshots as the fallback: while a stream connects, when it fails, when the stream cap is reached, and in a "low data" mode.
- Reachable on the tunnel with Pocket ID **and** local passwords (Sarah stays on a password, by choice).
- Follows the design-uniformity standards: APP-STANDARD, DESIGN-SPEC, PWA-ICONS.

**Non-goals (phase 1)**
- Recordings, events, review, timeline: phase 2 (section 9).
- PTZ, two-way audio, audio of any kind (players are muted, with no unmute).
- Notifications and alerts: Frigate and Home Assistant already do these.
- Changing Frigate's own config from the app. Bird's Eye only reads Frigate.
- WebRTC and HLS (rejected, section 4).
- Home Assistant entities. Nothing obvious to expose yet; revisit in phase 2.

**Anti-goals: a failure even if it works**
- **Any path from the internet to Frigate that skips the camera check.** Frigate stays on the LAN. Every stream, snapshot and (later) clip goes through one permission function.
- Slower to a first picture than Frigate over Tailscale.
- Streams left running in a background tab or a locked phone, eating 4G data and server threads.
- A cluttered UI. It's a camera viewer: the pictures are the page.

## 3. What's there now (checked 11 Dec 2026 against the live Frigate)

- **Frigate 0.18.2** on Unraid (192.168.4.100), in Docker. Auth is on, on port **8971**. Port **5000** (the internal, unauthenticated API) answers from the LAN, and Bird's Eye uses it. *That 5000 is open to the whole LAN is the current state, not something this project changes; flag it to Marc separately.*
- **9 cameras**: `LivingRoom`, `Kitchen`, `Garden` (2304×1296), `GamingRoom`, `Office` (1280×720), and four printer cams, `BambuP1P`, `BambuP1PTop`, `BambuP1S` and `BambuP1STop` (1920×1080). Each has a single ffmpeg input doing record and detect, and `live.streams` maps it to a go2rtc stream of the same name.
- **go2rtc has no streams configured** (`/api/go2rtc/streams` is `{}`). Frigate's live view is falling back to jsmpeg. **Prerequisite for this project (Marc, on Unraid):** add a go2rtc restream for each camera, plus a substream (`<Camera>_sub`) where the camera has one. List both under each camera's `live.streams`, so Frigate and Bird's Eye both know them. Until it's done, Bird's Eye still works, on snapshots alone.
- **Every reachable camera sends H.264** (Frigate's ffprobe, 11 Dec), which MSE plays in every target browser, so nothing needs transcoding. `GamingRoom` and `Office` are unplugged (section 8).
- `GET /api/<camera>/latest.jpg?h=360` works on port 5000 (about 300 KB at full size; much smaller with `h=`).
- go2rtc's MSE websocket is reached through Frigate at `ws://192.168.4.100:5000/live/mse/api/ws?src=<stream>`.

## 4. Approaches considered

How video gets from Frigate to the phone. In every option Bird's Eye passes the video through itself, so Frigate stays private and the camera check is done on the server.

| | What | Trade-off |
|---|---|---|
| **A. Websocket stream (MSE)** | go2rtc's MSE websocket goes through Bird's Eye, which checks permission and pipes it to the browser; go2rtc's own player script plays it | Real video, about 1 s behind live, works through the tunnel and on iPhone Safari (iOS 17.1+ ManagedMediaSource). Needs websocket support in Flask (`flask-sock`), and each viewer holds a thread. |
| B. Snapshot polling | refresh `latest.jpg` every 1–2 s | Simple, works anywhere, light on data. Choppy. |
| C. HLS | go2rtc's `.m3u8` through Bird's Eye | Native on iPhone, but 3–10 s behind live, go2rtc's least mature output, and the most likely to run into Cloudflare's video terms (cacheable chunks). |

WebRTC was ruled out up front: it needs UDP, which the Cloudflare tunnel doesn't carry.

**Marc picked A, with B as the fallback.** C adds nothing A doesn't cover.

## 5. Decided

### 5.1 Stack and placement (APP-STANDARD 1–6, 13, 14)
- Flask + Jinja, gunicorn with **one worker**, threads, systemd, SQLite in `/var/lib/birdseye/`. `flask-sock` (and an upstream websocket client) come from `.venv/` via `requirements.txt`, as section 1 allows.
- Its own LXC, made through claude-ops' proposal flow. Repo `marctew/birdseye`. ControlPanel boot mode `last` (it needs Unraid's Frigate).
- Tunnel hostname `birdseye.marctew.co.uk`, joining the two shared Cache Rules (APP-STANDARD 13). Websockets go through the tunnel by default. Check Browser Integrity Check doesn't block the websocket upgrade from the PWA.
- Config in `/etc/birdseye.env`: `FRIGATE_URL=http://192.168.4.100:5000`, the secret key, and the Pocket ID client (sealed in with `pocketid-inbox`, never seen by Claude).
- PWA icons and manifest per PWA-ICONS.md.

### 5.2 People and sign-in (APP-STANDARD 9 and 14)
- The standard multi-user model, copied from Muddy Paws: `users` table, `admin`/`member` roles, `gen`, first-run `/setup` from the LAN only, lockouts, CSRF.
- Pocket ID (section 14) as well as passwords. Group `household` (section 8); a group decides who gets past Pocket ID, while Bird's Eye's own table decides what they see.
- **Admins see every camera.** Members see only the cameras ticked for them.

### 5.3 Cameras and access
- Bird's Eye keeps a `cameras` table synced from Frigate's `/api/config`: at start, every 5 minutes, and from a "Refresh from Frigate" button in Settings. Each row holds the Frigate name, a display name the admin can edit ("Living room"), a sort order, the go2rtc stream for **grid** tiles and for **full screen** (picked from the camera's `live.streams`, defaulting to the substream for grid and the main stream for full screen if both exist, else the only one), and `hidden` (the admin can hide a camera from everyone, e.g. a printer cam).
- **A new camera in Frigate is visible to admins only** until someone is given it.
- **A camera that disappears from Frigate** is kept, marked gone; its tiles show "This camera isn't in Frigate any more".
- `camera_access(user_id, camera_id)`: a row means the member can see it.
- **One function, `can_view(user, camera)`, guards everything:** the stream websocket, snapshots, layout saving, layout rendering and the camera list. A camera someone can't view returns 404, not 403, so its name isn't confirmed.

### 5.4 Layouts
- A layout has a name, an owner, a grid and an ordered list of tiles (camera + whether that tile uses the grid or full-screen stream; defaults to grid).
- Grids: **1, 2, 2×2, 3×3**. On a phone in portrait, a "2" stacks vertically.
- Each person has their own layouts and picks one as their **default**, opened at `/`. With no layouts yet, `/` shows an automatic "All my cameras" grid.
- **Admins can share a layout** with everyone. People see a shared layout with only the tiles they can view; if none, it isn't listed for them. Members' layouts are private.
- Saving a layout refuses any camera the person can't view.
- The layout switcher is in the header; on a phone, swiping left and right also moves between layouts.
- Tap a tile for full screen, which switches it to the full-screen stream; tap or swipe down to go back.

### 5.5 Live streams (approach A)
- Browser: `wss://birdseye…/ws/live/<camera_id>?q=grid|full`. go2rtc's player script (`video-rtc.js`/`video-stream.js`, from the go2rtc release that matches Frigate's) is vendored into `static/`, set to **MSE only**, muted.
- Server: the websocket route checks the session (`gen` included), checks the `Origin` header matches the app's own host (websockets aren't covered by CSRF tokens), runs `can_view`, takes a stream slot, then opens the upstream websocket to `FRIGATE_URL/live/mse/api/ws?src=<stream>` and pipes both ways until either side closes. A sign-out, password change or loss of access (`gen` bump or access row removed) ends open streams within a few seconds.
- **Stream cap: 12 open live streams across the app** (one per viewer's tile), changeable in Settings. *Builder's call (Claude): 12, not 8, so one person's 3×3 layout fits with room for a second viewer. One upstream connection per viewer keeps the code simple; sharing an upstream between viewers isn't worth it at household scale.* Past the cap the tile falls back to snapshots with a small "Live limit reached" note. Size `--threads` (expect about 48) so that 12 streams (and whatever threads the websocket libraries use per connection) still leave at least 16 for normal requests.
- **No streams in the background:** on `visibilitychange` to hidden, every stream closes; it reconnects on return. After 10 minutes with no touch, streams pause behind a "Still watching?" tap. A failed stream retries after 5, 15 and 30 s, showing snapshots meanwhile, then stays on snapshots with a "Live unavailable, retry" button.

### 5.6 Snapshots (approach B, the fallback)
- `GET /snap/<camera_id>.jpg?h=<height>` checks `can_view`, then fetches `FRIGATE_URL/api/<camera>/latest.jpg?h=…`. `Cache-Control: private, no-store`.
- Shown instantly on every tile while its stream connects, so there's a picture straight away.
- Refreshed every 2 s while the tile is on snapshots and the page is visible. Height matches the tile (grid about 360, full screen 1080).
- **Low data mode** (a toggle in the header menu, kept per device in `localStorage`): snapshots only, no live streams, every 5 s.
- A per-person rate limit on `/snap/` stops a stuck tab from hammering Frigate.

### 5.7 Settings (admin)
- **Cameras:** display names, order, hidden, grid/full-screen stream, "Refresh from Frigate", the Frigate connection status.
- **People:** the standard people card plus a **camera grid**: one row per member, one tick per camera.
- **Streams:** the live stream cap, and how many are open now and by whom.
- The standard Design system card and the rest of APP-STANDARD 4.
- Logged in the action log: sign-ins, access changes, people changes and layout sharing. Viewing isn't logged.

## 6. Constraints
- Every APP-STANDARD rule applies: one gunicorn worker, no Node or build step, plain JS, the uniform CSS, `scripts/update.sh`, `/healthz`, the updater.
- The Cloudflare tunnel closes idle connections after about 100 s; live video is never idle, but a paused stream must close cleanly, not hang.
- Cloudflare's terms are wary of serving a lot of video through their network. A household checking a dog cam is small, but keep video traffic modest by design (the cap, closing streams in the background, low data mode), and never let Cloudflare cache video.
- iPhone Safari needs iOS 17.1+ for MSE (ManagedMediaSource). Older iOS gets snapshots.

## 7. Left to the builder
- The websocket libraries (`flask-sock` for the server side is the expected choice; the upstream client is open), and the thread arithmetic in 5.5, measured on the LXC.
- The LXC's size (it moves bytes and runs no transcoding; small is expected), its IP and VMID through claude-ops.
- Responsive grid behaviour beyond 5.4, the full-screen gesture details, and how the layout editor orders tiles (drag or up/down buttons).
- Tests, a `docs/verification.md` as other apps keep, and the acceptance checks for APP-STANDARD 8.
- Whether `/api/v1` from API-STANDARD is worth adding now. Nothing needs it in phase 1.

## 8. Settled with Marc (11 Dec 2026)
- **Pocket ID group: `household`.** Run `pocketid-app` with `--group household` (plan, then `--apply` after Marc's OK).
- **Cameras are TP-Link Tapo (mostly TC60).** Tapo cameras give a main stream at `rtsp://<user>:<pass>@<ip>:554/stream1` and a substream at `/stream2` (640×360). So every house camera gets a `<Camera>_sub`: grid tiles use it, full screen uses the main stream.
- **`GamingRoom` and `Office` are unplugged.** Ignore them: no go2rtc entries for now. Bird's Eye still lists them (they're in Frigate's config), and their tiles show "Camera offline" off a failed snapshot, never an error page.
- **The go2rtc change is done (11 Dec 2026, 12:55 UTC).** Claude made it through claude-ops while Marc had Unraid writable. The config is `/mnt/user/appdata/frigate/config.yaml`; the backup from before the change is `config.yaml.bak-20261211`. Seven cameras (the three house cams and the four Bambu cams, which are also Tapos on `stream1`/`stream2`) each have `<Camera>` and `<Camera>_sub` in go2rtc (14 streams), Frigate records from `rtsp://127.0.0.1:8554/<Camera>`, and `live.streams` lists `Main` and `Sub`. Checked: all 14 streams have a producer, MP4 plays from go2rtc, snapshots work, every camera runs at 5 fps, and new recording segments are being written. Frigate's detection is off on every camera, so phase 2 has recordings but no detections unless Marc turns detection on.
- **Vital Signs (192.168.4.70) also pulls Frigate snapshots** from port 5000. Keep that in mind if 5000 is ever locked down.

### The Frigate config pattern (as applied)

Tapo cameras allow only a few RTSP connections at once, so the camera is pulled once, by go2rtc, and Frigate reads its own record stream from go2rtc too. Kitchen is shown; do the same for LivingRoom and Garden, with each camera's IP and Tapo camera-account login (or Frigate's `{FRIGATE_…}` env-var substitution for the password):

```yaml
go2rtc:
  streams:
    Kitchen:
      - rtsp://USER:PASS@KITCHEN_IP:554/stream1
    Kitchen_sub:
      - rtsp://USER:PASS@KITCHEN_IP:554/stream2

cameras:
  Kitchen:
    ffmpeg:
      inputs:
        - path: rtsp://127.0.0.1:8554/Kitchen
          input_args: preset-rtsp-restream
          roles: [record, detect]
    live:
      streams:
        Main: Kitchen
        Sub: Kitchen_sub
```

- The printer cams (`BambuP1P` and the rest) get one go2rtc entry each, from the source path they already use, with `live.streams` naming it. No substream.
- *Optional, Marc's call:* detect on `Kitchen_sub` (a second input with `roles: [detect]`, and `detect` at 640×360) instead of 2304×1296, which cuts Frigate's CPU a lot. Zones are stored relative in Frigate 0.14+, so they survive, but check detection is still good enough. Bird's Eye doesn't need it.
- Check afterwards: `/api/go2rtc/streams` lists the streams, and Frigate's own live view switches from jsmpeg to MSE.

## 9. Phase 2: recordings (outline only)
Frigate's review items and recordings for the cameras a person can view: a day timeline per camera, event and detection thumbnails, and clip playback with seeking, all through `can_view`. Clips are Range requests proxied from Frigate (see APP-STANDARD 3 on seekable files). This needs its own design round before it's built.
