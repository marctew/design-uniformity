# Junk Drawer: design

**Status:** for Marc's approval, 8 Dec 2026 (builder-checked; Marc's answers on Bitwarden and storage in).
**Home:** this file lives in design-uniformity only until `marctew/junkdrawer` exists; it moves there as `docs/design-junk-drawer.md` with the first commit.

Junk Drawer is a self-hosted clipboard that's shared between Marc's iPhone and his Windows PC (Mac later). Everything Marc copies on the PC is kept. Anything he sends up from the iPhone is waiting on the PC. Any item can be pinned so it's always there.

---

## 1. Why

Marc moves things between his iPhone and his Windows PC all the time: photos, bits of text, files. Today the workaround is WhatsApp-ing them to himself. The moment it's built for is this: he takes a photo on the iPhone, wants it in something on the PC, sends it up in a tap or two, turns to the PC, and it's already in the popup, ready to paste.

What success looks like:
- iPhone → PC is quicker than WhatsApp: share sheet or Back Tap, then hotkey on the PC, then click.
- PC → iPhone is copy on the PC, then open the PWA and tap.
- The history is there to scroll back through, and pinned things are always at the top on every device.

## 2. Goals, non-goals, anti-goals

**Goals**
- Capture everything copied on Windows (text, images, files), except what password managers mark as private.
- Get things from the iPhone into it three ways: the PWA (paste, or pick a photo), an iOS Shortcut from the share sheet or Back Tap, and a second Shortcut that copies the latest item back onto the iPhone.
- A native Windows tray agent with a hotkey popup to scroll, search and click an item back onto the clipboard, a settings window, and a sound when something arrives from another device.
- Pins that keep an item for good and show it first everywhere.
- It works away from home through the Cloudflare tunnel.

**Non-goals (v1)**
- The Mac agent. It's parked and comes last, against the same API (section 9).
- **Automatically putting things on the PC's clipboard.** An item from the iPhone waits in the popup; it never overwrites what Marc has copied on the PC (decided by Marc).
- Rich text (HTML/RTF) formatting. Only the plain text is kept.
- Folders. Copying a folder in Explorer is skipped. Files inside it aren't uploaded.
- More than one person. This is Marc's app.
- A public `/api/v1/` or Home Assistant entities. They can come later; nothing in v1 needs them.

**Anti-goals: it's a failure even if it "works" if…**
- Passwords from Bitwarden end up in it. That makes it a plaintext copy of the vault.
- Something from the phone silently replaces what's on the PC's clipboard.
- The popup is slow to open or feels laggy compared with Win+V.
- An uploaded file can run as a web page in the app (stored XSS through an `.html`/`.svg` upload).
- It quietly fills the LXC's disk.

## 3. Constraints

- **The server is built to `APP-STANDARD.md`.** That means Flask with Jinja, gunicorn with one worker and 32 threads, systemd, one LXC, SQLite plus files in `/var/lib/junkdrawer/`, `scripts/update.sh`, the design updater, `/healthz`, the caching rules (§12) and the tunnel rules (§13).
- **It's styled to `DESIGN-SPEC.md`**, in the **Files and tools** category, so the accent is **fuchsia** (`accent-fuchsia`). Icons follow `PWA-ICONS.md`.
- **iOS limits:**
  - Nothing on an iPhone can watch the clipboard.
  - A PWA reads the clipboard only on a tap, through Safari's "Paste" callout.
  - iOS PWAs can't be share-sheet targets.
  - So the Shortcut is how the iPhone gets a "send" in the share sheet.
- **I can't build or run WPF in the Linux cloud container.** The Windows agent is compiled by GitHub Actions on a Windows runner, and Marc is the tester on the real PC.
- **Single user, on the internet through the tunnel.** Section 4's single-password login, plus Pocket ID (§14). Junk Drawer is the **first single-password app on Pocket ID**, so it fills in the detail §14 leaves for that case and writes it back into APP-STANDARD.

## 4. Approaches considered (for the Windows agent)

The server side was fixed by APP-STANDARD. There were three options for the agent:

