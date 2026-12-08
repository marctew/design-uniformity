# Junk Drawer: Server, PWA and iOS Shortcuts Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Junk Drawer's server and PWA, live at `junkdrawer.marctew.co.uk`, plus build instructions for two iOS Shortcuts. This is the first plan of two: the Windows agent is Plan 2, built against the device API this plan ships.

**Architecture:**
- A Flask package `junkdrawer/` built to APP-STANDARD: a `create_app()` factory with one blueprint per module, gunicorn with one worker and 32 threads, systemd.
- Items are rows in SQLite. Their bytes are a content-addressed blob store in `/var/lib/junkdrawer/blobs/`.
- There are two front doors onto the same `items` service functions:
  - the browser pages, which use a session cookie and CSRF;
  - the device API under `/api/device/`, which uses `Authorization: Bearer jd_…` tokens.
- Live changes go through an in-process event hub, out as SSE to both.

**Tech Stack:** Python 3 (Debian/Ubuntu apt): `python3-flask`, `gunicorn`, `python3-pil` (WebP), `python3-authlib`, `python3-requests`, `python3-pytest`. Plain JS, no build step. Design Uniformity v1.30 (`uniform.css`, `accents.css`, `du_flask.py`, `du_auth.py`, partials).

**Spec:** `docs/superpowers/specs/2026-12-08-junk-drawer-design.md` (design-uniformity, branch `claude/inspiring-lovelace-4m8nhl`). Executors read it alongside this plan, together with `APP-STANDARD.md` §§1–14 and `DESIGN-SPEC.md` in the same repo.

## Global Constraints

