# Spec: Binge Stats — fix its sign-in first, then Pocket ID

Read `sso-rollout/00-COMMON.md` (in `marctew/design-uniformity`) and `APP-STANDARD.md` 1, 4, 9 and 14 first, and Docket's change once it's done (`docket.md`). This spec only adds what's particular to Binge Stats.

**Size: large, in two parts, each merged and deployed on its own.** Binge is the standard's documented exception (Docker and Tailwind, its own shell), and its sign-in has gaps that matter more once there's a second way in. **Part B waits for Docket.** Part A can start any time.

## Ask Marc before starting

1. **The live branch.** Binge's live branch, and the repo's default branch on GitHub, is `claude/pensive-einstein-oa7yjf`, not `main`. Ask Marc which branch is live and whether he wants it tidied (made `main`) before this work. Don't change branches or the default yourself.
2. **Who can link Pocket ID.** Binge has two kinds of sign-in: **one admin** (Marc), and **viewers**, people on the Plex server whom the admin gives a login, each seeing only their own stats. Viewers aren't in Pocket ID, and most never will be. Suggest: the admin only in this change; viewers keep their passwords. If Marc wants viewers too (say Sarah), that's the users-table pattern on `user_logins` (part B, option 2).
3. **The group** (part B): probably `homelab` if it's admin only, `household` if viewers are in.

## The app