| | What | Trade-off |
|---|---|---|
| A | Python (pywin32 + pystray), with the popup being the server's own web page in a WebView2 window | One UI, written once, in Marc's language, and the Mac port is cheap. The popup needs the server and feels ~90% native. |
| **B (chosen)** | **Native C# / .NET 10 / WPF** | The snappiest, most native popup, the best handling of Windows clipboard formats, and proper settings (output device, start at sign-in, tray). Costs a second UI to maintain, and the Mac agent becomes its own codebase. |
| C | Tauri (Rust plus a web UI) | Small and cross-platform, but a Rust toolchain for a clipboard hook and a window is overkill. |

**Marc picked B**, because he wants a native agent with a real settings window: start at sign-in, tray behaviour, and sound notifications on a chosen output device.

## 5. What's in it

```
marctew/junkdrawer
  junkdrawer/            Flask package (server + PWA), to APP-STANDARD §2
  agent-windows/         C# solution: JunkDrawer.Agent (WPF), JunkDrawer.Agent.Tests
  shortcuts/             How to build the two iOS Shortcuts, step by step, with screenshots later
  .github/workflows/     agent-windows.yml: build, test, publish the .exe
  tools/ scripts/ deploy/ docs/   as APP-STANDARD
```

Build order: **1** server + PWA → **2** iOS Shortcuts → **3** Windows agent → **4** Mac (later). Each is usable when it lands: after step 1, the PWA alone already beats WhatsApp from a browser on the PC.

## 6. The server

### 6.1 Items

One table, `items`:

