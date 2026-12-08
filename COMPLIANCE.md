# Compliance

Each app checked by hand against `DESIGN-SPEC.md` and `APP-STANDARD.md` after a release. The checks: design files at the release, no local stand-ins for shared rules, the shell with the sidebar foot and About, glyph sizes, banners and empty states, both themes, 375px, `/healthz`, `scripts/update.sh`, the caching headers in APP-STANDARD 12, and `ProxyFix` with `x_for=0` (APP-STANDARD 4).

## Next release (built 2026-12-08): setting an app up in Pocket ID

`tools/pocketid_app.py` (on 707) and `tools/pocketid_inbox.py` (on the app's LXC) set an app up in Pocket ID and hand it its client secret sealed; groups are `household` and `homelab`, and Marc chooses for each app (`APP-STANDARD.md` 14). Tools for setting up, not design files: nothing for apps to check or change. First used for Muddy Paws (below), and to add `household` to HomeForm's client.

## v1.29 (2026-12-08): Sign in with Pocket ID

`APP-STANDARD.md` 14. Optional per app, so this table lists the apps that have taken it, not ones that are behind. Each takes it when wanted, with the section's checklist. Pocket ID runs on LXC 707 (`POCKET-ID-LXC.md`).

| App | Date | Release | Fixed | Left |
|---|---|---|---|---|
| HomeForm (460) | 2026-12-08 | before the release: `du_auth.py` and the partials copied by hand (159e0d7 on `flask`) | The pilot. Migration 010, link and unlink, the password switch with its rules, sign-out through Pocket ID, `form-action` allowing Pocket ID; 168 tests pass. Checked on Marc's PC and the iPhone home screen app on Wi-Fi and 4G. Marc linked; Sarah on her password. | The three `[files]` lines went into `/etc/design-uniformity/homeform.toml` on 8 Dec (8024e34 on `flask`). `household` allowed beside `homelab` by `pocketid-app` on 8 Dec. Signing in on the LAN address not yet tried. |
| Muddy Paws (458) | 2026-12-08 | v1.29's files, copied (2006696 on `main`), and the three `[files]` lines on 458 | Migration 025, the same rules and routes as HomeForm, and `form-action` allowing Pocket ID on the map pages' own CSP too (they have Sign out); 21 SSO tests. The first app set up by `pocketid-app` (client `muddypaws`, group `household`), with its secret sealed into `/etc/paws.env`. Checked on Marc's PC and the iPhone home screen app. | `tests/test_ingest.py::test_overland_ingest_needs_its_token` fails on `main` from before this (a fixed 5 Nov date, outside the map's 7-day window). Signing in on the LAN address not yet tried. |

## v1.26 (2026-12-07): ProxyFix must not trust X-Forwarded-For

APP-STANDARD 4 said `ProxyFix(app.wsgi_app, x_proto=1, x_host=1)`. ProxyFix defaults to `x_for=1`, so that line also trusted `X-Forwarded-For`, and `request.remote_addr` became whatever the client sent. So a client could dodge the per-address login lockout (APP-STANDARD 4 and 9) with a new made-up address each try, and pass the "private addresses only" check on `/setup` (APP-STANDARD 9) by sending `X-Forwarded-For: 192.168.1.10`. Found porting Steve: a test sending `X-Forwarded-For: 8.8.8.8` from a private address got 403 on `/setup` with the old line, because the header's address had replaced the real one. The line is now `ProxyFix(app.wsgi_app, x_for=0, x_proto=1, x_host=1)`. It's in each app's own code, not a design file, so the updater doesn't fix it: every app needs the change by hand.

Check: `grep -rn ProxyFix` in the package shows `x_for=0`, and a test posts to `/login` (or `/setup`) with `X-Forwarded-For: 8.8.8.8` and sees `request.remote_addr` unchanged.