- Repo `marctew/junkdrawer`, **private**. The app slug `junkdrawer` names the folder, the service, the env file, `/var/lib/junkdrawer/`, `/var/cache/junkdrawer/` and the cookie `junkdrawer_session`. The env prefix is `JUNKDRAWER_`.
- Gunicorn: `--workers 1 --threads 32`, with the APP-STANDARD §3 access-log format (doubled `%%` in the unit). Port **8796**.
- **Accent family `accent-fuchsia`** (Files and tools).
- **Limits:** a file item is at most **90 MB** (`90 * 1024 * 1024`), and text is at most **1 MB** UTF-8. Trimmed-empty text is refused.
- **Defaults:** retention **30 days** for unpinned items, measured by `last_seen_at`. Pinned items are never removed. The soft storage cap is **10 GB**.
- **De-duplication:** one live item per `sha256`. A match moves `last_seen_at` to now, and so does a repeat of a known `client_key`.
- **Delete is immediate and hard:** the row, then the blob and thumbnail. There's no `deleted_at`.
- **Device tokens:** `jd_` + `secrets.token_urlsafe(24)`, stored as sha256 with the last 4 characters as a hint, shown once. Bad tokens: 5 in 15 minutes from one address (`CF-Connecting-IP`, else `remote_addr`) means `429` for 15 minutes. A known token is never locked out.
- **Item content is never served inline:** `/content` always answers `Content-Disposition: attachment` and `X-Content-Type-Options: nosniff`. Only server-made thumbnails (WebP) and PNG conversions are inline images.
- **Caching** follows APP-STANDARD §12's `harden()`: `/static/` is `no-cache`, everything else is `private`/`no-store`, and nothing is ever `public`.
- **SSE:** a heartbeat comment every **25 s**, at most **8** concurrent streams (the 9th gets `503`), and `Last-Event-ID` resumes.
- **Errors** are `{"error": "<what to do>"}` with a 4xx status, written for Marc to read.
- **Login** is single-password (APP-STANDARD §4) with Pocket ID (§14, the single-password variant). The password is at least 10 characters (it's on the internet).

## Review Focus

1. **An uploaded `.html` or `.svg` opened from the list.** Marc expects a download, never a page that runs in the app's origin. Pinned in Task 5.
2. **The same photo sent twice at once** (a Shortcut retry while the first is still uploading). He expects one item, not an IntegrityError and not two rows. Pinned in Task 2.
3. **A filename from iOS or Windows with spaces, accents, emoji or `../`.** He expects it stored safely and downloaded under its own name. Pinned in Task 2 (storage) and Task 5 (`Content-Disposition` with `filename*`).
4. **The events stream through Cloudflare.** Events must arrive at once, not buffered. That needs `X-Accel-Buffering: no`, a `Cache-Control` of `no-cache` made `private`, and a heartbeat inside Cloudflare's 100 s idle cut. Pinned in Task 6.
5. **A 91 MB file or 1 MB + 1 byte of text.** He expects a clear `413` naming the limit. Werkzeug's bare HTML 413 is wrong for both the agent and the Shortcut. Pinned in Task 5.

---

## File Structure

```
junkdrawer/
  __init__.py      __version__ = "1.0.0"; create_app(config=None) -> Flask; start_workers(app); docstring lists every setting
  __main__.py      python3 -m junkdrawer: dev server; `make-password` subcommand prints a hash
  config.py        Config: every JUNKDRAWER_* setting from the environment
  web.py           security headers, harden() caching, CSP, ProxyFix, template filters, init_design
  db.py            connect(), migrate() from junkdrawer/migrations/*.sql, get_db() per request
  migrations/001_init.sql
  blobs.py         content-addressed store: put_stream/put_bytes, path_for, remove_if_unused
  items.py         the service: add_text, add_file, list_items, get, latest, pin, unpin, delete, sweep, usage
  images.py        probe(path) -> (w,h)|None, make_thumb(sha), png_for(sha)
  events.py        Hub: publish(kind, item, device_id), subscribe(last_id) -> iterator; stream_response()
  devices.py       devices table: create, verify_token, replace_token, remove, list; BadTokenLockout
  auth.py          password login/logout, session, CSRF, lockout, before_request gate, SSO wiring
  items_http.py    shared route bodies for api_device and pages (Task 7 refactor)
  api_device.py    /api/device/* blueprint
  pages.py         /, /settings, page APIs under /api/*
  settings_store.py  key/value settings table: get/set (retention_days, soft_cap_gb, pw_hash, sso_subs, …)
  health.py        /healthz
  templates/  base.html, login.html, index.html, settings.html, partials (copied from DU)
  static/     junkdrawer.css, junkdrawer.js, settings.js, manifest.json, icons, design/ (DU)
  du_flask.py, du_auth.py   copied by the design updater
wsgi.py
scripts/update.sh
deploy/junkdrawer.service, deploy/junkdrawer.env.example
shortcuts/README.md
tests/conftest.py, tests/test_*.py
README.md, CLAUDE.md, .gitignore
docs/design-junk-drawer.md   (the spec, moved here)
```

---

### Task 0: Repo, skeleton, `/healthz`, deploy files

**Files:**
- Create: everything under "File Structure" that's needed to boot: `junkdrawer/__init__.py`, `__main__.py`, `config.py`, `web.py`, `health.py`, `db.py`, `settings_store.py`, `migrations/001_init.sql` (settings table only for now), `wsgi.py`, `scripts/update.sh`, `deploy/*`, `.gitignore`, `README.md`, `CLAUDE.md`, `docs/design-junk-drawer.md`
- Copy in from design-uniformity v1.30: `static/design/*`, `du_flask.py`, `du_auth.py`, `templates/partials/*`, `templates/macros/*`
- Test: `tests/conftest.py`, `tests/test_health.py`

**Interfaces:**
- Produces:
  - `create_app(config: dict | None = None) -> Flask`. `config` overrides env, and tests pass `{"DATA_DIR": tmp, "CACHE_DIR": tmp2, "TESTING": True}`.
  - `app.config["DATA_DIR"]` and `["CACHE_DIR"]`.
  - `db.get_db() -> sqlite3.Connection`: per request, `row_factory=Row`, WAL, `foreign_keys=ON`.
  - `db.connect(data_dir) -> Connection`.
  - `settings_store.get(key, default=None)` and `settings_store.set(key, value)`, with JSON-encoded values.
  - `start_workers(app)`.
  - The fixtures `app`, `client` and `logged_in` (a client with a session) in `conftest.py`.

- [ ] **Step 1:** Create the private repo `marctew/junkdrawer` (`gh api user/repos -f name=junkdrawer -F private=true`, then `add_repo`). This was confirmed with Marc as part of approving the plan.
- [ ] **Step 2: Write the failing test** `tests/test_health.py::test_healthz_says_nothing_about_contents`: `GET /healthz` gives 200 and the JSON is exactly `{"ok": True, "busy": []}`. It has no login and carries `Cache-Control: no-store`.
- [ ] **Step 3:** Run `python3 -m pytest tests/test_health.py -v`. Expected: FAIL (no module).
- [ ] **Step 4:** Implement the skeleton.
  - `migrate()` applies `migrations/NNN_*.sql` in order and records them in `schema_version`.
  - `web.py` sets the secret key from `DATA_DIR/secret_key`, made on first run with mode 600.
  - It applies `ProxyFix(x_for=0, x_proto=1, x_host=1)` and installs `harden()` exactly as APP-STANDARD §12.
  - It calls `init_design(app, DATA_DIR/"design", version=__version__)`.
  - `deploy/junkdrawer.service` is the §3 unit with port 8796. `scripts/update.sh` is copied from the §6 behaviour (`--pull`, compile, `/healthz` busy check, `--force` and `--if-idle`, exit codes 0/1/2).
- [ ] **Step 5:** Run `python3 -m pytest -v`. Expected: PASS.
- [ ] **Step 6:** Commit with the message "Skeleton to APP-STANDARD: package, healthz, unit, update.sh".

### Task 1: Password login, CSRF and the gate

**Files:**
- Create: `junkdrawer/auth.py`, `templates/login.html`, `templates/base.html` (DU base, with the sidebar entries Drawer and Settings)
- Test: `tests/test_auth.py`, `tests/test_caching.py`

**Interfaces:**
- Consumes: `settings_store`, `create_app`.
- Produces:
  - `auth.login_required` is applied globally by `before_request`. The open endpoints are `auth.login`, `static`, `health.healthz`, every `api_device.*` endpoint, and `du_auth.OPEN_ENDPOINTS`.
  - `auth.csrf_ok() -> bool` and `auth.csrf_token()`, which is a Jinja global.
  - `auth.sign_in()` and `auth.current() -> dict | None`. The single user is `{"id": 1, "name": "Marc"}`.
  - `python3 -m junkdrawer set-password` sets `pw_hash` from a prompt.
  - First run with no `pw_hash` sends every page to `/setup`. It's home network only, so a request with `CF-Connecting-IP` or `CF-Ray` gets 403, as APP-STANDARD §9.

- [ ] **Step 1: Write the failing tests:**
  - `test_page_redirects_to_login`: `GET /` gives 302 to `/login?next=/`.
  - `test_api_answers_401_json`: `GET /api/items` gives 401 with `{"error": "Log in again."}`.
  - `test_wrong_password_five_times_locks_address`: a 6th try gives 429. A different `CF-Connecting-IP` isn't locked.
  - `test_post_without_csrf_refused`: 400, with the error "That form had expired, so nothing was changed. Try again."
  - `test_password_change_logs_out_other_sessions`: this uses a `gen` counter in settings.
  - `test_setup_refused_through_tunnel`.
  - `test_caching.py`, per §12: a JSON answer and a login redirect are `no-store`, a static file is `no-cache`, and nothing says `public`.
- [ ] **Step 2:** Run `python3 -m pytest tests/test_auth.py tests/test_caching.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement `auth.py`. The session holds `gen` and the CSRF token, and lives for 90 days with `SameSite=Lax`. The lockout is in memory, keyed by address and by the single username. A failed login sleeps 1 s.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit with the message "Single-password login, CSRF, lockout, setup".

### Task 2: Items, the blob store and de-duplication

**Files:**
- Create: `junkdrawer/blobs.py`, `junkdrawer/items.py`, and `migrations/002_items.sql` (creates `devices` with Task 4's columns, then `items`)
- Test: `tests/test_items.py`, `tests/test_blobs.py`

**Interfaces:**
- Produces:
  - `blobs.put_stream(data_dir, stream, limit: int) -> tuple[str, int]` returns `(sha256, size)`. It writes to a temp file, hashing as it goes, then renames to `blobs/<sha[:2]>/<sha>`. It raises `TooLarge` past `limit`.
  - `blobs.path_for(data_dir, sha) -> Path`, and `blobs.remove_if_unused(db, data_dir, sha)`.
  - `items.add_text(db, text: str, *, device_id: int | None, client_key: str | None, source_app: str | None) -> tuple[dict, bool]`. It returns `(item, created)`. `TextEmpty` and `TooLarge` are its errors.
  - `items.add_file(db, data_dir, stream, filename: str, mime: str, *, device_id, client_key, source_app) -> tuple[dict, bool]`. It sets `kind="image"` when Pillow can open the file (via `images.probe`, Task 3, stubbed to `None` until then), else `"file"`.
  - `items.list_items(db, *, kind=None, q=None, pinned=None, cursor=None, limit=200) -> tuple[list[dict], str | None]`. Pins come first (by `pinned_at` desc), then everything else by `last_seen_at` desc. The cursor is opaque base64 of `(pinned_flag, sort_ts, id)`.
  - `items.get(db, id) -> dict | None`.
  - `items.latest(db, *, exclude_device: int | None, kind: str | None) -> dict | None`, which skips pinned items.
  - `items.pin(db, id)`, `items.unpin(db, id)` and `items.delete(db, data_dir, cache_dir, id) -> bool`.
  - `items.sweep(db, data_dir, cache_dir, retention_days: int) -> int`.
  - `items.usage(db) -> int`, the total bytes.
  - `items.to_json(row) -> dict` gives exactly the keys `id, kind, text_preview, filename, mime, size, width, height, source, source_app, created_at, last_seen_at, pinned`. `text_preview` is the first 300 characters, and `source` is the device name or `"Browser"`.
- Schema (`002_items.sql`):
  - `items(id, kind, text, filename, mime, size, sha256 NOT NULL, width, height, source_device_id REFERENCES devices, source_app, client_key, created_at, last_seen_at, pinned_at)`, with `UNIQUE(sha256)`, a unique index on `client_key WHERE client_key IS NOT NULL`, and an index on `(pinned_at, last_seen_at)`.

- [ ] **Step 1: Write the failing tests:**
  - `test_add_text_then_same_text_bumps`: same id, `created == False`, and a later `last_seen_at`.
  - `test_whitespace_text_refused`.
  - `test_text_over_1mb_refused`: `1024*1024 + 1` bytes of UTF-8 raises `TooLarge`.
  - `test_same_client_key_twice_one_item`.
  - `test_concurrent_same_file_one_item`: two threads `add_file` identical bytes, giving exactly 1 row and both calls returning the same id. **This is Review Focus 2.** Catch `IntegrityError` and re-read.
  - `test_file_over_90mb_refused_and_no_blob_left`.
  - `test_filename_sanitised`: `"../../etc/passwd"` is stored as `"passwd"`, and `"Café 🍰.jpg"` is kept as is (Review Focus 3).
  - `test_pins_first_then_newest`.
  - `test_cursor_pages_without_gaps`: 450 items, limit 200, three pages, all ids seen once.
  - `test_delete_removes_row_blob_and_thumb`.
  - `test_sweep_spares_pinned_and_recent`.
  - `test_latest_excludes_calling_device_and_pins`.
  - `test_search_matches_text_and_filename`, case-insensitive.
- [ ] **Step 2:** Run `python3 -m pytest tests/test_items.py tests/test_blobs.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement. The text `sha256` is over UTF-8 bytes with the prefix `b"text:"`, so a text and a file with identical bytes don't collide. Filenames go through `os.path.basename` after normalising `\` to `/`, with control characters stripped and a 200-character cap. An empty result becomes `"file"`.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit with the message "Items service: content-addressed blobs, dedupe, pins, retention".

### Task 3: Thumbnails and PNG conversion

**Files:**
- Create: `junkdrawer/images.py`
- Modify: `junkdrawer/items.py`, so that `add_file` calls `images.probe` and `images.make_thumb`
- Test: `tests/test_images.py` (with fixtures `tests/data/photo.jpg`, `shot.png`, `fake.png` (text bytes) and `anim.gif`, generated by Pillow in conftest, with no binaries committed)

**Interfaces:**
- Produces:
  - `images.probe(path) -> tuple[int, int] | None` opens the file with Pillow's `verify()`. It returns `None` for non-images and SVG.
  - `images.make_thumb(data_dir, cache_dir, sha) -> Path | None` writes `cache_dir/thumbs/<sha>.webp`, 400 px on the long edge, with EXIF orientation applied (`ImageOps.exif_transpose`).
  - `images.png_for(data_dir, cache_dir, sha) -> Path` writes `cache_dir/png/<sha>.png`, made on first request and reused after.
  - Both regenerate when missing (the cache can be wiped).

- [ ] **Step 1: Write the failing tests:**
  - `test_jpeg_becomes_image_with_dimensions_and_thumb`.
  - `test_exif_rotated_photo_thumb_is_upright`.
  - `test_fake_png_is_file_not_image`.
  - `test_svg_is_file_not_image`.
  - `test_png_for_jpeg_is_png`.
  - `test_thumb_regenerated_after_cache_wipe`.
- [ ] **Step 2:** Run `python3 -m pytest tests/test_images.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement. Set `Image.MAX_IMAGE_PIXELS = 80_000_000`. Over that, the upload is treated as a `file`, with no thumbnail.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit with the message "Thumbnails and PNG conversion".

### Task 4: Devices and tokens

**Files:**
- Create: `junkdrawer/devices.py` (the table already exists from Task 2's migration)
- Test: `tests/test_devices.py`

**Interfaces:**
- Produces:
  - `devices.create(db, name: str, kind: str) -> tuple[dict, str]` returns `(device, token)`. `kind` is one of `"windows"`, `"iphone"` or `"other"`.
  - `devices.verify(db, token: str) -> dict | None`, which updates `last_used_at`.
  - `devices.replace_token(db, id) -> str`.
  - `devices.remove(db, id)` is soft: it sets `removed_at`, overwrites `token_hash`, and keeps the device's items.
  - `devices.list_current(db) -> list[dict]`.
  - `devices.Lockout` has `.blocked(addr) -> bool` and `.fail(addr)`. It allows 5 failures in 15 minutes, then blocks for 15 minutes.
  - `devices.client_addr(request) -> str`.
- Columns: `id, name, kind, token_hash UNIQUE, token_hint, created_at, last_used_at, removed_at`.

- [ ] **Step 1: Write the failing tests:**
  - `test_token_shape_and_only_hash_stored`: the token matches `^jd_[A-Za-z0-9_-]{32}$`, and the DB holds neither the raw token nor anything containing it.
  - `test_replace_kills_old_token_at_once`.
  - `test_removed_device_token_never_matches`.
  - `test_known_token_not_locked_out_while_address_blocked`.
  - `test_lockout_keyed_on_cf_connecting_ip`.
- [ ] **Step 2:** Run `python3 -m pytest tests/test_devices.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement. Compare hashes with `hmac.compare_digest` after the lookup by hash.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit with the message "Device tokens (APP-STANDARD 10)".

### Task 5: Device API

**Files:**
- Create: `junkdrawer/api_device.py`
- Test: `tests/test_api_device.py`

**Interfaces:**
- Consumes: `items.*`, `devices.verify`, `devices.Lockout`, `images.make_thumb` and `images.png_for`.
- Produces these routes, all requiring `Authorization: Bearer`:

| Route | Answers |
|---|---|
| `POST /api/device/items` | JSON `{"text", "client_key", "source_app"}`, or multipart `file` plus the same fields as form fields. Answers `201 {"item"}` when new, `200 {"item"}` for a duplicate. |
| `GET /api/device/items?after=&limit=&kind=&q=` | `{"items": [...], "next": cursor\|null}`; `limit` is at most 500. |
| `GET /api/device/items/latest?kind=` | `{"item"}`, or 404 `{"error": "Nothing new from your other devices yet."}` |
| `GET /api/device/items/<id>` | `{"item"}` plus the full `text` for text items. |
| `GET /api/device/items/<id>/content` | Text as `text/plain; charset=utf-8` or the file bytes. Always an attachment, with `filename*=UTF-8''…`. |
| `GET /api/device/items/<id>/thumb` | WebP, `private, max-age=86400`. 404 for non-images. |
| `GET /api/device/items/<id>/png` | PNG, inline, `private, max-age=86400`. |
| `POST /api/device/items/<id>/pin` and `/unpin` | `{"item"}` |
| `DELETE /api/device/items/<id>` | `{"ok": true}` |
| `GET /api/device/agent` | `{"version": "x.y.z", "url": "/download/agent"}`, or `{"version": null}` when no exe is present (Task 8 serves the file). |

- Errors (exact text):
  - 401: `"That device token isn't known. Copy it again from Settings in Junk Drawer."`
  - 413 file: `"That's over Junk Drawer's 90 MB limit."`
  - 413 text: `"That text is over Junk Drawer's 1 MB limit."`
  - 400 empty text: `"There's nothing to save: the text is empty."`
  - 404: `"That item has gone (deleted or tidied away)."`
- Every publishing route calls `events.hub.publish(...)` from Task 6. Until Task 6 exists, `events.py` holds a stub `hub` object whose `publish(kind: str, item: dict | None, device_id: int | None, item_id: int) -> int` does nothing.

- [ ] **Step 1: Write the failing tests:**
  - `test_no_token_401_with_text`.
  - `test_post_text_201_then_200_duplicate`.
  - `test_multipart_photo_becomes_image_item`.
  - `test_html_upload_served_as_attachment_nosniff` (Review Focus 1): upload `x.html` containing `<script>`. `/content` has `Content-Disposition` starting `attachment` and `X-Content-Type-Options: nosniff`, and no route serves it as `text/html` inline.
  - `test_unicode_filename_content_disposition` (`filename*=UTF-8''Caf%C3%A9%20%F0%9F%8D%B0.jpg`).
  - `test_91mb_upload_413_json` (Review Focus 5): use a streamed body. Set `MAX_CONTENT_LENGTH = 90 MB + 64 KB` for the multipart overhead, and register a JSON `errorhandler(413)` for `/api/` paths.
  - `test_text_over_1mb_413_json`.
  - `test_latest_skips_own_items`.
  - `test_pin_unpin_delete_roundtrip`.
  - `test_thumb_private_cache`.
  - `test_device_routes_need_no_csrf_or_session`.
- [ ] **Step 2:** Run `python3 -m pytest tests/test_api_device.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement. The device lookup runs in a `before_request` on the blueprint and puts the device in `g.device`.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit with the message "Device API".

### Task 6: Event hub and SSE

**Files:**
- Create: `junkdrawer/events.py`, replacing the stub
- Modify: `api_device.py` (`GET /api/device/events`) and `pages.py`/`auth` (`GET /api/events`, session-authenticated)
- Test: `tests/test_events.py`

**Interfaces:**
- Produces:
  - `events.hub = Hub(max_streams=8, keep=500)`.
  - `Hub.publish(kind, item, device_id, item_id) -> int` returns the event id. `kind` is one of `item.created`, `item.updated` or `item.deleted`. Events are kept in a ring buffer of 500.
  - `Hub.stream(last_event_id: int | None, heartbeat_s=25) -> Iterator[str]` raises `TooManyStreams`.
  - `events.response(last_event_id) -> Response`.
  - The wire format: `id: <n>\nevent: <kind>\ndata: {"item": {...}|null, "item_id": n, "device_id": n|null}\n\n`. The heartbeat is `: ping\n\n`.
  - If `Last-Event-ID` is older than the ring holds, the stream sends `event: resync` and the client refetches the list.
  - A `pin`, an `unpin` or a duplicate bump publishes `item.updated`.

- [ ] **Step 1: Write the failing tests:**
  - `test_publish_reaches_subscriber`.
  - `test_last_event_id_replays_missed`.
  - `test_too_old_last_event_id_sends_resync`.
  - `test_ninth_stream_503`.
  - `test_heartbeat_sent` (with `heartbeat_s=0.05`).
  - `test_sse_headers` (Review Focus 4): `Content-Type: text/event-stream`, `X-Accel-Buffering: no`, and a `Cache-Control` containing both `no-cache` and `private` after `harden()`.
  - `test_stream_slot_released_on_disconnect` (close the generator, then a new stream is allowed).
- [ ] **Step 2:** Run `python3 -m pytest tests/test_events.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement with a `threading.Condition`. Each stream holds one gunicorn thread, and a slot is released in `finally`.
- [ ] **Step 4:** Run `python3 -m pytest -v`. Expected: all PASS.
- [ ] **Step 5:** Commit with the message "Live events over SSE".

### Task 7: The drawer page (PWA main screen)

**Files:**
- Create: `junkdrawer/pages.py`, `templates/index.html`, `static/junkdrawer.css` and `static/junkdrawer.js`
- Test: `tests/test_pages.py`

**Interfaces:**
- Consumes: `items.*`, `events`, `auth.csrf_ok`.
- Produces page APIs, all with session and CSRF on writes and the same JSON shapes as the device API:
  - `GET /api/items`, `POST /api/items` (text JSON or multipart), `GET /api/items/<id>`, `/api/items/<id>/content`, `/thumb` and `/png`, `POST /api/items/<id>/pin` and `/unpin`, `DELETE /api/items/<id>`, and `GET /api/events`.
  - Items added here have `source_device_id = NULL`, which shows as "Browser".
  - Shared handlers: `api_device` and `pages` both call one set of view helpers in `items_http.py`. Create that file here and refactor Task 5 onto it, so each route body is written once.
- The UI, as spec 6.3:
  - The add bar has **Paste**, **Add photo** and **File**.
    - **Paste** uses `navigator.clipboard.read()` in the click handler. It takes `image/png` (or the first `image/*`) first, then `text/plain`.
    - **Add photo** is `<input type=file accept="image/*" multiple>`.
    - **File** is a plain file input.
    - On desktop, there's a drop zone on the whole page and paste with Ctrl+V on the page.
  - The filter chips are All, Pinned, Images, Text and Files. Search is debounced at 250 ms.
  - The groups are Pinned, Today, Yesterday, This week and Older.
  - Each row has the thumbnail or icon, the snippet or filename, and the `source` · `source_app` · relative time. Then come the copy, pin and delete buttons; delete uses DU's `confirm.js` popover.
  - **Copy:**
    - Text uses `navigator.clipboard.writeText`, after fetching the full text with `GET /api/items/<id>`.
    - An image uses `navigator.clipboard.write([new ClipboardItem({"image/png": fetch(png).then(r => r.blob())})])`, with the promise created synchronously inside the click.
    - A file is a download link, plus a **Share** button when `navigator.canShare({files})` is true.
    - Every copy shows a toast: "Copied".
  - Live updates come from `EventSource('/api/events')`: prepend, update and remove rows, and refetch on `resync`.
  - Uploads show a progress toast and give a clear error toast with the server's `error` text.

- [ ] **Step 1: Write the failing tests:**
  - `test_index_renders_signed_in` (`accent-fuchsia` is on `<html>`, and the static links carry `?v=`).
  - `test_page_api_needs_csrf_for_post`.
  - `test_browser_upload_source_is_browser`.
  - `test_index_has_no_inline_script`, because the CSP `script-src 'self'` forbids it.
- [ ] **Step 2:** Run `python3 -m pytest tests/test_pages.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement the routes, template, CSS and JS. Put the CSP in `web.py`: `default-src 'self'; img-src 'self' blob: data:; script-src 'self'; style-src 'self'; connect-src 'self'; form-action 'self' <du_auth.form_action_source("JUNKDRAWER", app.config)>; frame-ancestors 'none'`.
- [ ] **Step 4:** Run `python3 -m pytest -v`. Expected: PASS.
- [ ] **Step 5:** Manual check: run the dev server, then use Playwright (Chromium) at 390×844. Log in, paste text via the page's paste handler, upload `photo.jpg`, see the thumbnail, pin it (it moves to Pinned), and delete it. Take a screenshot for Marc.
- [ ] **Step 6:** Commit with the message "Drawer page: add, copy, pin, delete, live".

### Task 8: Settings, the retention worker and agent download

**Files:**
- Create: `templates/settings.html` and `static/settings.js`
- Modify: `pages.py` (settings routes), `__init__.py` (`start_workers`) and `api_device.py` (`/download/agent`)
- Test: `tests/test_settings.py`

**Interfaces:**
- Consumes: `devices.*`, `items.sweep`, `items.usage` and `settings_store`.
- Produces:
  - `POST /settings/devices` (name, kind) renders a page that shows the token **once**, with setup steps per kind:
    - **windows:** the server URL and token, plus "Download Windows agent" when present.
    - **iphone:** the URL, the token and a link to `shortcuts/README.md` on GitHub.
  - `POST /settings/devices/<id>/token` (replace) and `POST /settings/devices/<id>/remove`.
  - `POST /settings/keeping` (`retention_days` 1–365, `soft_cap_gb` 1–100).
  - A storage usage line, with a **banner on every page** when usage is over the soft cap: "Junk Drawer is using N GB, over its M GB limit. Unpin or delete things, or raise the limit in Settings."
  - The password card, then `sso_card.html` (Task 9), then the DU design card, then `/about`.
  - `start_workers(app)` starts a daemon thread that runs `items.sweep` at 03:30 local time daily and once at start, with `busy` flag `"sweep"` exposed through `/healthz`.
  - `GET /download/agent` serves `DATA_DIR/agent/JunkDrawer.exe` as an attachment (signed-in session or device token). `DATA_DIR/agent/version.txt` holds the version.

- [ ] **Step 1: Write the failing tests:**
  - `test_new_device_token_shown_once`: the token is in the response and absent from a reload of `/settings`, which shows only the hint.
  - `test_retention_setting_validated`.
  - `test_over_cap_banner_shows`.
  - `test_sweep_worker_marks_busy_in_healthz`.
  - `test_agent_endpoint_null_when_no_exe`.
- [ ] **Step 2:** Run `python3 -m pytest tests/test_settings.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `python3 -m pytest -v`. Expected: PASS.
- [ ] **Step 5:** Commit with the message "Settings: devices, keeping, usage, nightly sweep, agent download".

### Task 9: Pocket ID, the single-password variant

**Files:**
- Modify: `junkdrawer/auth.py`, `templates/login.html` and `templates/settings.html`
- Modify in design-uniformity (the same branch as the spec): `APP-STANDARD.md` §14, "Single-password apps", replacing "None is built yet…" with the rules settled here
- Test: `tests/test_sso.py`, using a stubbed `du_auth._SSO` as HomeForm's `tests/test_sso.py` does

**Interfaces:**
- Consumes: `du_auth.init_sso`, `end_session_url`, `came_via_sso`, `form_action_source` and `OPEN_ENDPOINTS`.
- Produces:
  - `init_sso(app, prefix="JUNKDRAWER", app_name="Junk Drawer", ...)`, where:
    - `find(sub)` returns the single user if `sub` is in `settings_store.get("sso_subs", [])`, else `None`;
    - `link(person, sub)` appends the `sub` (refusing a duplicate);
    - `sign_in` and `current` come from Task 1.
  - **The password always stays** (there's no `password_off`), as §14 says for single-password apps.
  - `Unlink` removes the `sub`, and the "sso_urls" wiring is per `sso_card.html`.

- [ ] **Step 1: Write the failing tests:**
  - `test_login_page_shows_sso_button_when_configured`.
  - `test_unlinked_sub_gets_no_session`.
  - `test_linked_sub_signs_in`.
  - `test_password_still_works_after_link`.
  - `test_csp_form_action_includes_pocket_id`.
  - `test_sign_out_goes_to_end_session`.
- [ ] **Step 2:** Run `python3 -m pytest tests/test_sso.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement. Then write the §14 single-password paragraph:
  - subjects are kept in the `sso_subs` JSON list;
  - anyone listed signs in as the app's one user;
  - linking happens from Settings while signed in;
  - the password can't be turned off;
  - unlinking removes the subject.

  Commit that to design-uniformity separately.
- [ ] **Step 4:** Run `python3 -m pytest -v`. Expected: PASS.
- [ ] **Step 5:** Commit with the message "Sign in with Pocket ID (single-password variant)".

### Task 10: PWA manifest and icons

**Files:**
- Create: `static/manifest.json` and `static/icons/*` (to `PWA-ICONS.md`: a drawer glyph on the fuchsia gradient)
- Modify: `templates/base.html` (head tags per PWA-ICONS §3)
- Test: `tests/test_pages.py::test_manifest_and_icons_linked`

- [ ] **Step 1: Write the failing test.** The page links `manifest.json` and `apple-touch-icon` with `?v=`. The manifest has `"display": "standalone"`, `"name": "Junk Drawer"`, `"start_url": "/"` and `"background_color": "#090b11"`, and every icon file it names exists.
- [ ] **Step 2:** Run it. Expected: FAIL.
- [ ] **Step 3:** Make the icons with the PWA-ICONS recipe (Pillow script in `tools/make_icons.py`) and add the tags.
- [ ] **Step 4:** Run `python3 -m pytest -v`. Expected: PASS.
- [ ] **Step 5:** Commit with the message "PWA manifest and icons".

### Task 11: The iOS Shortcuts recipe

**Files:**
- Create: `shortcuts/README.md`
- Test: `tests/test_shortcut_contract.py`, which drives the exact requests the recipe makes

**Interfaces:**
- Consumes: the device API (Task 5).
- Produces two written recipes, action by action, as they appear in the Shortcuts app:
  1. **Send to Junk Drawer.**
     - Its share-sheet input types are Images, Files, Text and URLs. If there's no input, it gets the clipboard.
     - The **Text** actions hold `URL` (`https://junkdrawer.marctew.co.uk`) and `Token`.
     - An **If** checks whether the input is an image. If it is, it runs **Convert Image** to JPEG at quality 0.9, then **Get Contents of URL**: POST `<URL>/api/device/items`, header `Authorization: Bearer <Token>`, a Form request body with `file` (the image) and `client_key` (**Current Date**, formatted as ISO 8601, plus a **Random Number**).
     - Otherwise, for a file, it sends the same request with the file.
     - Otherwise it sends JSON with `text`.
     - Then **Get Dictionary Value** `error`. If there's an error, it shows it; otherwise it shows the notification "Sent to Junk Drawer".
  2. **Copy latest from Junk Drawer.**
     - It sends a GET to `<URL>/api/device/items/latest` with the header.
     - If the item's `kind` is text, it GETs `<URL>/api/device/items/<id>/content` and runs **Copy to Clipboard**. If it's an image, it GETs `<URL>/api/device/items/<id>/png`, then copies to the clipboard. Otherwise it saves the file to Files.
     - It ends with a notification.
  - Setup: in Settings, add a device "iPhone" (kind `iphone`), paste the token into both Shortcuts, then go to **Settings → Accessibility → Touch → Back Tap → Double Tap → Copy latest**.

- [ ] **Step 1: Write the failing tests** in `test_shortcut_contract.py`:
  - `test_shortcut_form_upload_with_iso_client_key` (a multipart body exactly as Shortcuts sends it: field names, `client_key` like `2026-12-08T14:03:11Z-48213`);
  - `test_shortcut_json_text`;
  - `test_latest_then_png_for_image`.
- [ ] **Step 2:** Run them. They should PASS against Tasks 5 and 6; if one fails, the API is wrong, so fix it there.
- [ ] **Step 3:** Write `shortcuts/README.md`.
- [ ] **Step 4:** Commit with the message "iOS Shortcuts recipe".

### Task 12: Deploy to the LXC and go live

This task is mostly operations, run with Marc using the claude-ops tools and the workflow in its server instructions.

- [ ] **Step 1:** Ask Marc to create the LXC (Ubuntu, a **24 GB** disk, 1 vCPU, 1 GB RAM, unprivileged, no Docker), leave it **stopped**, and give its VMID.
- [ ] **Step 2:** Run `ipam_assign_static(vmid)` and show Marc the plan. Confirm, then ask Marc to start it. Re-check the IP, then ask Marc to pair it with full sudo.
- [ ] **Step 3:** Run the safe-upgrade command via `ssh_exec_background`, then `apt-get install -y python3-flask gunicorn python3-pil python3-authlib python3-requests python3-pytest git`.
- [ ] **Step 4:** Create a deploy key for `marctew/junkdrawer` (Marc adds it on GitHub). Clone to `/opt/junkdrawer`, run `python3 -m pytest -q` there, and expect all to pass.
- [ ] **Step 5:** Write `/etc/junkdrawer.env` (mode 600; SSO lines commented). Install the unit, then `systemctl enable --now junkdrawer`. Check `/healthz` on `http://<ip>:8796`.
- [ ] **Step 6:** Ask Marc to run `python3 -m junkdrawer set-password` on the LXC, or open `/setup` from home.
- [ ] **Step 7:** Set up the design updater with `/etc/design-uniformity/junkdrawer.toml` per APP-STANDARD §7, including the `du_auth.py` and partials lines. Press **Check now** on the card.
- [ ] **Step 8:** Set up the tunnel:
  - Add `junkdrawer.marctew.co.uk` to the HomeServer tunnel.
  - Add the per-app **Cache Rule** (`respect_origin`).
  - Add the host to the shared **no-edge-cache** rule.
  - Add a **Configuration Rule** with `bic: false` for `starts_with(http.request.uri.path, "/api/device/")`. That rule is needed because the agent and Shortcut aren't browsers.

  Check from outside:
  - `curl -sI …/static/junkdrawer.css` shows `no-cache`;
  - a cookie-less `/api/items` is not `HIT`;
  - a POST to `/api/device/items` with a bad token gets the app's 401 JSON, not Cloudflare's 1010;
  - SSE through the tunnel delivers an event within 2 s.
- [ ] **Step 9:** Set up Pocket ID. **Ask Marc which group** (suggest `homelab`, since only Marc uses it). Run `pocketid-app app junkdrawer --name "Junk Drawer" --group <it> --public https://junkdrawer.marctew.co.uk --lan http://<ip>:8796 --member marctew --prefix JUNKDRAWER`, show the plan, then add `--apply`. Do the sealed secret handover (`pocketid_inbox.py start` / `seal` / `install`), then restart.
- [ ] **Step 10:** Add a backup with `pve_backup_add` for the VMID in the normal app tier. Plan it, confirm it, and set the boot stage in Control Panel (`normal`).
- [ ] **Step 11:** Update the docs in design-uniformity:
  - add a row to `COMPLIANCE.md`;
  - add a row to the `APP-STANDARD.md` §8 table ("Junk Drawer, built to the standard 2026-12-xx (v1.0.0) on LXC N: …");
  - add the `/api/device/` BIC rule to the §13 checklist as an example.

  Commit to the branch.
- [ ] **Step 12:** Marc's acceptance check:
  - On the iPhone off Wi-Fi: Add to Home Screen, sign in with Pocket ID, add a photo, and see it on the PC's browser within a few seconds.
  - Copy text in the PC browser's drawer page, then copy it from the iPhone.
  - Run the Send Shortcut from the Photos share sheet, then use Back Tap "Copy latest".
  - Pin something, then delete something.

---

**Plan 2 (Windows agent)** is written after this one ships. It builds on Task 5's device API and Task 6's events exactly as specified above.
