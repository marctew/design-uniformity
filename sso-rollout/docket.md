# Spec: Pocket ID sign-in for Docket (the first single-password app)

Read `sso-rollout/00-COMMON.md` (in `marctew/design-uniformity`) and `APP-STANDARD.md` 14 first. This spec only adds what's particular to Docket.

**Size: medium. Do this before the other single-password apps** (Layer Lapse, SafeHarbour, Steve, The Back Room, Vital Signs, and PodBridge's second half): it settles the single-password version that they copy. It doesn't wait on Box Office.

## The app

| | |
|---|---|
| Repo | `marctew/docket`, live branch `main` |
| Host | LXC 414 (`docket`, 192.168.4.75), port 8790, user `docket`, checkout `/opt/docket` |
| Public | https://docket.marctew.co.uk (tunnel). `docket-mcp.marctew.co.uk` is a separate service (port 8001): don't touch it |
| Env file | `/etc/docket.env` (the unit has `EnvironmentFile=-/etc/docket.env`: if it doesn't exist on 414, ask Marc before creating it, root-owned 0600) |
| Prefix / client ID | `DOCKET` / `docket` |
| Callback URLs | `https://docket.marctew.co.uk/auth/callback http://192.168.4.75:8790/auth/callback` |
| Deploy | as `CLAUDE.md` says (`sudo scripts/update.sh --pull` on 414). Deploy when no reminder is due in the next few minutes (`today` on DocketMCP, or the app's Today page) |
| Tests | `python -m pytest`. `CLAUDE.md`: tests run with production cookie settings, and Docket is used over LAN http and the HTTPS tunnel, so test both. 6 tests already fail (`test_actions.py` x4, `test_queue.py::test_pages`, `test_web.py::test_today_shows_waiting_on_you_and_last_night`): leave them, list them |
| Updater config | `/etc/design-uniformity/docket.toml` on 414 (no copy in the repo) |
| Python | the venv `/opt/docket/.venv`: `authlib>=1.3,<2` and `requests` in `requirements.txt` |
| Group | **Ask Marc.** Docket is Marc's own reminders, so maybe `homelab` (Marc only) rather than `household`; he decides. |

## Today

`docket/auth.py`, one password (APP-STANDARD 4, tightened because Docket is on the internet):

- `auth.json` in the data folder holds `hash`, `gen` and when it changed (`_read()`, `_write()`, `password_set()`, `set_password()`). Deleting it is the recovery route: Docket then refuses every page until `python -m docket set-password` is run.
- `signed_in()`: `session["signed_in"]` and `session["gen"] == auth.json's gen`.
- `require_login()` (`before_app_request`): `/api/v1/` and `/display/` pass to `du_api`; `OPEN_ENDPOINTS` pass; no password means `setup_needed`; else signed in, and CSRF on every write.
- `login()`: CSRF, then the lockout (`client_addr()` = `CF-Connecting-IP` else `remote_addr`; 1, 5, then 15 minutes), then the password; on success `session.clear()` and `session.update(signed_in=True, gen=..., csrf=...)`, permanent.
- `logout()`: `POST /logout`, clears the session.
- The password change is in Settings (`docket/pages.py`, around line 289).
- The CSP is in `docket/web.py` (around lines 77 to 86), `form-action 'self'`.

## The change

Follow "Single-password apps" in `00-COMMON.md` exactly:

1. **`docket/auth.py`:**
   - `sso_subs()` reads `auth.json`'s `sso_subs` (a list; missing means `[]`). `add_sso_sub(sub)` and `clear_sso_subs()` write it back, keeping `hash`, `gen` and the rest exactly. `set_password()` must keep `sso_subs` too (check it rewrites the whole file today; if so, carry `sso_subs` across).
   - `OWNER = {"id": "owner", "name": "Docket"}`.
   - Factor the password route's success into `sign_in(person=OWNER)` (keep the CSRF carry-over it does now), and call it from `login()`.
   - `current()`: `OWNER if signed_in() else None`. `find(sub)`: `OWNER` if `password_set()` and `sub in sso_subs()`, else `None`. `link(person, sub)`: `add_sso_sub(sub)`, return `None`.
   - `init_sso(app)`: `du_auth.init_sso(app, prefix="DOCKET", app_name="Docket", find=find, link=link, sign_in=sign_in, current=current, csrf_ok=_csrf_ok, login_endpoint="auth.login", settings_endpoint="pages.settings", safe_next=_safe_next)`, called where the app is built.
   - `OPEN_ENDPOINTS |= du_auth.OPEN_ENDPOINTS` (it's a set today).
   - `logout()`: `du_auth.end_session_url(url_for("auth.login", _external=True))` before `session.clear()`, and go there if not `None`.
   - `POST /settings/sso/unlink` (in `auth.py` or `pages.py`, wherever the password change lives): signed in, CSRF (the `before_request` already checks), `clear_sso_subs()`, flash "Pocket ID unlinked.", back to Settings.
   - The lockout stays on the password path only.
2. **`docket/web.py`:** `form_action_source("DOCKET", app.config)` in `form-action`.
3. **Templates:** the button on `login.html`, password button `btn-ghost` while `sso_enabled()`; the card on `settings.html` under the password card, with `sso_linked=bool(sso_subs())`, `sso_password_off=None`, `sso_urls={"unlink": url_for(...)}` (pass them from the settings view).
4. The design files, the `[files]` lines on 414, `requirements.txt`, `deploy/docket.env.example`, `CLAUDE.md`, as `00-COMMON.md` says.

## Tests

`tests/test_sso.py`: the common list, plus:

- `find` is `None` when no password is set, even with a linked `sub` (and the button doesn't show).
- Two different `sub`s linked: both sign in. Unlink: neither does.
- `set_password` keeps `sso_subs`, and a Pocket ID session from before it is signed out (generation).
- A refused or cancelled Pocket ID answer doesn't add to `_record_failure` for the address.
- Run the sign-in tests both over `http://192.168.4.75:8790` and with `X-Forwarded-Proto: https` + `X-Forwarded-Host: docket.marctew.co.uk` (the callback URL it builds must be the one in `DOCKET_OIDC_REDIRECTS` for each).
- The `/api/v1/` and `/display/` paths, the push-button actions and `/api/capture` still work exactly as before with SSO on.

## Also: write the single-password detail into the standard

`APP-STANDARD.md` 14 says "None is built yet; the first one fills in the detail here." Replace that paragraph in Design Uniformity with the detail as built (where `sso_subs` lives, the owner object, `find` only once a password is set, several subjects allowed, Unlink empties the list, a password change keeps the list but signs every session out, no "Only sign in with Pocket ID" switch), naming Docket as the reference and its commit. Add a line to `DESIGN-SPEC.md`'s changelog if APP-STANDARD changes are logged there (check how v1.29/v1.30 did it). Commit on a `claude/...` branch of design-uniformity with the `COMPLIANCE.md` row, and ask Marc before pushing to `main`. It ships to the apps' `docs/design/` with the next release; you don't release.

## Then

Pocket ID setup (`00-COMMON.md` 6 and 7):

```
sudo -n pocketid-app app docket --name "Docket" --group <Marc's answer> \
    --public https://docket.marctew.co.uk --lan http://192.168.4.75:8790 --member marctew --prefix DOCKET
```

`pocketid-inbox install --env /etc/docket.env --prefix DOCKET --client-id docket --redirects "https://docket.marctew.co.uk/auth/callback http://192.168.4.75:8790/auth/callback" --sealed /root/.pocketid-inbox/sealed.b64`.

Deploy (not while a reminder is about to go off), check, record and report as `00-COMMON.md` 8 to 10. In the check, also make sure a push notification's Done/Snooze buttons and `docket-mcp` still work (`docket-mcp` active, its `/healthz` if it has one).