| App | Date | Release | Fixed | Left |
|---|---|---|---|---|
| Every app on the standard | – | – | – | Check and fix the `ProxyFix` line: Box Office, Docket, Binge Stats, The Back Room, HomeForm, Muddy Paws, Vital Signs, PodBridge, Encore, SafeHarbour, Control Room, Layer Lapse; claude-ops if it uses ProxyFix; Steve as part of its port. |
| DoorMan (706) | 2026-12-07 | v1.26 plus the `door` glyph (`glyph-door`, copied by hand) | New to the standard, built with `x_for=0` from the start: `test_auth.py` sends `X-Forwarded-For: 8.8.8.8` to `/setup` and `remote_addr` stays put. APP-STANDARD 12 headers with a test, hashed CSP, 375px and both themes checked; 33 tests pass on the host. Tunnel, zone rules (in the shared Cache Rules, the zone being at 10) and Access done. | The updater's first run: its deploy key is read-only, so it can't push its commit. Re-run once `door` is in a stable release. |

## v1.23 (2026-12-02): printing with the theme on System

`partials/theme_head.html` reloaded the page when `prefers-color-scheme` flipped. Chrome previews prints in the light scheme, so on a dark OS the print dialog shut as soon as it opened, on every page of every app set to System. Found in SafeHarbour. The inline script changed, so every app's CSP hash changed too. None hard-codes it: SafeHarbour, Control Room, Muddy Paws, Box Office, HomeForm and Layer Lapse work it out at startup, and the rest don't hash this script.

