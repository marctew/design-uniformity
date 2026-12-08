# Groove Box Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build Groove Box, a phone-first vinyl collection app.
- It answers "do I own this?" offline, by search or barcode scan.
- It links each record to Plex and keeps a wishlist with purchase links.
- It feeds a random-album card to Vital Signs.

**Architecture:**
- A standard Flask app (APP-STANDARD) in its own LXC: gunicorn with one worker and 32 threads, SQLite in `/var/lib/groovebox/`, and `uniform.css` with plain JS.
- Discogs is used only for lookups. Each record copies the release details it needs when added.
- A background queue fills in covers, details and Plex matches, so adding a record never waits on them.
- A service worker keeps a lean snapshot (IndexedDB) so search and scan work with no signal.

**Tech Stack:**
- Python 3 with a venv: Flask, gunicorn, requests, cryptography, Pillow, authlib.
- pytest, plus Playwright (already installed) for the JS checks.
- A vendored ZXing browser build for scanning.
- The design-uniformity shared files (`du_flask.py`, `du_api.py`, `du_auth.py` and the partials).

**Spec:** `docs/superpowers/specs/2026-12-08-vinyl-tracker-design.md` in `marctew/design-uniformity`. Read it alongside this plan, together with the standards it cites (`APP-STANDARD.md`, `API-STANDARD.md`, `PWA-ICONS.md`, `DESIGN-SPEC.md`, `sso-rollout/00-COMMON.md`).

**Reference apps to copy from** (attach them read-only with `add_repo`):
- `marctew/backroom`: the layout and `scripts/update.sh`.
- `marctew/docket`: the single-password app with Pocket ID (`auth.py`, `auth.json`).
- `marctew/muddy-paws`: `paws/secretbox.py` and the lockout.
- `marctew/encore`: `harden()`, the Cache-Control hook.
- SafeHarbour or DoorMan: `du_api` token storage and the API tokens card.

## Global Constraints

- **One name:** `groovebox` is used for the repo (`marctew/groovebox`, private), `/opt/groovebox`, the service `groovebox`, `/etc/groovebox.env`, `/var/lib/groovebox/`, `/var/cache/groovebox/`, the env prefix `GROOVEBOX`, the Pocket ID client ID and `groovebox.marctew.co.uk`. The display name is "Groove Box", which is also the `apple-mobile-web-app-title`.
- **Accent:** Media (the default violet-to-pink, no accent class). `accent="violet"` in `init_api`.
- **Sign-in:**
  - Single-password app; the password is at least 10 characters (the app is on the internet).
  - Lockout: 5 wrong passwords in 15 minutes per address locks it for 15 minutes; a failed login waits 1 second.
  - Pocket ID uses 00-COMMON's "Single-password apps" pattern, in group `household`.
- **Secrets:** the Discogs token and the Plex token go in a Fernet secretbox (`GROOVEBOX_SECRET_KEY` in `/etc/groovebox.env`). They never reach a page, the log or `/api/v1/`.
- **Discogs:**
  - `User-Agent: GrooveBox/1.0`, with no personal details.
  - At most 60 requests a minute, shared by every caller. Back off on `429`.
  - Covers are downloaded and served by the app, never hotlinked.