| | |
|---|---|
| Repo | `marctew/Binge-Stats`, live branch per question 1 |
| Host | LXC 406 (`binge-stats`, 192.168.4.57), Docker Compose in `/opt/binge-stats` (`web` and `worker` containers, image `binge-stats:local`), web on port 8181 |
| Public | https://binge.marctew.co.uk (tunnel) |
| Env file | **none yet.** Add `env_file` to the `web` service in `docker-compose.yml` (`- path: /etc/binge-stats.env` with `required: false`, if the host's Compose supports it; check `docker compose version`), and create `/etc/binge-stats.env` empty, root:root 0600, before `pocketid-inbox install`. Ask Marc first (host change) |
| Prefix / client ID | `BINGE` / `binge` |
| Callback URLs | `https://binge.marctew.co.uk/auth/callback http://192.168.4.57:8181/auth/callback` |
| Deploy | `scripts/update.sh` on 406 (pull, rebuild the image, wait for health), as `CLAUDE.md` says. On 406, `trusted_proxies = []`, so ProxyFix isn't applied: check `request.scheme`/`host` come out right for the callback through the tunnel (see part B) |
| Tests | `python -m pytest` (install `requirements-dev.txt`) |
| Updater config | `/etc/design-uniformity/binge-stats.toml` on 406 |
| Python | in the image: `authlib>=1.3,<2` and `requests` in `requirements.txt`; the rebuild installs them |
| Schema | migrations in `bingestats/db.py` (`migrate()`), and `CLAUDE.md` wants a test that upgrades an old database |

## Today

`bingestats/web/auth.py`: `csrf_token()`/`_check_csrf()`, `install(app)` with the `_gate` `before_request` (API, display and health check their own way; viewers limited to `VIEWER_ENDPOINTS` and `/me`), `login()` (tries the admin, then a viewer, by username and password; a 0.5 s sleep; **no lockout**), `logout()` (`POST`), `setup_admin()`. `bingestats/services/auth.py`: the `admin` table (one row, `id = 1`, `username`, `password_hash`). `services/accounts.py`: `user_logins` (per Plex user; `updated_at` bumps on a reset and ends that viewer's older sessions via `session["viewer_v"]`). The admin's session is `session["admin"] = True`: **no generation**, so changing the admin password doesn't sign other admin sessions out. A `settings` table (`key`, `value`). No CSP. Templates are Tailwind (`templates/pages/login.html` and Settings), not `uniform.css`, so the design partials won't look right.

## Part A: sign-in to the standard

1. **A lockout** (APP-STANDARD 4 and 9), on the login route for both kinds of account: per address (`CF-Connecting-IP` when present, else `remote_addr`) and per username, as Docket's (1, 5, then 15 minutes) or Muddy Paws' (whichever is simpler to match); in memory is fine. A refused attempt says "Wrong username or password" as now, or the wait.
2. **An admin generation:** `admin_gen` in `settings` (or a column via a migration); `set_admin` (a password change) bumps it; the admin session stores it and `_gate` checks it.
3. Tests: the lockout per address and per username, through the tunnel (`CF-Connecting-IP`) and on the LAN, and that it resets on success; a password change signs out other admin sessions; viewers' `viewer_v` unchanged.

Merge and deploy part A on its own (Marc's OK).

## Part B: Pocket ID

**Option 1 (suggested): the admin only**, as a single-password app (`00-COMMON.md`): `sso_subs` in `settings`; `OWNER = {"id": "admin", "name": <the admin's username>}`; `find` only once an admin exists; `sign_in` = the admin branch of `login()`, factored out (`session["admin"]`, the generation, CSRF); `current()` = `OWNER` when the admin session is valid, `None` for a viewer or nobody.

**Option 2 (if Marc wants viewers too):** additionally a migration adding `oidc_sub` (unique where not null) to `user_logins`, `find` checking it after the admin's list, linking from the viewer's own page (`/me`), unlink there, and removing a login (or the person leaving Plex sharing) clearing it. Viewers keep their passwords (no "Pocket ID only" switch).

Either way:

- **`init_sso(app, prefix="BINGE", app_name="Binge Stats", ..., csrf_ok=<_check_csrf as a bool>, login_endpoint="auth.login", settings_endpoint=<settings>, safe_next=_safe_next)`**, `du_auth.OPEN_ENDPOINTS` let through by `_gate`.
- **The callback URL.** `du_auth` builds it from the request and only uses it if it's in `BINGE_OIDC_REDIRECTS`. On 406 ProxyFix isn't applied (`trusted_proxies = []`), so a tunnel request looks like `http://192.168.4.57:8181` or similar. Either set `trusted_proxies` to cloudflared's address (192.168.4.122) on 406 so ProxyFix applies (`x_for=0, x_proto=1, x_host=1`), or stop and ask Marc. Check both addresses produce their own callback.
- **Its own markup, not the partials.** Binge's shell is Tailwind, so render the button and the Settings card in Binge's style in its own templates, with the same forms and behaviour as `sso_button.html`/`sso_card.html` (the same routes, `csrf_token`, `next`, `sso_enabled()`, `sso_message()` with its tone, the Unlink confirm). Copy only `tools/du_auth.py` (one `[files]` line), not the two partials. This is an exception to APP-STANDARD 14's "include the partials": write it into Binge's `CLAUDE.md` next to its other exceptions, and into the COMPLIANCE row.
- Sign out through `end_session_url`; password button styled as secondary while SSO is on; `requirements.txt`; the Compose `env_file`; an env example; `CLAUDE.md`.
- Tests: the common list (with the admin as the owner), plus: a viewer session never matches `current()` for linking the admin's Pocket ID; a viewer can't reach the unlink route; with option 2, the viewer cases and removal.

Pocket ID (`00-COMMON.md` 6 and 7):

```
sudo -n pocketid-app app binge --name "Binge Stats" --group <Marc's answer> \
    --public https://binge.marctew.co.uk --lan http://192.168.4.57:8181 --member marctew --prefix BINGE
```

`pocketid-inbox install --env /etc/binge-stats.env --prefix BINGE --client-id binge --redirects "https://binge.marctew.co.uk/auth/callback http://192.168.4.57:8181/auth/callback" --sealed /root/.pocketid-inbox/sealed.b64`.

Deploy (the rebuild), check (the worker container healthy too), record and report as `00-COMMON.md` 8 to 10.