| Column | |
|---|---|
| `id` | integer key |
| `kind` | `text`, `image` or `file` |
| `text` | for `text`: the content (cap 1 MB) |
| `filename`, `mime`, `size` | for `image`/`file` |
| `sha256` | of the text (UTF-8) or the file bytes, for de-duplication |
| `blob` | path under `/var/lib/junkdrawer/blobs/<sha[:2]>/<sha>` (content-addressed, so a re-upload doesn't double-store) |
| `width`, `height` | for images |
| `source_device_id` | which device sent it (PC agent, the Shortcut, or the web UI = "Browser") |
| `source_app` | optional: the Windows process it was copied from (e.g. `chrome.exe`), shown small |
| `client_key` | the sender's idempotency key (UUID). The same key twice is the same item |
| `created_at`, `last_seen_at` | the list is ordered by `last_seen_at` |
| `pinned_at` | null = not pinned. Pins are ordered by `pinned_at`, newest first |

- **Duplicates:** if new content matches the `sha256` of a live item, that item's `last_seen_at` moves to now (it rises to the top) and no new row is made. Re-copying the same URL three times gives one item, not three.
- **Retention:** unpinned items older than **30 days** (by `last_seen_at`) are removed nightly. Pinned items are never removed. The number of days is a setting.
- **Delete is immediate and hard.** The row, its blob (if nothing else points at it) and its thumbnail go at once. There's no soft delete: if a password ever slips in, deleting it must really remove it. *(Claude's call, after the builder check.)*
- **Size:** **90 MB** per item, refused above that with a clear error. Cloudflare refuses request bodies over 100 MB on this plan, so a 100 MB file plus multipart overhead would fail only away from home, with Cloudflare's own 413. Long iPhone videos won't fit; that's accepted for v1, with no chunked uploads. *(Claude's call.)* The Settings page shows total storage, with a warning banner above a soft cap (default **10 GB**, a setting; Marc's choice). It's a clipboard, not an archive.
- **Storage and backups (Marc's choice):** blobs live on the LXC's own disk under `/var/lib/junkdrawer/`. The LXC gets a **24 GB** rootfs, enough for the 10 GB cap, thumbnails, the OS and headroom. It's in the PBS backups like any other app LXC (`pve_backup_add`, planned and confirmed as usual). Nothing goes on Unraid.
- **Thumbnails:** made on upload for images with Pillow (from apt). They go in `/var/cache/junkdrawer/thumbs/`, 400 px on the long edge, WebP. HEIC isn't expected (section 8 converts on the phone; Safari's file picker hands over JPEG), so if one arrives it's kept as a file with no thumbnail.
- **Images for the clipboard:** Windows wants PNG/DIB. Each image keeps its original, and the agent converts locally when it puts it on the clipboard (section 7.3), so the server stores just one copy.

### 6.2 Device API (agent and Shortcuts)

This follows APP-STANDARD §10 (device tokens, `jd_` prefix, shown once, hashed, a hint, soft removal, a lockout only for bad tokens, nothing in the log). It's a client API, so it goes beyond §10's ingest-only shape. These routes are outside the login check and check their own token with `Authorization: Bearer`:

| Route | |
|---|---|
| `POST /api/device/items` | Add an item. Either a JSON body `{"text": ..., "client_key": ..., "source_app": ...}`, or `multipart/form-data` with `file` plus the same fields. Answers `201 {"item": {...}}`, or `200` with the existing item if it's a duplicate or a repeated `client_key`. |
| `GET /api/device/items?after=<cursor>&limit=200` | History, pins first then newest, as item objects. Used to fill the agent's cache. `cursor` is opaque. |
| `GET /api/device/items/latest` | The newest non-pinned item **not sent by the calling device**, for the "copy latest" Shortcut, so it fetches what came from the PC rather than the photo the iPhone just sent. With `?kind=image`, the newest image. |
| `GET /api/device/items/<id>/content` | The text, or the file bytes. Always `Content-Disposition: attachment`. |
| `GET /api/device/items/<id>/thumb` | WebP thumbnail. |
| `POST /api/device/items/<id>/pin`, `/unpin` | |
| `DELETE /api/device/items/<id>` | |
| `GET /api/device/events` | Server-sent events: `item.created`, `item.updated` (pin, bumped to top), `item.deleted`. Each carries the item and the id of the sending device. A comment heartbeat every 25 s keeps the tunnel from dropping the connection. `Last-Event-ID` resumes. |

- Each open SSE stream holds one of gunicorn's 32 threads. With at most a handful of devices that's fine. Cap it at 8 streams and refuse a 9th with `503`, so a bug can't eat the pool.
- Item objects carry `id, kind, text_preview (first 300 chars), filename, mime, size, width, height, source (device name), source_app, created_at, last_seen_at, pinned`. The full text comes only from `/content`, so the list stays light.

### 6.3 The web app / PWA

These are the app's own pages and page APIs (session plus CSRF, as APP-STANDARD §4). It's laid out for the iPhone first and works the same in a desktop browser.

```
┌────────────────────────────────────┐
│ Junk Drawer                   ⚙    │
│ ┌────────────────────────────────┐ │
│ │  ⎘ Paste   📷 Add photo   📎 File│ │  ← "drop zone" on desktop
│ └────────────────────────────────┘ │
│ [All] [Pinned] [Images] [Text] [Files]   🔍 │
│ ── Pinned ──                       │
│ 📌 WiFi guest password text…   ⧉   │
│ ── Today ──                        │
│ [thumb] IMG_4411.jpg · iPhone · 2m ⧉│
│ "https://…"  · PC · chrome · 14m   ⧉│
│ 📄 quote.pdf · PC · 1h             ⤓│
└────────────────────────────────────┘
```

- **Paste** calls `navigator.clipboard.read()` on the tap. On iOS that shows Safari's "Paste" callout, then takes the image or text. **Add photo** is a file input (`accept="image/*"`) that opens the photo library directly, which means a photo doesn't even need copying first. **File** takes any file. On desktop, drag-and-drop onto the page and Ctrl+V on the page also work.
- **Copy (⧉):** text goes through `navigator.clipboard.writeText`. Images go through `ClipboardItem` with a PNG promise made inside the tap (what Safari requires), and the server converts the image to PNG on request (`/items/<id>/png`). Other files get **download**, plus **Share** (`navigator.share({files})`) on iOS. After a copy a toast says "Copied", per DESIGN-SPEC 7.10.
- Each row has pin and delete (an inline confirm popover, 7.10). Search covers text and filenames. Tapping an image opens it full size.
- The page updates live from the same events stream (a session-authenticated twin at `/api/events`).
- **Settings:**
  - **Devices:** add one, see its token once with its setup steps (PC agent: server URL plus token; Shortcut: the same, with the recipe link), replace a token, remove a device.
  - **Keeping things:** retention days, the soft storage cap, current usage.
  - The password, the Pocket ID card, the Design system card, and About.
- It's a PWA with a manifest and icons per `PWA-ICONS.md`, for "Add to Home Screen".

### 6.4 Security

- **Uploads are never served as pages.** Every `/content` and download answer is `Content-Disposition: attachment` with `X-Content-Type-Options: nosniff`. Only server-made thumbnails and PNG conversions are served inline, as images. The CSP stays strict.
- The caching rules are as APP-STANDARD §12, and everything is `private`/`no-store`. The tunnel Cache Rules are as §13 (both rules). There's no `/api/v1/`, so the BIC rule isn't needed, but **`/api/device/` does need it.** The agent and the Shortcut aren't browsers, so they'd hit Cloudflare's `1010`. The Configuration Rule turns off Browser Integrity Check for `/api/device/` on this host.
- **Login:** single password (§4) plus Pocket ID. The Pocket ID group is asked when it's set up, per §14. As a single-user tool it's probably `homelab`, but Marc decides.

## 7. The Windows agent

C# / .NET 10 / WPF. It's per-user: no admin, no service, no installer. It runs as one self-contained `JunkDrawer.exe` (win-x64) that lives in `%LOCALAPPDATA%\JunkDrawer\`, with its data (settings, local cache) alongside.

### 7.1 Capture

- A hidden message window registers `AddClipboardFormatListener`. On `WM_CLIPBOARDUPDATE` it waits ~250 ms (apps write formats in bursts), then reads the clipboard.
- **Skip private copies.** Anything carrying `ExcludeClipboardContentFromMonitorProcessing`, `CanIncludeInClipboardHistory = 0` or `CanUploadToCloudClipboard = 0` is skipped. These are Windows' own conventions, and Bitwarden, 1Password and KeePassXC set them. There's also an **excluded apps** list, matched on the clipboard owner's process name, preloaded with the common password managers and editable in settings. *Check with Marc's Bitwarden desktop version on day one that it really sets these; if not, the process-name list is the backstop.*
- **Browser copies are held back (Marc's choice, because he mostly uses the Bitwarden *browser extension*).** The extension copies through the browser's clipboard API, so the owner is `chrome.exe`/`msedge.exe`, and the private formats aren't set. A copy whose owner is a browser (`chrome`, `msedge`, `firefox`, `brave`, `opera`, `vivaldi`; editable list) therefore waits **15 s** in memory before it's captured. If the clipboard is cleared or changes to something else within that time, it's dropped and never written to disk or the outbox. **It relies on Bitwarden's "Clear clipboard" setting being 10 s** (a setup step in the agent's first-run screen and README). Copies from browsers just appear in Junk Drawer 15 s later; everything else is immediate. The hold time is a setting (5–60 s). Text-only: images and files from browsers aren't held.
- **Belt and braces:** a tray action, **"Forget the last capture"**, hard-deletes the newest item locally and on the server, for anything that slips through.
- **Skip its own writes.** When the agent puts an item on the clipboard it adds a private `JunkDrawer.Origin` format, and copies carrying that format are ignored, so clicking an item doesn't re-upload it.
- **What it takes, in order:**
  1. Files (`CF_HDROP`): one item per file, each up to 90 MB. Larger files and folders are skipped, with a tray balloon the first time.
  2. An image: the `PNG` format if present, else `CF_DIBV5`/`CF_DIB` converted to PNG.
  3. Unicode text: trimmed-empty text is skipped, and text over 1 MB is skipped.
- It records `source_app` from the clipboard owner's process.
- **Pause capture** from the tray: for 15 minutes, 1 hour, or until it's resumed. The tray icon shows it's paused.

### 7.2 Sync

- **Outbox:** each capture is written to a local queue (SQLite via `Microsoft.Data.Sqlite`, with files kept alongside) and given a `client_key` before upload, so copies made offline go up later in order and a retry can't duplicate anything. It retries with backoff.
- **Cache:** item metadata and thumbnails for the whole history live locally, filled from `GET /items` and kept current by the events stream. If the stream drops, it reconnects with backoff and catches up from the cursor. Full content is fetched when an item is clicked and kept in an LRU cache (default 1 GB).
- The popup always opens from the cache, so it's instant and still shows everything if the server is down. Fetching uncached content then fails with a clear message.

### 7.3 Putting an item back

Clicking or pressing Enter on an item puts it on the clipboard with the `JunkDrawer.Origin` marker, closes the popup, and shows a brief "Copied" message.
- **Text:** Unicode text.
- **Image:** `PNG` + `CF_DIBV5` + `CF_DIB`, so it pastes into everything from Paint to Teams, plus `CF_HDROP` pointing at the cached file, so Explorer pastes it as a file.
- **File:** `CF_HDROP` pointing at the cached copy, under its original name in a per-item folder in the cache.

The agent doesn't paste for Marc. He presses Ctrl+V himself.

### 7.4 The popup

```
┌───────────────────────────────────┐
│ 🔍 search…              ⏸  ⚙      │
│ All  Pinned  Images  Text  Files  │
│ 📌 WiFi guest password…           │
│ [▓] IMG_4411.jpg      iPhone · 2m │  ← highlighted, Enter copies
│ "https://…"         chrome · 14m  │
│ 📄 quote.pdf              PC · 1h │
└───────────────────────────────────┘
```

- **The hotkey:** default **`Ctrl+Shift+V`** (`RegisterHotKey`). It's changeable in settings, and settings warns if the hotkey is already taken. *`Ctrl+Shift+V` is "paste as plain text" in some apps; Marc can rebind it.*
- **Position:** it opens by the mouse cursor, kept inside that monitor's work area. Borderless, rounded, with a shadow.
- **Behaviour:** the search box has focus. ↑/↓ move, Enter copies, Esc or clicking away closes it. Rows show a thumbnail or icon, a snippet, a source badge (iPhone / PC / Browser) and a relative time. Hover or right-click gives pin, delete, and "Open" for files and images.
- **The same window, opened from the tray** ("Open Junk Drawer"), is a normal resizable window for a longer browse. Minimise and close send it to the tray if that's on.
- **Look:** the agent can't use the CSS, so the WPF resource dictionary copies DESIGN-SPEC's tokens by hand: the neutrals, the fuchsia accent, radius and type. It's dark or light following Windows' app theme.

### 7.5 Tray and settings

- **The tray menu:** Open Junk Drawer · Pause capture ▸ · Settings · Quit.
- **The settings window** is a few tabs:
  - **Server:** URL, device token (stored with DPAPI, current user), and "Test connection".
  - **General:**
    - Start when I sign in (the `HKCU\…\Run` key; default on).
    - Close and minimise go to the tray (default on).
    - Hotkey.
    - Theme (follow Windows / dark / light).
  - **Capture:**
    - On/off.
    - Excluded apps.
    - Capture files on/off.
    - Max file size (≤ 90 MB).
  - **Notifications:**
    - Play a sound when something arrives from another device (default on).
    - Sound: a few built in, or choose a `.wav`.
    - **Output device:** a list from Windows' audio endpoints (NAudio `WasapiOut`), with "Default device" as the first entry.
    - Volume and a **Test** button.
    - Windows toast on arrival (default **off**; Marc's happy for it to just wait in the popup).
  - **Storage:** local cache size, plus "Clear cache".
  - **About:** version and a "check for update" link (7.6).
- Nothing plays or pops up for the agent's own captures, only for items from other devices.

### 7.6 Build and release

- **The build:** `.github/workflows/agent-windows.yml` on `windows-latest`. It restores, builds and runs the tests, then `dotnet publish -r win-x64 --self-contained -p:PublishSingleFile=true`. It uploads the `.exe` as a workflow artefact on every push touching `agent-windows/**`, and as a GitHub Release asset on a `agent-v*` tag. Per the existing note on design-uniformity, tags may need pushing from the PC if the cloud session can't push them.
- **Distribution:** `scripts/update.sh` doesn't build it. The app serves the latest agent from `/var/lib/junkdrawer/agent/JunkDrawer.exe` with its version, put there by hand or by a small `tools/fetch_agent.py` that pulls the latest release using the repo's deploy key or a token. Settings offers **Download Windows agent**. The agent compares its version with the server's `GET /api/device/agent` on start and shows "Update available" in the tray menu. In v1, updating means downloading and replacing the file; there's no self-updater.
- It's unsigned, so expect one SmartScreen "More info → Run anyway" on first run.
- **Tests:** unit tests for the clipboard-format choice and the private-copy filter (against recorded format lists), the outbox and retry, the cache and cursor, and API client parsing. The clipboard listener and popup are checked by hand by Marc, from a checklist in `agent-windows/TESTING.md`.

## 8. The iOS Shortcuts

Shortcuts can't reasonably be generated as files, so `shortcuts/README.md` gives step-by-step build instructions and Marc builds them on the phone once. Both keep the server URL and token in a Text action at the top.

1. **Send to Junk Drawer**
   - Shows in the share sheet for images, files, text and URLs. With no input (run from Back Tap or the home screen), it takes **the clipboard**.
   - Images are converted to JPEG first (no HEIC on the server).
   - It posts with `Get Contents of URL` to `POST /api/device/items`: multipart for images and files, JSON for text. `client_key` is a UUID, made from the date plus a random number.
   - It ends with a "Sent to Junk Drawer" notification, or shows the server's error text.
2. **Copy latest from Junk Drawer:** `GET /api/device/items/latest`, then `/content`, onto the iPhone clipboard, with a notification. It goes on Back Tap (double) for the PC→iPhone direction without opening the PWA.

Each Shortcut is a device in Settings with its own token (or both share one "iPhone" device, which is simpler, and is the suggestion).

## 9. Mac (later)

The same device API, events and behaviour, as a Swift menu-bar app. `NSPasteboard` has no change notification, so it polls `changeCount` every ~0.5 s. It respects `org.nspasteboard.ConcealedType`/`TransientType`, the macOS conventions for password managers. Nothing in v1 should assume Windows on the server side.

## 10. Decided by Marc

- The name **Junk Drawer**, at `junkdrawer.marctew.co.uk`, with the repo `marctew/junkdrawer`.
- A native C#/WPF Windows agent (approach B), with a settings window: start at sign-in, minimise to tray, sounds on a chosen output device.
- Items from other devices wait in the popup and are never put on the PC clipboard automatically.
- iOS Shortcuts as well as the PWA.
- Private copies from password managers are skipped; browser copies are held 15 s and dropped if Bitwarden clears them (Marc mostly uses the extension).
- Storage: on the LXC's own disk (24 GB), in PBS backups, 10 GB soft cap.
- The Mac comes last and isn't a dealbreaker.

## 11. Claude's proposals (Marc may overrule)

- 30-day retention for unpinned items, pins kept for ever. 90 MB per item (Cloudflare's 100 MB body limit). 10 GB soft cap (Marc).
- Delete is immediate and hard; there's no soft delete.
- "Copy latest" skips items the iPhone sent itself.
- Duplicates bump to the top rather than repeating. Copying an item *back out* doesn't reorder anything.
- `Ctrl+Shift+V` for the hotkey. Toast notifications off, sound on.
- Plain text only (no rich text). Folders skipped.
- One item per file when several files are copied together.
- The agent's local cache makes the popup instant and usable offline.
- One "iPhone" device token shared by both Shortcuts.

## 12. Left to the builder

- The exact SQLite schema beyond section 6.1, indexes, and the cursor format.
- The SSE event payloads beyond the names given, and the reconnect timings.
- WPF structure (MVVM or not), library choices beyond NAudio and Microsoft.Data.Sqlite, and the exact popup sizes.
- Thumbnail sizes, sound files, and the icon (to `PWA-ICONS.md`; fuchsia, a drawer glyph).
- The port and the systemd unit details (to APP-STANDARD).

## 13. Still to settle when building

- The **LXC VMID and IP**: Marc makes the LXC (24 GB disk, no Docker needed) per the claude-ops new-container workflow.
- The **Pocket ID group**: asked at setup, per APP-STANDARD §14.
