# Spec: Pocket ID sign-in for The Back Room

Read `sso-rollout/00-COMMON.md` (in `marctew/design-uniformity`) and `APP-STANDARD.md` 14 first, and Docket's change once it's done (`docket.md`). This spec only adds what's particular to The Back Room.

**Size: medium. Ask Marc first whether he wants it:** it's LAN only and single-password, so the gain is small. **Wait for Docket** unless Marc says otherwise.

It's more than a copy because the app has **no CSRF tokens at all** today, and Pocket ID sign-in needs one: `du_auth`'s `/auth/sso` checks `session["csrf"]` against the form's `csrf_token`, and `/auth/sso/link` relies on the app's own CSRF check. This spec adds the token and checks it on the Pocket ID routes only. Putting CSRF on every POST in the app (which APP-STANDARD 4 wants) is a separate job: list it in the report, don't do it here.

## The app

| | |
|---|---|
| Repo | `marctew/backroom`, live branch `main` |
| Host | LXC 455 (`backroom`, 192.168.4.65), checkout `/opt/hmm-browser`, systemd unit `hmm-browser`, gunicorn from apt on port 8765 |
| Public | none: LAN only |
| Env file | `/etc/hmm-browser.env` |
| Prefix / client ID | `HMM` (the app's own env prefix) / `backroom` |
| Callback URL | `http://192.168.4.65:8765/auth/callback` (one) |
| Deploy | `sudo scripts/update.sh --pull` on 455. It refuses while `/healthz` lists a busy job: wait, never `--force` |
| Tests | `python -m pytest -q` |
| Updater config | `/etc/design-uniformity/backroom.toml` on 455 |
| Python | apt (gunicorn from apt): ask Marc, then `python3-authlib` and `python3-requests` with apt on 455; record them where the repo lists its packages |
| Group | **Ask Marc.** Probably `homelab` (Marc only); he decides. |

## Today

`backroom/web.py`: `AUTH` loaded from `auth.json` (`AUTH_PATH`, root-readable) with `hash` and `secret` (the Flask secret key); `save_auth()`; `pw_mark()` (a short hash of the password hash, stored in the session as `session["pw"]`, so a password change signs every session out: that is the app's generation); `log_in()`; `FAILS` (the lockout, keyed on `CF-Connecting-IP` else `remote_addr`). `backroom/auth.py`: the `before_request` `auth()` (open while no password is set; `/vr/<key>/` headset URLs carry their own key), `login()` (10 tries then 5 minutes), `logout()` (`POST /logout`), and the password change (JSON, line ~56). No CSP. Routes are plain `app.route` endpoints (`login`, `static`, `healthz`, `favicon`), not blueprints.

## The change

1. **A CSRF token for the Pocket ID routes:** `csrf_token()` (create `session["csrf"]` if missing, as Docket's) as a template global; `_csrf_ok()` (form field `csrf_token` or header `X-CSRF-Token`); `log_in()` keeps or makes the token. In `auth()`, check `_csrf_ok()` for `POST /auth/sso/link` and `POST /settings/sso/unlink` only (`du_auth` checks `/auth/sso` itself), refusing with a redirect to Settings and a message.
2. **"Single-password apps" in `00-COMMON.md`:** `sso_subs` in `auth.json` (via `AUTH` and `save_auth()`; keep `hash` and `secret`); `OWNER = {"id": "owner", "name": "The Back Room"}`; `find` (only while `AUTH["hash"]` is set), `link`, `current` (signed in = `session["pw"] == pw_mark()` and a hash is set), `sign_in` = `log_in()`; `init_sso(app, prefix="HMM", app_name="The Back Room", ..., csrf_ok=_csrf_ok, login_endpoint="login", settings_endpoint=<the settings endpoint>, safe_next=<the login route's next check, factored out>)`. Add `du_auth.OPEN_ENDPOINTS` to the endpoints `auth()` lets through (the tuple at line ~16). `POST /settings/sso/unlink`. Logout through `end_session_url(url_for("login", _external=True))`.
3. **Templates:** button on `login.html` (it renders with `bare=True`; check the partial looks right there); the card under the password card in `settings.html` (`sso_password_off=None`).
4. Design files, `[files]` lines on 455, `deploy/hmm-browser.env.example`, `CLAUDE.md`, as `00-COMMON.md` says.

## Tests

The common list, plus: `/auth/sso/link` and unlink without the CSRF token are refused; the `/vr/<key>/` headset URLs and toy sync are unaffected; with no password set the app stays open as now and the Pocket ID button doesn't show.

## Then

Pocket ID (`00-COMMON.md` 6 and 7), LAN only:

```
sudo -n pocketid-app app backroom --name "The Back Room" --group <Marc's answer> \
    --public http://192.168.4.65:8765 --member marctew --prefix HMM
```

`pocketid-inbox install --env /etc/hmm-browser.env --prefix HMM --client-id backroom --redirects "http://192.168.4.65:8765/auth/callback" --sealed /root/.pocketid-inbox/sealed.b64`.

Deploy (nothing busy), check, record and report as `00-COMMON.md` 8 to 10. In the report, list "no CSRF on the app's own POSTs" as left to do.
