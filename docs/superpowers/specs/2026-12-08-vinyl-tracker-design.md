# Design: Groove Box, a vinyl tracker

Date: 2026-12-08. Status: draft for Marc's approval.

**Groove Box** is the name (Marc, 2026-12-08). One slug, `groovebox`, is used for the repo, the folder, the service, the env prefix (`GROOVEBOX`), the Pocket ID client ID and the hostname (Claude's call, as New apps use one name in APP-STANDARD 3).

## 1. Intent

Marc owns a vinyl collection and wants a quick, good-looking way to answer **"do I already own this?"** on his phone while out and about: in record shops, at fairs and at car boots. Around that he wants:

- a **Play in Plex** link for each record that's also in his Plex music library;
- a **wishlist** of records he'd like, each with a few saved links to places to buy it;
- **Vital Signs** (his home screens) showing a random record from the collection, with details about the album and the band.

It's a nice-to-have, not a system of record. Marc said he'd rather use an online database **for lookups only**, so the app keeps its own list.

## 2. Goals, non-goals, anti-goals

**Goals**
- Answer "do I own this?" in about two seconds from the home-screen icon, by typing or by scanning a barcode, **even with no signal**.
- Tell pressings apart: an original and a reissue of the same album are different records.
- Adding a record is quick: scan or search, pick the pressing, done.
- Play-in-Plex where a match exists.
- A wishlist with any number of purchase links per record.
- A random-album display page for Vital Signs.

**Non-goals (v1)**
- Syncing with a Discogs account's collection or wantlist (Marc chose lookups only).
- Price tracking or alerts on shop links. Links are saved by hand; the only price fetched is Discogs' lowest marketplace price, shown for reference.
- Valuing the collection, grading condition, or managing sales.
- Playing audio itself. Plex does that.
- Separate collections per person. It's one household collection.

**Anti-goals (would be a failure even if it works)**
- A spinner in a shop with poor signal when Marc just wants a yes or no.
- A cluttered page: it should feel like a clean record browser, not a database admin screen.
- Adding records being slow enough that the collection never gets entered.

## 3. Constraints

- Built to `APP-STANDARD.md` throughout: Flask, gunicorn with one worker, systemd, SQLite in `/var/lib/groovebox/`, `uniform.css`, plain JS, its own LXC, `scripts/update.sh`, the design updater, `/healthz`, Settings, About.
- **Category: Media** (the default violet-to-pink accent). The icon is made with the app-icon template in `brand/`.
- **On the Cloudflare tunnel** at `groovebox.marctew.co.uk`, with all of `APP-STANDARD.md` 13's zone rules (the Browser Integrity Check rule included, since it has `/api/v1/` and `/display/`).
- **Sign-in:** a password plus Pocket ID (`APP-STANDARD.md` 14). **Pocket ID group: `household`** (Marc confirmed, 2026-12-08), so Sarah can use it too. It's one shared collection, so it follows the single-password app pattern (`sso-rollout/00-COMMON.md` "Single-password apps"), with each person's Pocket ID linked to it. It doesn't use per-person users (section 9). The password is at least 10 characters (it's on the internet), with section 9's lockout on the login.
- **Installs to the iPhone home screen** per `PWA-ICONS.md`, full-screen (`apple-mobile-web-app-capable=yes`).
- **Secrets:** the Discogs personal access token and the Plex URL and token are entered in Settings, encrypted per `APP-STANDARD.md` 11. The Pocket ID lines go in `/etc/groovebox.env`, sealed across per section 14.
- **Discogs API:** authenticated with the personal token, a 60 requests/minute limit, and a descriptive `User-Agent` (`GrooveBox/1.0`, with no personal details). Every Discogs call goes through one client with a rate limiter and backs off on `429`.
- **Plex:** the same server and token approach Binge Stats and The Back Room already use. The URL and token are never sent to the browser or shown in any `/api/v1/` answer (`API-STANDARD.md` 3).

## 4. Approaches

| | Approach | Trade-off | Outcome |
|---|---|---|---|
| A | **Standalone app with its own SQLite; Discogs used only to search and fetch release details** | Marc's data lives at home; Discogs is just a lookup service | **Chosen** (Marc: lookups only) |
| B | Discogs collection and wantlist as the store, with the app adding Plex and shop links | Less to build and you get Discogs' own app for free, but it ties the app to a Discogs account | Rejected by Marc |
| C | Add it to an existing app | Nothing existing is close enough in purpose | Rejected |

Two decisions Marc made within A:

| Decision | Options | Marc's pick |
|---|---|---|
| Bad signal in shops | **A: offline copy of the collection on the phone, searched locally** / B: online only | **A** |
| Barcode scanning | **A: in v1, using the phone camera** / B: later | **A** |