| App | Date | Release | Fixed | Left |
|---|---|---|---|---|
| SafeHarbour (464) | 2026-12-02 | v1.23 (d3a789e, updater, Check now) | Restarted by the updater; the live CSP carries the new hash, not the old one. | None. |
| Control Room (996) | 2026-12-02 | v1.23 (d4ee671, by hand) | `theme_head.html` only (it was v1.22's byte for byte), deployed with `update.sh --if-idle`; new hash in the CSP. | Still no design updater. |
| Layer Lapse (510) | 2026-12-02 | v1.23 (a3baa0f, by hand) | As Control Room. | Still no design updater. |
| The other updater apps | 2026-12-03 | v1.23 (updater, nightly) | All on v1.23 and healthy by 04:28: Docket 02:30, Binge Stats 02:31, Box Office 02:37, The Back Room 02:42, HomeForm 03:27, Muddy Paws 03:59, Vital Signs 04:10, PodBridge 04:17, Encore 04:28. No rollbacks. | None. |
| claude-ops (995) | – | not updated | Updated by hand only (APP-STANDARD 8); Marc reviews and deploys. | `theme_head.html` to v1.23 when claude-ops next gets design files. |

The `v1.23` and `stable` tags were pushed from the PC: a Claude cloud session can push branches here but not tags.

## v1.22 (2026-11-13): glyph size with plain CSS

| App | Date | Release | Fixed | Left |
|---|---|---|---|---|
| The Back Room (455) | 2026-11-13 | v1.22 (bad4871, updater) | APP-STANDARD 12: the `after_request` hook set `no-store` on `text/html` only, so `/healthz`, the `/api` 401s and JSON had no `Cache-Control`, and thumbnails said `public`. Now the reference hook, with tests (acde852, 13 pass). Added CLAUDE.md with the standard line. | Signed-in pages checked as rendered HTML (every glyph sized), not in the browser. |
| Vital Signs (457) | 2026-11-13 | v1.22 (83caf01, updater) | APP-STANDARD 12: same `text/html`-only hook, so `/healthz` and the agent API had no `Cache-Control`; now the reference hook, and the display pages' `no-cache` is made `private` (6b5d784, 152 pass). `.gitignore` gains `*.bak*` and `*.env`. | Signed-in pages checked through templates, not in the browser. |
| PodBridge (456) | 2026-11-13 | v1.22 (c66aa5a, updater) | `.gitignore` to APP-STANDARD 5 (12b2276, 307 pass). | `/healthz` also reports the three logins' validity (`patreon_session_valid` etc.). That's state, not content, so it's left as is. Signed-in pages checked through templates. |
| Encore (418) | 2026-11-13 | v1.22 (666ac1c, updater) | Nothing; passes every check (it's the APP-STANDARD 12 reference). | Signed-in pages checked through templates. |
| Binge Stats (406) | 2026-11-13 | v1.22 (657b81b, updater) | `.gitignore` to APP-STANDARD 5 (6dbfc24), image rebuilt by `update.sh`. Tailwind, so the `.h-5.w-5` rule doesn't apply; its own shell is the design source (no shared `sidebar_foot` partial, by design). | None. |
| Docket (414) | 2026-11-13 | v1.22 (bc65de0, updater) | Nothing; passes every check. | `/healthz` also reports `backup`, `email` and `ntfy` flags (state, not content). |
| Muddy Paws (458) | 2026-11-13 | v1.22 (b9d520e, updater) | Nothing; passes every check. | None. |
| Box Office (459) | 2026-11-13 | v1.22 (9ff6359, updater) | Nothing; passes every check. | None. |
| HomeForm (460) | 2026-11-13 | v1.22 (dbd134d on `flask`, updater) | Nothing; passes every check. | The PC's `C:\ClaudeCowork\HomeForm` is the old Node app on `main` with uncommitted work, and its remote URL holds a GitHub token; not touched. |
| Control Room (996) | 2026-11-13 | v1.22 (3cce148, by hand) | No design updater on 996, and its copies were behind (`du_api.py` and the docs at v1.19, `uniform.css` at v1.20); copied in by hand. APP-STANDARD 12: same `text/html`-only hook; now the reference hook, with a test (c0c9417, 210 pass). | No design updater on the host yet (`/etc/design-uniformity` missing), so the next release needs copying by hand too. `test_hostmount` fails on Windows only (`chmod 600`). |
| claude-ops (995) | 2026-11-13 | v1.22 on branch `design/v1.22` (2582940), not deployed | `uniform.css` was at v1.17.2 and the glyph macro lacked the map and weather glyphs; both brought to v1.22. Answers were already `no-store` and the CSP is unchanged. Web UI tests pass (47); the 19 Linux-only failures are the same on `main`. | Marc merges and runs `docker compose up -d --build` on 995. |
| Layer Lapse (510) | 2026-11-13 | v1.22 (c98fa8e, by hand) | `uniform.css` and `DESIGN-SPEC.md` to v1.22. Removed the local `.h-5.w-5` stand-in and a `[hidden]` rule that repeated uniform.css from `layerlapse.css` (8 tests pass). `scripts/update.sh` was committed without its executable bit, so `sudo scripts/update.sh` failed; fixed (0538a2e). Deployed with `update.sh --pull` once the test timelapse stopped. | No design updater on 510 (`/etc/design-uniformity` missing). The repo moved to `marctew/LayerLapse`; the PC and 510 remotes and the docs now use that name. |
| SafeHarbour (464) | 2026-12-02 | v1.22 (a223388, updater) | New to the standard: moved from Docker to systemd with a venv, the section 2 layout, the shared shell, hashed CSP, the APP-STANDARD 12 headers (with a test, 67 pass), `/api/v1` on `du_api.py` with `sh_` tokens. Every mapped design file matches v1.22. Merged to `main`; design updater installed 2026-12-02 (its first run committed only `tools/check_api.py`'s executable bit). Docker removed from 464. | Control Room's `standard` check still to add. |

How it was checked: `/healthz` and the `Cache-Control` of `/healthz`, `/`, `/login`, `/settings`, `/about`, `/api/status`, a 404 and a static file, all fetched with no cookie; `?v=` on every static link; the served `uniform.css` has the new rule; the repo is clean and pushed; `scripts/update.sh` takes `--pull`, `--if-idle` and `--force`; CLAUDE.md and `.gitignore`; every mapped design file byte-for-byte against v1.22; local `.h-5.w-5` rules; every `icon()` class and inline `<svg>` in the templates has a size in CSS. In the browser, every app's login page at 375px (no sideways scroll, glyphs 20 or 16px). The browser pane wasn't signed in to any app, so signed-in pages were checked through their templates (and, for The Back Room, its rendered HTML), not by eye.
