# Spec: Pocket ID sign-in for Encore

Read `sso-rollout/00-COMMON.md` (in `marctew/design-uniformity`) and `APP-STANDARD.md` 14 first, and Docket's change once it's done (`docket.md`). This spec only adds what's particular to Encore.

**Size: medium to large. Waits for Docket.** Encore's sign-in isn't built like the others, so `du_auth` has to be bridged onto it:

- **It doesn't use Flask's session.** Signing in sets Encore's own cookie, `encore_session`, holding `<expires>.<HMAC>` signed with a key in `auth.json`. There's no `app.secret_key`. `du_auth` keeps its sign-in state, nonce and messages in Flask's session, so Encore needs a secret key and a Flask session for those, while `encore_session` stays the sign-in.
- **The password is optional.** With no `data/auth.json`, Encore is open (deleting the file is the documented way back in).
- **Sign-in and sign-out are JSON calls from the page's JavaScript** (`POST /api/login`, `POST /api/logout`), not form posts.
- **CSRF is derived from the cookie** (`api.csrf_value()`: an HMAC of `encore_session`), or the `X-Encore: 1` header.

**Ask Marc** before starting: Pocket ID only works once a password is set (an open Encore stays open, and shows no button). That's the rule in `00-COMMON.md`; make sure he's happy with it for Encore.

## The app

| | |
|---|---|
| Repo | `marctew/Encore`, live branch `main` |
| Host | LXC 418 (`encore`, 192.168.4.71), unit `encore` (from `deploy/encore.service`), port 3346, venv `/opt/encore/venv`, data `/var/lib/encore` |
| Public | https://encore.marctew.co.uk (tunnel). The unit sets `ENCORE_TRUSTED_PROXY` to cloudflared's address; `visitor()` and `over_https()` only believe the tunnel headers from it |
| Env file | **none yet.** Add `EnvironmentFile=-/etc/encore.env` to `deploy/encore.service` and the installed unit on 418 (back it up, `daemon-reload`; ask Marc first: it's a host change). Create `/etc/encore.env` empty, root:root 0600, before `pocketid-inbox install` |
| Prefix / client ID | `ENCORE` / `encore` |
| Callback URLs | `https://encore.marctew.co.uk/auth/callback http://192.168.4.71:3346/auth/callback` |
| Deploy | `sudo scripts/update.sh --pull` on 418. It refuses while an album is being checked or filed; `--if-idle` leaves the code for the next restart. Never `--force` |
| Tests | the five `tools/check_*.py` scripts with the venv's Python (they print PASS lines). `check_usenet.py` and `check_youtube.py` already fail 10 filing checks where `flac` is missing: leave those, list them |
| Updater config | `/etc/design-uniformity/encore.toml` on 418 |
| Python | the venv: `authlib>=1.3,<2` and `requests` in `requirements.txt` |
| Group | **Ask Marc.** Probably `household`. |

## Today

`encore/auth.py`: class `Auth` over `auth.json` (`salt`, `hash`, `key`): `enabled`, `check`, `set` (a new `key`, so every session ends), `clear` (deletes the file: open again), `sign`, `token`, `valid`, and the lockout (`locked`, `failed`, `passed`; 5 tries, a minute). `encore/web.py`: `COOKIE = "encore_session"`, `visitor()`, `over_https()`, `remember(response)` (sets the cookie; `Secure` only through the tunnel), `safe_next()`, `GET /login` (`login_page`), `POST /api/login`, `POST /api/logout`, the guard (about line 1318), the ProxyFix line (about 1352). `encore/api.py`: `csrf_value()`, `csrf_secret()`. No CSP.

## The change

1. **A Flask secret key and session for `du_auth`:** a random key kept in the data folder (`session-key`, 0600, made on first start, as other apps' `secret_key(data_dir)`), set as `app.secret_key`. Session cookie `SameSite=Lax`, `HttpOnly`, and `Secure` when `over_https()` (set it per response, or use a session interface; check the cookie comes back on the LAN address over http, as Docket's `CLAUDE.md` warns).
2. **"Single-password apps" in `00-COMMON.md`, bridged:**
   - `sso_subs` in `auth.json` beside `salt`/`hash`/`key`; `Auth.set` keeps it; `Auth.clear` drops it with the file.
   - `OWNER = {"id": "owner", "name": "Encore"}`. `current()`: `OWNER` if `auth.enabled` and `auth.valid(request.cookies.get(COOKIE))`. `find(sub)`: `OWNER` if `auth.enabled` and linked.
   - `sign_in(person)`: Encore's sign-in is a cookie on the response, and `du_auth` builds the callback's redirect itself, so use `flask.after_this_request` to call `remember(response)` on it. Test that the redirect from `/auth/callback` carries a valid `encore_session`.
   - `csrf_ok`: the form's `csrf_token` (or `X-CSRF-Token`) against `api.csrf_value()`. The partials put `csrf_token()` in their forms, so make `csrf_token` a template global returning `csrf_value()`.
   - `init_sso(app, prefix="ENCORE", app_name="Encore", find=..., link=..., sign_in=..., current=..., csrf_ok=..., login_endpoint=<"web.login_page" or whatever it's called>, settings_endpoint=<settings>, safe_next=safe_next)`. Add `du_auth.OPEN_ENDPOINTS` to the guard's open paths (it may match on paths: add exactly `/auth/sso` and `/auth/callback`, never a prefix that opens `/auth/sso/link`).
   - `POST /settings/sso/unlink` (CSRF, signed in): empties `sso_subs`.
   - **Sign out:** `/api/logout` returns `{"ok": true, "go": <end_session_url(login page, absolute) or the login page>}` after deleting the cookie (and clearing the Flask session), and the page's JavaScript goes to `go`. Find every place that signs out (there's another `delete_cookie` around line 1297, for the password change or removal) and keep their behaviour; only the user's Sign out goes through Pocket ID.
3. **Templates:** `login.html` includes `partials/sso_button.html` above the password form (the password form is JavaScript-driven; the button is a plain form post, which is what `du_auth` wants). Settings: the card under the password card (`sso_password_off=None`), only shown while a password is set.
4. Design files, `[files]` lines on 418, `requirements.txt`, the unit change, an env example, `CLAUDE.md`, as `00-COMMON.md` says.

## Tests

Extend `tools/check_auth.py` (Encore's tests are PASS-line scripts, not pytest; match them) with the common list, plus: no password means no button, `find` is `None` and the guard is open as now; the callback's redirect sets a valid `encore_session` (`Secure` through the tunnel, not on the LAN); `Auth.set` keeps `sso_subs` and ends Pocket ID sessions too; `Auth.clear` drops them; `/api/logout` returns Pocket ID's end-session URL with SSO on; the CSRF token in the partials is accepted; the outside API (`check_api_encore.py`) and the home screen checks (`check_pwa.py`) still pass.

## Then

Pocket ID (`00-COMMON.md` 6 and 7):

```
sudo -n pocketid-app app encore --name "Encore" --group <Marc's answer> \
    --public https://encore.marctew.co.uk --lan http://192.168.4.71:3346 --member marctew --prefix ENCORE
```

`pocketid-inbox install --env /etc/encore.env --prefix ENCORE --client-id encore --redirects "https://encore.marctew.co.uk/auth/callback http://192.168.4.71:3346/auth/callback" --sealed /root/.pocketid-inbox/sealed.b64`.

Deploy (nothing being filed), check, record and report as `00-COMMON.md` 8 to 10.