## 5. What it is

### 5.1 Data

The database holds Marc's own records, not a mirror of Discogs. Each row copies the release details it needs when it's added, so lookups never depend on Discogs being reachable.

- **`records`** holds owned records. Each one is a specific Discogs **release** (a pressing):
  - from Discogs: `discogs_release_id` and `discogs_master_id` (the master groups every pressing of an album);
  - descriptive fields: `artist`, `title`, `year` (of the pressing), `original_year` (the master's), `label`, `catno`, `country`, `format_text` (for example "LP, Album, Reissue, 180g");
  - `barcodes` (all of the release's barcode identifiers, normalised to digits);
  - `genres` and `styles`;
  - a `cover` file;
  - `notes` (free text), `added_at` and `removed_at` (soft delete).
  - The same release can be owned twice; the second is just another row.
- **`wishlist`** holds wanted records. A wish can be for a **specific pressing** (a release) or for **any pressing** (a master), with:
  - `priority` (Want / Really want);
  - `notes`;
  - `lowest_price_gbp` and `lowest_price_checked_at`, from Discogs' marketplace;
  - `added_at` and `removed_at`.
- **`wish_links`**: any number per wish, each with:
  - `url` and `shop` (shown as the site's domain unless named);
  - `price_gbp` (optional, typed by hand);
  - `note` and `added_at`.
- **`plex_links`**: a record's or wish's match to a Plex album:
  - `rating_key`, `plex_artist` and `plex_title`;
  - `status`: `auto`, `confirmed`, `none` or `ignored`;
  - `score` and `matched_at`.
  - A wish can match Plex too, so "I have it digitally but want the vinyl" shows.
- **`details`**: text about the album and the band, cached per master or per artist:
  - `album_summary`, `artist_bio` and `tracklist` (JSON);
  - `source` (`plex` or `discogs`) and `fetched_at`.

When a wish is ticked as **Got it**, it becomes a record (choosing the exact pressing if the wish was for any pressing), and the wish is removed along with its links.

### 5.2 Screens (phone first)

The bottom nav has four tabs: **Search**, **Scan**, **Wishlist**, **Settings**. On a desktop the same pages use the sidebar.

- **Search** is the home page.
  - **Behaviour:**
    - There's one box, and results appear as you type, from the local copy. No network is used.
    - It searches across your records and your wishlist, matching artist, title, label and catalogue number.
    - Matching ignores case, accents and a leading "The", and allows small typos ("fleetwod mac").
    - Each result shows a badge: **Owned** (green), **On wishlist** (violet) or neither.
  - **Expanding results:** below your own results is "Search Discogs for '…'". It's online only, and is how you add a record you don't have.
  - **Results:** each row shows the cover, artist and title, then year, label and catalogue number. Owning more than one pressing of the same album shows as "2 pressings".

  ```
  ┌──────────────────────────────┐
  │ 🔍 rumours                    │
  ├──────────────────────────────┤
  │ [▣] Fleetwood Mac – Rumours  │
  │     1977 · Warner · K 56344  │
  │     ● Owned   ▶ Plex          │
  │ [▣] Fleetwood Mac – Tusk     │
  │     ◆ On wishlist · from £18  │
  │ ─ Search Discogs for "rumours" │
  └──────────────────────────────┘
  ```
- **Scan** opens the camera straight away.
  - **Scanning:** on a barcode it checks the local copy first: "You own this: Rumours, 1977 UK, K 56344".
  - **If it isn't owned:** it looks the barcode up on Discogs and offers the matching pressings, each with **Add to collection** and **Add to wishlist**.
  - **With no signal:** a barcode not in the local copy says "Not in your collection. You're offline, so Discogs can't be checked." It keeps a queue of up to 20 unchecked scans, looked up when you're back online.
  - **Typed fallback:** "No barcode? Type the catalogue number" switches to Search.
  - **Bulk adding at home: Keep scanning.**
    - **Why it matters:** the collection isn't written down anywhere yet. It's about three IKEA Kallax units, possibly 1,500 to 3,000 or more records. Scanning is how they get in, so this mode has to be fast enough to clear a whole cube in one sitting.
    - **Adding:**
      - If a barcode matches exactly one Discogs release, it's added straight away, with an **Undo** toast and the camera stays open.
      - If it matches several pressings, a short pick list shows, with the country, year and catalogue number on each.
      - Nothing is fetched while you scan except the Discogs release itself. Covers, details and Plex matching are filled in by a background queue (within the rate limit), so a scan never waits on them.
    - **Records with no barcode:** a scan that finds nothing, or a sleeve with no barcode, goes on a **To identify** list (a photo of the sleeve, or the typed artist and title). You can work through those later from search, so a hard one doesn't stop the session.
    - **Progress:** a running count ("143 added this session"), and the whole session can be undone from the same screen.
- **Record page:**
  - the cover, large;
  - artist, title and year, the pressing details, and **▶ Play in Plex** when matched;
  - the album summary and a few lines of band bio (more behind "Read more");
  - the tracklist;
  - your notes;
  - "Other pressings you own";
  - **Remove** (inline confirm).
- **Wish page:** like the record page, plus:
  - the shop links as large tappable rows (shop, price, note), with **Add link** (paste a URL, plus optional price and note);
  - the Discogs lowest price with when it was checked;
  - **Got it**.
- **Wishlist:** sorted by priority then date, with Really-want first. Each row shows the cheapest of the hand-typed link prices and the Discogs lowest price.
- **Plex matches** (in Settings): records the matcher wasn't sure of, each with its best guesses to confirm, pick or mark "Not in Plex".
- **Settings:**
  - the Discogs token and Plex details;
  - which Plex music library to use;
  - "Re-match Plex now";
  - API tokens for Vital Signs;
  - Pocket ID, the password, and the Design system card.

### 5.3 Offline (decision A)

- A **service worker** caches the app shell (CSS, JS, icons, the Search, Scan and record page templates) and a **snapshot**: `GET /api/snapshot` returns every owned record and wish with the fields Search, Scan and the record page need. That includes the search fields, the barcodes, the Plex play URL and an 80 px cover thumbnail URL. It doesn't include the long text (summaries, bios, tracklists) or full-size covers: offline, a record page shows its basics and "Details need signal".
- The snapshot is stored in IndexedDB on the phone. Its thumbnails are stored in Cache Storage.
- **Refreshing it:** on every open, when online, the app compares the snapshot's `version` (a counter bumped by any change). It downloads a new snapshot only if that has changed.
- **Search and Scan always read the local copy first**, so they're instant even with signal.
- **With no signal:**
  - pages that need the server (adding, editing, Discogs) show a small "Offline" banner and disable their buttons;
  - an expired session also falls back to read-only local data, and asks for sign-in only when you do something that needs the server.
- **This is a deliberate exception** to `APP-STANDARD.md` 4's "pages are `no-store`". Those headers stay as they are. The offline copy lives in the service worker's own stores, filled from `/api/snapshot`, not in the HTTP cache. Signing out clears IndexedDB and the caches.
- **Scale** (Claude's call: three Kallax units could be 3,000 or more records):
  - Keep the snapshot small rather than build change-only downloads in v1. At about 300 bytes per record and 3 to 4 KB per 80 px thumbnail, 5,000 records is roughly 1.5 MB of JSON (well under 1 MB gzipped) plus about 20 MB of thumbnails. That's fine on an iPhone.
  - Thumbnails download in the background after the JSON, so search works before they arrive.
  - Change-only downloads are for later, if the collection passes about 8,000 records.

### 5.4 Barcode scanning (decision A)

- A vendored scanning library under `static/vendor/` (no bundler), reading **EAN-13 and UPC-A** from `getUserMedia`'s rear camera.
- iOS Safari has no `BarcodeDetector`, so the library does the decoding. Use `BarcodeDetector` where the browser has it, and the library otherwise.
- **The builder picks the library** (ZXing's browser build or similar). It must work in an iOS home-screen web app on Marc's iPhone. Test that early: it's the riskiest piece.
- **If no library scans reliably in the home-screen app** (Claude's call): keep the full-screen app and ship v1 with typed search, including by catalogue number. Hide the Scan tab and report back to Marc. Don't give up the full-screen app or the offline copy to make scanning work.
- **Camera permission** is asked on the first scan. If refused, show how to allow it in iOS Settings, then fall back to typing.
- **Pre-1980s sleeves** often have no barcode. That's what the catalogue-number search is for: Discogs' search by `catno` plus the artist usually finds the pressing.

### 5.5 Discogs (lookups only)

- **Search:**
  - `GET /database/search` with `type=release` for text, `barcode=` for scans, or `catno=`;
  - results grouped by master, so "Rumours" shows one album with its pressings underneath;
  - country, year and format shown on each, so the right pressing is easy to pick.
- **On add**, fetch:
  - `/releases/{id}` (tracklist, identifiers, labels, notes) and `/masters/{id}` (the original year);
  - the primary image, downloaded to `/var/cache/groovebox/covers/` and served through the app;
  - `/artists/{id}` for the profile, stripping Discogs' `[a=…]`/`[l=…]` link markup.
- **Covers are never hotlinked**, because the phone needs them offline.
- **Lowest price:** `/marketplace/stats/{release_id}?curr_abv=GBP` for each wish, refreshed by a daily background job, spread across the day to stay well under the rate limit.
  - For an "any pressing" wish, use the master's main release.
  - This is a reference figure, not tracking. No alerts.

### 5.6 Plex

- **Matching on add:**
  - search the chosen music library for the album (type 9) by title;
  - score each result on a normalised artist and title (ignoring "Remastered", "Deluxe Edition", "(2011 Remaster)", brackets and a leading "The");
  - `auto` above a high threshold, otherwise put the record on the **Plex matches** list for Marc to confirm.
  - A nightly job retries records with no match (`none` or never checked), so albums added to Plex later get picked up. `ignored` is never retried.
- **Play in Plex** opens the album on the Plex web app (`app.plex.tv` with the server's machine ID and the album's rating key), in a new tab.
  - **For the builder to check on Marc's iPhone:** whether that link opens in the Plex iOS app (a universal link) or a deep link is needed. Use whichever works from a home-screen web app, and keep the web link as the fallback.
- **Details:** Plex's album `summary` and the artist's `summary` are preferred when a match exists. Otherwise use Discogs' release notes and artist profile. They're cached in `details` and refreshed monthly.

### 5.7 Vital Signs and the API

Per `API-STANDARD.md`, using `du_api.py` the way SafeHarbour and DoorMan do:

- **`/api/v1/meta`** and **`/api/v1/status`**:
  - `status` gives the headline "412 records · 23 on the wishlist" and the numbers (records, wishes, matched to Plex, waiting for a Plex check, added this month).
  - Home Assistant gets those as REST sensors for free.
- **`/api/v1/feeds/random-album`** returns one owned record with:
  - its cover image path (`/api/v1/images/cover/<id>`);
  - artist, title, original year and pressing, genres;
  - the album summary, a short bio (first two or three sentences), the tracklist, and whether it's in Plex.
- **`/display/random-album`**, at sizes 800x480 and 1920x1080, with `static=1` working for e-ink:
  - layout: the cover on the left; artist, title and year large; then the summary and bio, plus the tracklist at 1920x1080;
  - `refresh_s` 300, a new record each refresh;
  - no repeats until a quarter of the collection has been shown, so the same album doesn't come back every hour;
  - a QR code to the record page in Groove Box (the builder's call).
- No actions in v1.
- **No events stream or webhooks in v1** (API-STANDARD 8). Nothing needs to react to "record added", and the display page refreshes every 300 seconds. Add them later if Home Assistant ever needs them. (Claude's call.)
- **Read tokens** are made in Settings for Vital Signs.

## 6. What Marc decided

- Use Discogs only for lookups; Groove Box keeps its own data.
- Checking "do I own this?" is the main job; Play in Plex is a nice extra.
- A wishlist with saved purchase links.
- A random album with album and band details on Vital Signs.
- On the tunnel, with Pocket ID single sign-on, installed to the home screen.
- An offline copy for checking in shops (A).
- Barcode scanning in v1 (A).
- Pocket ID group `household`.

## 7. Claude's calls (change any)

- The slug `groovebox` everywhere, the **Media** category, and the hostname `groovebox.marctew.co.uk`.
- A single-password app with Pocket ID links, not per-person users.
- Records are pressings (Discogs releases). Wishes can be a pressing or "any pressing".
- Owning the same pressing twice is allowed.
- Discogs' lowest price in £ is shown on wishes, refreshed daily. There are no price alerts.
- Wishes are matched to Plex too.
- Plex text is preferred over Discogs text for album and band details.
- Fuzzy, accent-blind, "The"-blind local search.
- A queue of up to 20 offline scans.
- A Keep scanning mode for bulk entry: an exact match is added straight away with Undo, details are filled in afterwards, and anything that can't be scanned goes on a To identify list. There's no import, because no list exists.
- A lean offline snapshot (no long text, 80 px thumbnails), good to about 8,000 records, with no change-only downloads in v1.
- The Vital Signs random-album card, no repeats until a quarter of the collection has been shown, and a 300-second refresh.
- Soft deletes throughout.

## 8. Left to the builder

- The barcode library (with the iOS home-screen test early on).
- The Plex match threshold and normalisation rules.
- The iOS Plex link.
- The service worker's details.
- The exact schema and migrations.
- The display layout within DESIGN-SPEC.
- The LXC: Marc creates it, and IPAM and pairing go through claude-ops' new container workflow, with `pocketid-app ... --group household` run only after Marc's OK on the plan.