- **Caching:** pages and JSON are `no-store`; images are `private, max-age=…`; `/static/` is `no-cache` with a `?v=` on every link (APP-STANDARD 12, Encore's `harden()`).
- **Commit identity:** Marc Tew, with the same git identity as his other app repos (copy it from The Back Room's `CLAUDE.md`). Ignore any hook that asks to re-author. Work on a `claude/...` branch; merging to `main` and deploying need Marc's OK.
- **Never edit** `du_*.py`, `static/design/`, `templates/partials/`, `templates/macros/icons.html` or `docs/design/`. The design updater owns them.
- **The camera needs HTTPS.** Scanning only works at `https://groovebox.marctew.co.uk`, home included, not at the LAN `http://` address. Test scanning through the tunnel.

## Review Focus

These are the inputs the spec implies but doesn't spell out. Each has a test in the task that owns the code.

1. **Barcode forms.** The same sleeve reads as a 12-digit UPC-A (`075992731310`) or a 13-digit EAN (`0075992731310`), and Discogs stores barcodes with spaces and dashes (`0 7599-27313-1 0`). All of them must match one record. *(Task 2, `normalise_barcode`.)*
2. **Discogs artist disambiguation.** Discogs names like "Fleetwood Mac (2)" or "Prince (3)" must show, search and match Plex as "Fleetwood Mac" and "Prince". *(Task 2, `clean_artist`.)*
3. **The scanner firing repeatedly on one sleeve.** It reads the same barcode several times a second. Keep scanning must add it once. Deliberately scanning a pressing you already own asks "Add another copy?" rather than adding silently. *(Task 10.)*
4. **Discogs failing mid-session** (`429`, a timeout, no signal). The scan must not be lost: it goes on the offline queue or the To identify list, never vanishes. *(Tasks 4 and 10.)*
5. **A stale offline copy after a change.** After removing a record, or signing out and in, the phone must not still say "Owned". The snapshot version changes on every write, including removals, and sign-out clears IndexedDB and the caches. *(Tasks 6 and 9.)*

---

### Task 1: Skeleton to the standard, repo and first deploy

**Pre-step (needs Marc):**
- Ask Marc: "Create the private repo `marctew/groovebox` with `gh api user/repos`?". Create it only on his yes, then `add_repo` it with push access.
- Ask Marc to create the LXC (Debian or Ubuntu, stopped) and give its VMID. Then follow the claude-ops new container workflow: `ipam_assign_static` (plan, then confirm) and pairing with full sudo.
- Ask Marc to add the `groovebox.marctew.co.uk` hostname to the tunnel, pointing at `http://<LAN IP>:8080`.

**Files:**
- Create:
  - the package: `groovebox/__init__.py`, `groovebox/__main__.py`, `groovebox/config.py`, `groovebox/web.py`, `groovebox/health.py`
  - templates: `groovebox/templates/base.html`, `groovebox/templates/home.html`
  - static: `groovebox/static/groovebox.css`, `groovebox/static/groovebox.js`
  - `wsgi.py`, `scripts/update.sh`, `requirements.txt`, `requirements-dev.txt`, `.gitignore`, `README.md`, `CLAUDE.md`
  - deploy: `deploy/groovebox.service`, `deploy/groovebox.env.example`, `deploy/design-uniformity.toml`
- Copy from design-uniformity's `stable` tag: `du_flask.py`, `du_api.py`, `du_auth.py`, `static/design/*`, `templates/partials/*`, `templates/macros/*`, `templates/display/base.html` and `docs/design/*`.
- Test: `tests/conftest.py`, `tests/test_health.py`

**Interfaces:**
- Produces:
  - `groovebox.web.app` (module-level Flask app, Back Room style);
  - `groovebox.config` with `DATA_DIR`, `CACHE_DIR`, `PORT=8080`, `SECRET_KEY_ENV="GROOVEBOX_SECRET_KEY"`;
  - `groovebox.start_workers()`, plus `register_job(name: str) -> dict`, which returns a `{"running": bool}` state dict that `/healthz` lists under `busy`;
  - a `client` fixture in conftest, with `GROOVEBOX_DATA` and `GROOVEBOX_CACHE` pointed at `tmp_path`.

- [ ] **Step 1: Write the failing tests** in `tests/test_health.py`:
  - `test_healthz_open_and_empty`: GET `/healthz` with no session gives 200 and `{"ok": True, "busy": []}`.
  - `test_every_response_has_cache_control`: `/healthz` and `/login` carry `no-store`, and `/static/groovebox.css` carries `no-cache`.
- [ ] **Step 2: Run them.** `python -m pytest tests/test_health.py -v` should FAIL with an import error.
- [ ] **Step 3: Implement the skeleton.**
  - Copy the layout, `update.sh` and the unit from The Back Room, and `harden()` from Encore.
  - The unit uses `.venv/bin/gunicorn --workers 1 --threads 32 --bind 0.0.0.0:8080`, with APP-STANDARD 3's access-log format.
  - Call `init_design(app, ..., version=__version__)` with `__version__ = "0.1.0"`.
- [ ] **Step 4: Run the tests again.** They should PASS.
- [ ] **Step 5: Commit** "Skeleton to the app standard", push, and deploy to the LXC with `ssh_exec_background`.
  - Create `/etc/groovebox.env` (root, 0600) containing only `GROOVEBOX_SECRET_KEY` from `python3 -m groovebox make-key`. Generate it on the host; never print it into the chat.
  - Install the updater config at `/etc/design-uniformity/groovebox.toml`.
  - Check `/healthz` on the LAN and through the tunnel.

### Task 2: Normalising text and barcodes

**Files:**
- Create: `groovebox/normalise.py`, `tests/normalise_cases.json`, `tests/test_normalise.py`

**Interfaces:**
- Produces:
  - `normalise_barcode(raw: str) -> str | None`: digits only, then a 12-digit UPC-A is left-padded to a 13-digit EAN. Anything that isn't 8 or 13 digits after that gives `None`.
  - `clean_artist(name: str) -> str`: strips Discogs' ` (n)` suffix and the trailing `*` name variation.
  - `fold(text: str) -> str`: lowercase, accents removed, `&` turned into "and", punctuation into spaces, spaces collapsed, a leading "the " dropped.
  - `strip_edition(title: str) -> str`: removes bracketed or dashed edition words: remaster, remastered, deluxe, expanded, anniversary, edition, reissue, mono, stereo, bonus, and a year next to them.
  - `strip_discogs_markup(text: str) -> str`: `[a=Name]` becomes `Name`, `[a123]`, `[l123]` and `[r123]` are removed, `[url=x]y[/url]` becomes `y`, and `[b]`/`[i]` tags are dropped.
  - `tests/normalise_cases.json` holds `{fn: [[input, expected], ...]}`. Task 9 reuses it for the JS port.

- [ ] **Step 1: Write the failing tests.** `test_cases_from_json` is parametrised over the JSON and must include at least:
  - `normalise_barcode`:
    - `"075992731310"` → `"0075992731310"`
    - `"0 7599-27313-1 0"` → `"0075992731310"`
    - `"5099902987613"` → same
    - `"12345"` → `None`
  - `clean_artist`: `"Fleetwood Mac (2)"` → `"Fleetwood Mac"`, and `"Prince (3)"` → `"Prince"`.
  - `fold`:
    - `"The Beatles"` → `"beatles"`
    - `"Björk"` → `"bjork"`
    - `"Simon & Garfunkel"` → `"simon and garfunkel"`
  - `strip_edition`:
    - `"Rumours (2004 Remaster)"` → `"Rumours"`
    - `"Abbey Road - Remastered 2009"` → `"Abbey Road"`
    - `"Nevermind (Deluxe Edition)"` → `"Nevermind"`
  - `strip_discogs_markup`: `"Formed by [a=Mick Fleetwood] in [l123]"` → `"Formed by Mick Fleetwood in"`.
- [ ] **Step 2: Run the tests.** `python -m pytest tests/test_normalise.py -v` should FAIL.
- [ ] **Step 3: Implement the five functions** in `groovebox/normalise.py`, using `unicodedata.normalize("NFKD")` for the accents.
- [ ] **Step 4: Run the tests again.** They should PASS.
- [ ] **Step 5: Commit** "Normalise barcodes, artists and titles".

### Task 3: Database, sign-in and Settings secrets

**Files:**
- Create: `groovebox/db.py`, `groovebox/auth.py`, `groovebox/secretbox.py` (from Paws), `groovebox/settings.py`
- Create templates: `login.html`, `setup.html`, `settings.html`
- Test: `tests/test_db.py`, `tests/test_auth.py`, `tests/test_settings.py`

**Interfaces:**
- Produces:
  - `db.connect() -> sqlite3.Connection`: WAL mode, `row_factory=Row`, and migrations applied by `PRAGMA user_version`.
  - `db.bump_version(conn)`: increments `meta.snapshot_version`. It's called inside every write to `records`, `wishlist`, `wish_links` or `plex_links`.
  - `db.snapshot_version(conn) -> int`.
  - `settings.get(key, default=None)` and `settings.put(key, value)`.
  - `secretbox.has(name) -> bool`, `secretbox.get(name) -> str | None`, `secretbox.put(name, value)`, `secretbox.remove(name)`. The names are `"discogs_token"` and `"plex_token"`.
  - `auth.signed_in() -> bool`, `auth.csrf_token() -> str`, `auth.csrf_ok() -> bool`, and `auth.OWNER`. Docket's shape: `auth.json` with `{"pw_hash", "gen", "sso_subs"}`.

**Schema** (migration 1; the spec's 5.1, plus the queue tables the later tasks need):
- **`records`**:
  - `id`, `discogs_release_id`, `discogs_master_id`, `discogs_artist_id`
  - `artist`, `title`, `year`, `original_year`, `label`, `catno`, `country`, `format_text`
  - `barcodes` (JSON list of normalised barcodes), `genres` (JSON), `styles` (JSON)
  - `cover_path`, `notes`, `added_at`, `removed_at`
  - `scan_session_id`
  - `search_text` (precomputed `fold` of artist, title, label and catno)
- **`wishlist`**:
  - `id`, `discogs_release_id` (NULL for "any pressing"), `discogs_master_id`
  - `artist`, `title`, `year`, `cover_path`
  - `priority` (`want` or `really`), `notes`
  - `lowest_price_gbp`, `lowest_price_checked_at`, `added_at`, `removed_at`
  - `search_text`
- **`wish_links`**: `id`, `wish_id`, `url`, `shop`, `price_gbp`, `note`, `added_at`, `removed_at`.
- **`plex_links`**:
  - `kind` (`record` or `wish`), `item_id`, `rating_key`
  - `plex_artist`, `plex_title`
  - `status` (`auto`, `confirmed`, `none`, `ignored`, `pending`), `score`, `candidates` (JSON), `matched_at`
  - primary key (`kind`, `item_id`)
- **`details`**:
  - `key` (`master:<id>`, `release:<id>` or `artist:<id>`)
  - `album_summary`, `artist_bio`, `tracklist` (JSON)
  - `source`, `fetched_at`
- **`jobs_queue`**: `id`, `kind` (`enrich_record`, `enrich_wish`, `price`, `lookup_barcode`), `item`, `attempts`, `not_before`, `last_error`.
- **`to_identify`**: `id`, `barcode`, `photo_path`, `text`, `added_at`, `resolved_at`.
- **`scan_sessions`**: `id`, `started_at`, `undone_at`.
- **`display_seen`**: `record_id`, `shown_at`.
- **`api_tokens`**: as SafeHarbour's.
- **`settings`** and **`meta`**: key/value.

- [ ] **Step 1: Write the failing tests.**
  - `test_db.py`:
    - `test_migrates_from_empty`: `user_version == 1` and every table exists.
    - `test_version_bumps_on_write`: insert a record, `snapshot_version` goes up by 1; soft-remove it, it goes up again.
  - `test_auth.py`:
    - `test_setup_refused_through_tunnel`: a POST to `/setup` with a `CF-Connecting-IP` header gives 403.
    - `test_password_min_10`: "short" is refused, and the error names 10 characters.
    - `test_lockout_after_5`: 5 bad passwords from one address, then a 6th with the right password, gives 429 with a message.
    - `test_pages_redirect_api_401`: `/` gives 302 to `/login?next=/`; `/api/snapshot` gives 401 `{"error": "Log in again."}`.
    - `test_post_without_csrf_refused`.
    - `test_password_change_signs_out_other_sessions`.
    - `test_sso_find_needs_password_and_listed_sub`: covers the "find" rule from 00-COMMON.
  - `test_settings.py`:
    - `test_secret_never_rendered`: after `secretbox.put("discogs_token", "SEKRIT123")`, GET `/settings` doesn't contain `SEKRIT123` and shows "Saved – leave blank to keep".
    - `test_save_without_key_says_where`: with `GROOVEBOX_SECRET_KEY` unset, the flash names `/etc/groovebox.env`.
- [ ] **Step 2: Run the tests.** They should FAIL.
- [ ] **Step 3: Implement.**
  - `auth.py` copies Docket's single-password module, including `init_sso(app, prefix="GROOVEBOX", app_name="Groove Box", ...)`.
  - `secretbox.py` is copied from Paws.
  - The Settings page has these cards, in order: Discogs (token, with Save and test), Plex (URL, token, music library picker, filled once the token tests OK), Plex matches (link), API tokens (`partials/api_tokens_card.html`), Pocket ID (`sso_card.html`), Password, Design system.
  - The two "Save and test" handlers call `discogs.Client.whoami()` (Task 4) and `plex.Client.music_libraries()` (Task 5). Stub them behind those names until those tasks land.
- [ ] **Step 4: Run the tests again.** They should PASS.
- [ ] **Step 5: Commit** "Database, sign-in with Pocket ID, Settings secrets".

### Task 4: Discogs client

**Files:**
- Create: `groovebox/discogs.py`, `tests/test_discogs.py`, `tests/fixtures/discogs/*.json`. Save one real response of each kind into the fixtures, with the token stripped.

**Interfaces:**
- Consumes: `secretbox.get("discogs_token")`, `normalise.*`.
- Produces:
  - `class DiscogsError(Exception)`, with `.status` and `.retry_after`.
  - `class Client(token: str, session: requests.Session | None = None, clock=time.monotonic)`. A process-wide limiter allows 55 requests per rolling 60 seconds, keeping a margin.
  - Methods:
    - `.search(q: str | None = None, *, barcode: str | None = None, catno: str | None = None, artist: str | None = None) -> list[Hit]`
    - `.release(id: int) -> Release`
    - `.master(id: int) -> dict`
    - `.artist(id: int) -> dict`
    - `.lowest_price_gbp(release_id: int) -> float | None`
    - `.image(url: str) -> bytes`
    - `.whoami() -> str`
  - `Hit` (dataclass): `release_id`, `master_id`, `artist`, `title`, `year`, `country`, `label`, `catno`, `format_text`, `thumb_url`.
  - `Release` (dataclass): the `Hit` fields plus `artist_id`, `barcodes: list[str]` (normalised, de-duplicated), `genres`, `styles`, `tracklist: list[dict]`, `notes`, `image_url`.
  - `group_by_master(hits: list[Hit]) -> list[tuple[int | None, list[Hit]]]`, in first-seen order.

- [ ] **Step 1: Write the failing tests** (a fake `requests.Session` returns the fixtures):
  - `test_search_barcode_uses_type_release`: the request has `type=release` and `barcode=0075992731310`.
  - `test_release_parses_and_normalises`: `artist == "Fleetwood Mac"` (not "(2)"), the barcodes are normalised, and `notes` has no markup.
  - `test_user_agent_and_token_header`: `User-Agent` is `GrooveBox/1.0`, and `Authorization` is `Discogs token=...`.
  - `test_429_raises_with_retry_after`: the fake answers 429 with `Retry-After: 30`, so `DiscogsError.status == 429` and `.retry_after == 30`.
  - `test_limiter_waits_after_55`: with a fake clock, the 56th call within 60 seconds sleeps, and the sleep it asked for is greater than 0.
  - `test_lowest_price_gbp`: `/marketplace/stats/{id}?curr_abv=GBP` gives `lowest_price.value`; a `null` price gives `None`.
  - `test_group_by_master`.
- [ ] **Step 2: Run the tests.** They should FAIL.
- [ ] **Step 3: Implement.** Use a 10-second timeout. Network errors become a `DiscogsError` with `status=None`.
- [ ] **Step 4: Run the tests again.** They should PASS.
- [ ] **Step 5: Commit** "Discogs client with rate limit".

### Task 5: Plex client and matcher

**Files:**
- Create: `groovebox/plex.py`, `tests/test_plex.py`, `tests/fixtures/plex/*.xml` or `*.json`.

**Interfaces:**
- Consumes: `secretbox.get("plex_token")`, `settings.get("plex_url")`, `settings.get("plex_section")`, `normalise.*`.
- Produces:
  - `class Client(url: str, token: str, session=None)`, with:
    - `.music_libraries() -> list[tuple[str, str]]`, giving (section key, title);
    - `.machine_id() -> str`;
    - `.search_albums(section: str, title: str) -> list[PlexAlbum]`;
    - `.album(rating_key: str) -> PlexAlbum`;
    - `.artist_summary(rating_key: str) -> str | None`.
  - `PlexAlbum` (dataclass): `rating_key`, `title`, `artist` (from `parentTitle`), `artist_key` (`parentRatingKey`), `year`, `summary`.
  - `score(artist: str, title: str, cand: PlexAlbum) -> float`, between 0 and 1.
  - `match(artist, title, candidates) -> tuple[str, PlexAlbum | None, list[PlexAlbum]]`, which returns `(status, best, top3)`:
    - `status` is `"auto"` when the best score is at least `AUTO = 0.92` and at least 0.1 ahead of the second;
    - `"pending"` when the best score is at least `0.6`;
    - `"none"` otherwise.
  - `play_url(machine_id: str, rating_key: str) -> str`, giving `https://app.plex.tv/desktop/#!/server/{machine_id}/details?key=%2Flibrary%2Fmetadata%2F{rating_key}`.

- [ ] **Step 1: Write the failing tests.**
  - `test_score_ignores_editions_and_the`: `score("The Beatles", "Abbey Road", PlexAlbum(title="Abbey Road (Remastered)", artist="Beatles"))` is at least 0.92.
  - `test_wrong_artist_scores_low`: Rumours by Fleetwood Mac against a Rumours by someone else is below 0.6.
  - `test_match_close_pair_is_pending`: two candidates scoring 0.95 and 0.93 give `"pending"`.
  - `test_various_artists`: for artist "Various", only the title is compared, and the result is capped at `"pending"`.
  - `test_search_uses_type_9_and_token_header`: `X-Plex-Token` is sent in a header, never in the URL.
  - `test_play_url_format`.
- [ ] **Step 2: Run the tests.** They should FAIL.
- [ ] **Step 3: Implement.** Score with `difflib.SequenceMatcher` on `fold(strip_edition(...))`, weighting the artist 0.5 and the title 0.5.
- [ ] **Step 4: Run the tests again.** They should PASS.
- [ ] **Step 5: Commit** "Plex client and album matcher".
- [ ] **Step 6: Check on Marc's iPhone (manual, once deployed):**
  - Does `play_url` open the Plex iOS app from the home-screen web app?
  - If it opens Safari instead, try `plex://` deep links. Keep `play_url` as the fallback, and record which works in `CLAUDE.md`.

### Task 6: Records, wishlist and the background queue

**Files:**
- Create: `groovebox/collection.py` (records and wishes: the data functions), `groovebox/enrich.py` (the queue worker and scheduled jobs), `tests/test_collection.py`, `tests/test_enrich.py`.

**Interfaces:**
- Consumes: Tasks 3, 4 and 5.
- Produces:
  - Adding:
    - `add_record_from_hit(hit: Hit, *, scan_session_id: int | None = None) -> int` inserts at once from the hit's fields, then queues `enrich_record`.
    - `add_wish(hit_or_master: Hit | dict, *, any_pressing: bool, priority="want") -> int` queues `enrich_wish` and `price`.
  - Removing and converting:
    - `remove_record(id)` and `remove_wish(id)` are soft deletes and bump the version.
    - `got_it(wish_id: int, release_id: int) -> int` makes a record and removes the wish and its links, in one transaction.
  - Wish links: `add_link(wish_id, url, price_gbp=None, note="", shop=None) -> int` and `remove_link(id)`.
    - `shop` defaults to the URL's domain without `www.`.
    - URLs must be `http` or `https`.
  - Looking things up:
    - `owned_by_barcode(code: str) -> list[sqlite3.Row]`
    - `owned_by_release(release_id: int) -> list[sqlite3.Row]`
    - `record(id)` and `wish(id)` return a dict with `details`, `plex` and `links` joined in.
  - The worker:
    - `enrich.queue(kind, item, delay_s=0)`.
    - `enrich.run_once(discogs, plex, now) -> bool` processes the next due job and returns whether it did one.
    - The `enrich_record` job:
      - fetches `release`, `master` (for `original_year`) and `artist`;
      - downloads the cover to `CACHE_DIR/covers/<release_id>.jpg`;
      - matches Plex and writes `plex_links`;
      - writes `details`, with Plex text preferred when matched;
      - bumps the version.
    - A `DiscogsError` with a `retry_after` reschedules the job (`not_before`), with attempts capped at 8. After that, `last_error` is kept and the job left.
  - Scheduled, in `start_workers()`:
    - the queue loop (every 2 seconds);
    - a nightly 03:10 Plex rematch of `none` and never-checked records (not `ignored`);
    - a daily price refresh of every wish, spread across the day;
    - a monthly `details` refresh.

- [ ] **Step 1: Write the failing tests** (fake Discogs and Plex clients):
  - `test_add_is_instant_and_queues`: after `add_record_from_hit`, the row exists with `cover_path IS NULL`, and `jobs_queue` has one `enrich_record`.
  - `test_enrich_fills_cover_details_plex`: after `run_once`, the cover file exists, `details.source == "plex"` (because the fake Plex matched), and `plex_links.status == "auto"`.
  - `test_enrich_falls_back_to_discogs_text`: with no Plex match, `details.source == "discogs"`, the text comes from release notes and artist profile, and has no markup.
  - `test_429_reschedules_not_drops`: the fake raises `DiscogsError(429, retry_after=30)`, so the job stays with `not_before` at least now + 30 and `attempts == 1`.
  - `test_got_it_moves_wish_to_records`: one record, the wish has `removed_at` set and its links are removed, and the version bumped once per table write.
  - `test_add_link_rejects_javascript_url`: `javascript:alert(1)` raises `ValueError`, and its message is a sentence.
  - `test_owned_by_barcode_upc_and_ean`: a record with barcode `0075992731310` is found by `"075992731310"`.
  - `test_rematch_skips_ignored`.
- [ ] **Step 2: Run the tests.** They should FAIL.
- [ ] **Step 3: Implement.** The queue worker is a single thread registered with `register_job("enrich")`. It is busy only while a job is running.
- [ ] **Step 4: Run the tests again.** They should PASS.
- [ ] **Step 5: Commit** "Records, wishlist and the enrichment queue".

### Task 7: Pages: record, wish, wishlist, Plex matches, Discogs search

**Files:**
- Create:
  - modules: `groovebox/pages.py` (routes) and `groovebox/api_private.py` (the page JSON under `/api/`);
  - templates: `record.html`, `wish.html`, `wishlist.html`, `plex_matches.html`, `discogs_results.html`;
  - styles: additions to `groovebox.css`.
- Test: `tests/test_pages.py`

**Interfaces:**
- Consumes: `collection.*`, `discogs.Client`, `plex.play_url`.
- Produces these routes:
  - pages: `GET /record/<id>`, `GET /wish/<id>`, `GET /wishlist`, `GET /plex-matches`;
  - Discogs search: `GET /api/discogs/search?q=&barcode=&catno=` gives `{"groups": [{"master_id", "hits": [...]}]}`; when Discogs is unreachable it gives 502 `{"error": "Discogs didn't answer. Try again in a minute."}`;
  - JSON actions (POST, CSRF):
    - `/api/records` (body `{"release_id"}`) and `/api/records/<id>/remove`;
    - `/api/wishes` (body `{"release_id"}` or `{"master_id", "any_pressing": true}`), `/api/wishes/<id>/got-it` (body `{"release_id"}`) and `/api/wishes/<id>/remove`;
    - `/api/wishes/<id>/links` and `/api/links/<id>/remove`;
    - `/api/plex/<kind>/<id>/confirm` (body `{"rating_key"}`) and `/api/plex/<kind>/<id>/ignore`.
    - `/api/records/<id>/notes` and `/api/wishes/<id>/notes` (body `{"notes"}`), plus `/api/wishes/<id>/priority`;
    - `/api/plex/rematch` ("Re-match Plex now" in Settings) queues every record that isn't `confirmed` or `ignored`.
  - `GET /covers/<release_id>.jpg?w=80|160|640`: resized with Pillow, cached in `CACHE_DIR/covers/w<w>/`, sent with `private, max-age=86400`.

- [ ] **Step 1: Write the failing tests.**
  - `test_record_page_shows_play_in_plex_when_matched`, and its pair, `..._hidden_when_none`.
  - `test_record_page_lists_other_pressings`.
  - `test_wishlist_order_really_first_then_newest`.
  - `test_wish_row_shows_cheapest_link_and_discogs_price`.
  - `test_discogs_down_gives_502_sentence`.
  - `test_cover_resize_private_cache`: the response is `private, max-age=86400`, and widths other than 80, 160 and 640 get 400.
  - `test_remove_needs_csrf`.
  - `test_got_it_any_pressing_offers_master_pressings`: Got it on an any-pressing wish lists that master's pressings to choose from before calling `got_it`.
- [ ] **Step 2: Run the tests.** They should FAIL.
- [ ] **Step 3: Implement** with the spec's 5.2 layout, phone first.
  - The bottom nav has Search, Scan, Wishlist and Settings; on desktop it's the sidebar.
  - Remove uses an inline confirm (`confirm.js`), and results use toasts.
  - Shop links are big tappable rows that open with `target="_blank" rel="noopener noreferrer"`.
- [ ] **Step 4: Run the tests again.** They should PASS.
- [ ] **Step 5: Commit** "Record, wish and wishlist pages".

### Task 8: PWA icons and manifest

**Files:**
- Create:
  - `groovebox/static/brand/logo.svg`, from the design-uniformity app-icon template, with a record glyph on the Media gradient;
  - the generated PNGs, `favicon.ico` and `manifest.json` (PWA-ICONS 1 and 6);
  - `brand/groove-box.svg` in design-uniformity (a separate small commit there).
- Modify: `groovebox/templates/base.html`, adding the PWA-ICONS 2 `<head>` block with `apple-mobile-web-app-title` set to "Groove Box".
- Test: `tests/test_pwa.py`

- [ ] **Step 1: Write the failing test.** `test_head_has_pwa_tags`: base renders the `apple-touch-icon`, the manifest link and a title of "Groove Box". `manifest.json` has `"display": "standalone"` and `"start_url": "/"`.
- [ ] **Step 2: Run it.** It should FAIL.
- [ ] **Step 3: Implement** as PWA-ICONS 6 describes.
- [ ] **Step 4: Run it again.** It should PASS.
- [ ] **Step 5: Commit** "Home-screen icon and manifest". Then deploy, and have Marc add it to his iPhone home screen through the tunnel.

### Task 9: Offline snapshot, service worker and local search

**Files:**
- Create:
  - `groovebox/snapshot.py`, for `GET /api/snapshot` and `GET /api/snapshot/version`;
  - `groovebox/static/sw.js`, served at `/sw.js` (scope `/`) by a route with `Service-Worker-Allowed: /` and `no-cache`;
  - `groovebox/static/offline.js`, for IndexedDB, refreshing and the offline banner;
  - `groovebox/static/search.js`, the JS port of `fold`, `clean_artist` and `normalise_barcode`, plus the search itself.
- Modify: `groovebox/templates/home.html` (the Search page), and `auth.logout`.
- Test: `tests/test_snapshot.py`, and `tests/test_search_js.py` (Playwright).

**Interfaces:**
- Consumes: `db.snapshot_version`, the `collection` tables, `plex.play_url`, and the `/covers/<id>.jpg?w=80` route from Task 7.
- Produces:
  - `/api/snapshot` gives `{"version": int, "records": [...], "wishes": [...]}`.
    - Each record is `{"id", "artist", "title", "year", "label", "catno", "country", "format_text", "barcodes", "search_text", "plex_url" | null, "thumb": "/covers/<rid>.jpg?w=80"}`.
    - Each wish is `{"id", "artist", "title", "year", "priority", "price_from" | null, "search_text", "thumb"}`.
    - Removed rows are left out. There's no long text.
  - In JS: `GB.search(query: string, snap) -> {records: Row[], wishes: Row[]}`. It folds the query and matches every word as a prefix of a word in `search_text`. If nothing matches, it tries each word with one typo (Levenshtein 1, words of 4 letters or more). It returns at most 30 results.
  - In JS: `GB.ownsBarcode(code, snap) -> Row[]`.
  - On sign-out, `localStorage` gets `gb_signed_out=1`. `offline.js` sees it on the next load, deletes IndexedDB `groovebox` and every Cache Storage entry, then clears the flag.

- [ ] **Step 1: Write the failing tests.**
  - `test_snapshot.py`:
    - `test_snapshot_lean`: there's no `album_summary`, `artist_bio` or `tracklist` key anywhere, and the size at 5,000 synthetic records is under 2,000,000 bytes.
    - `test_removed_not_in_snapshot_and_version_moves`.
    - `test_snapshot_needs_session`: no session gives 401.
    - `test_sw_served_at_root_with_header`.
  - `test_search_js.py` (Playwright loads `search.js` in a blank page):
    - `test_js_normalisers_match_python`: every case in `tests/normalise_cases.json` gives the same result in JS.
    - `test_search_typo_and_the`: `"fleetwod mac rumours"` finds Rumours, and `"beatles abbey"` finds "The Beatles – Abbey Road".
    - `test_owns_barcode_upc`.
- [ ] **Step 2: Run the tests.** They should FAIL.
- [ ] **Step 3: Implement.**
  - `sw.js` caches the shell with a cache name that includes `app_version`, and on activate deletes the old caches. Without that, a deploy leaves the old JS in use.
  - On open, `offline.js` GETs `/api/snapshot/version`. If it differs, it fetches the snapshot, stores it, then fills the 80 px thumbnails into the cache in the background, 6 at a time.
  - Offline, Search renders from IndexedDB; the Discogs row reads "Search Discogs needs signal"; the add and edit buttons are disabled, with a small "Offline" banner.
  - A 401 while online shows the local data read-only, and a "Sign in to make changes" bar.
- [ ] **Step 4: Run the tests again.** They should PASS.
- [ ] **Step 5: Commit** "Offline copy and instant local search".
- [ ] **Step 6: Check on Marc's iPhone (manual):** deploy, open the app from the home screen, turn on Airplane mode, then search and open a record. The basics should show, with "Details need signal".

### Task 10: Barcode scanning and Keep scanning

**Do the spike first (step 0).** If scanning isn't reliable, follow the spec's fallback (hide the Scan tab, keep typed search, tell Marc) and skip the rest of this task.

**Files:**
- Create:
  - `groovebox/static/vendor/zxing-browser.min.js`, pinned, with its licence beside it;
  - `groovebox/static/scan.js`;
  - `groovebox/templates/scan.html`, `groovebox/templates/to_identify.html`;
  - `groovebox/scan.py`.
- Test: `tests/test_scan.py`, `tests/test_scan_js.py`.

**Interfaces:**
- Consumes: `GB.ownsBarcode`, `collection.add_record_from_hit`, `discogs.Client.search(barcode=)`, `enrich.queue`.
- Produces these routes:
  - `POST /api/scan/lookup` (body `{"barcode"}`) gives `{"owned": [...], "hits": [...]}`. Discogs failing gives 502 with a sentence.
  - `POST /api/scan/sessions` gives `{"id"}`; `POST /api/scan/sessions/<id>/undo` soft-removes that session's records and gives `{"removed": n}`.
  - `POST /api/scan/add` (body `{"release_id", "session_id", "confirm_duplicate": bool}`):
    - if the pressing is already owned and `confirm_duplicate` is false, it gives 409 `{"error": "You already own this pressing. Add another copy?", "code": "duplicate"}`;
    - otherwise 201 `{"id", "undo_url"}`.
  - `POST /api/to-identify`: multipart, with optional `photo` (stored in `DATA_DIR/to-identify/`, at most 5 MB, jpeg or heic converted to jpeg), `barcode` and `text`. `GET /to-identify` lists them, and `POST /api/to-identify/<id>/resolve` resolves one.
- Behaviour in `scan.js`:
  - The same barcode within 4 seconds is ignored, which stops the repeat-firing problem.
  - An exact single Discogs hit in Keep scanning adds it at once, with an Undo toast.
  - Several hits show a pick list.
  - No hits put it on To identify, with a prompt to snap the sleeve.
  - Offline, unknown barcodes go on a `localStorage` queue (at most 20, oldest dropped, with a toast saying so). The queue is replayed through `/api/scan/lookup` when back online, and the results are shown as a list to act on.

- [ ] **Step 0: Spike on Marc's iPhone.**
  - Put a bare `/scan-test` page behind the login, using ZXing with `BarcodeDetector` where present, reading EAN-13 and UPC-A from the rear camera.
  - Deploy, open it from the home-screen app through the tunnel, and scan 10 sleeves.
  - It passes if at least 9 of 10 read within 3 seconds. Record the result in `CLAUDE.md`, then delete `/scan-test`.
- [ ] **Step 1: Write the failing tests.**
  - `test_scan.py`:
    - `test_lookup_owned_short_circuits_discogs`: a barcode you own returns `owned`, and the fake Discogs isn't called.
    - `test_add_duplicate_needs_confirm`: 409 with code `duplicate`, then 201 with `confirm_duplicate`.
    - `test_session_undo_removes_only_that_session`.
    - `test_lookup_discogs_down_502_sentence`.
    - `test_to_identify_photo_limit`: over 5 MB gives 413 with a sentence.
  - `test_scan_js.py` (Playwright, with the decoder stubbed to emit codes):
    - `test_debounce_same_code_4s`: one code emitted 5 times within a second gives one lookup.
    - `test_offline_queue_caps_at_20`.
    - `test_single_hit_autoadds_in_keep_mode`.
- [ ] **Step 2: Run the tests.** They should FAIL.
- [ ] **Step 3: Implement.**
  - The camera starts on the Scan tab. If permission is denied, show the steps for allowing it in iOS Settings and a "Type it instead" button.
  - The running count says "143 added this session", with "Undo this session" (inline confirm) next to it.
- [ ] **Step 4: Run the tests again.** They should PASS.
- [ ] **Step 5: Commit** "Barcode scanning and Keep scanning".

### Task 11: The API and the Vital Signs random-album card

**Files:**
- Create: `groovebox/api_v1.py`, `groovebox/templates/display/random_album.html`, `tests/test_api_v1.py`.
- Modify: `groovebox/web.py` (`init_api`).

**Interfaces:**
- Consumes: `du_api.init_api`, `@standard`, `@display`, `image_response`, and the `api_tokens` table.
- Produces:
  - `/api/v1/meta`, from the core.
  - `/api/v1/status` gives `{"state": "ok", "headline": "412 records · 23 on the wishlist", "numbers": {"records", "wishes", "plex_matched", "plex_pending", "added_this_month"}}`.
  - `/api/v1/feeds/random-album` gives `{"items": [{"id", "artist", "title", "original_year", "pressing": "1977 · UK · Warner · K 56344", "genres", "summary", "bio_short", "tracklist", "in_plex", "image": "/api/v1/images/cover/<id>", "url": "https://groovebox.marctew.co.uk/record/<id>"}]}`, with `refresh_s` 300.
  - `/api/v1/images/cover/<id>`, using `image_response` from the cached cover.
  - `/display/random-album`, with sizes `["800x480", "1920x1080"]`. The tracklist only shows at 1920x1080. `static=1` works.
  - `pick_random(conn, now) -> int | None` picks only from records that have a cover, and none shown in the last `max(1, n // 4)` picks (from `display_seen`).
  - `bio_short(text) -> str` gives the first 3 sentences, at most 320 characters.

- [ ] **Step 1: Write the failing tests.**
  - `test_status_headline_counts`.
  - `test_random_no_repeat_quarter`: with 8 records, 2 consecutive picks never repeat, and every record appears within 40 picks.
  - `test_random_skips_coverless`.
  - `test_feed_never_contains_plex_token_or_url`: no `X-Plex-Token` and no Plex server address anywhere in the JSON or the display HTML.
  - `test_display_static_has_no_script`.
  - `test_read_token_in_url_ok_write_token_refused`.
  - `test_bio_short`.
- [ ] **Step 2: Run the tests.** They should FAIL.
- [ ] **Step 3: Implement.** Tokens come from the API tokens card in Settings. There are no events and no actions.
- [ ] **Step 4: Run the tests again.** They should PASS.
- [ ] **Step 5: Commit** "API and the Vital Signs random-album display".

### Task 12: Go live: Pocket ID, the zone rules and the checks

All the steps below are operations, done with Marc. There's no new product code.

- [ ] **Step 1: Pocket ID.** On 707, run `pocketid-app app groovebox --name "Groove Box" --group household --public https://groovebox.marctew.co.uk --lan http://<LAN IP>:8080 --member marctew --prefix GROOVEBOX`. Show Marc the plan, and run it with `--apply` only after his OK. Then do the sealed-secret handover (APP-STANDARD 14, steps 1 to 4), and restart.
- [ ] **Step 2: Cloudflare zone rules** (APP-STANDARD 13), each one only with Marc's OK:
  - the Cache Rule that respects the app's own Cache-Control;
  - adding the hostname to the shared rule that keeps Cloudflare's cache off everything but `/static/`;
  - the Browser Integrity Check rule for `/api/v1/` and `/display/`.
- [ ] **Step 3: Check from outside.**
  - `curl -sI https://groovebox.marctew.co.uk/static/groovebox.css` should show `no-cache`.
  - `/api/snapshot` with no cookie should be a 401 with `cf-cache-status` of `BYPASS` or `DYNAMIC`.
  - `scripts/check_api.py https://groovebox.marctew.co.uk <read token>` should pass.
- [ ] **Step 4: Marc checks on his iPhone, on 4G:**
  - Pocket ID sign-in from the home-screen app.
  - The Search → Owned badge.
  - Scanning a sleeve.
  - Play in Plex.
  - Airplane-mode search.
- [ ] **Step 5: Vital Signs.** Make a read token in Settings, then show Marc where to add `/display/random-album` as content in Vital Signs. That's his call, in Vital Signs.
- [ ] **Step 6: Housekeeping.**
  - Add Groove Box to `COMPLIANCE.md` and to DESIGN-SPEC's category table (Media) in design-uniformity.
  - Ask Marc whether to add it to Control Panel's boot order and to the PBS backups (`pve_backup_add`: plan, then confirm).
  - Merge to `main` with Marc's OK.
