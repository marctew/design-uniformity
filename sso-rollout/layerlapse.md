# Spec: Pocket ID sign-in for Layer Lapse

Read `sso-rollout/00-COMMON.md` (in `marctew/design-uniformity`) and `APP-STANDARD.md` 14 first, and Docket's change once it's done (`docket.md`). This spec only adds what's particular to Layer Lapse.

**Size: small to medium.** A single-password app already built like Docket (a hash, a generation, a lockout, CSRF, a CSP). Two extra jobs: there's no design updater on 510, so the files are copied by hand, and Authlib comes from apt. **Wait for Docket** (it settles the single-password shape) unless Marc says otherwise.

## The app

| | |
|---|---|
| Repo | `marctew/LayerLapse`, live branch `main` |
| Host | LXC 510 (`layerlapse`, 192.168.4.86), gunicorn from apt (`/usr/bin/gunicorn`, the system Python) on port 8799, user `layerlapse`, checkout `/opt/layerlapse` (root-owned, pulls with 510's deploy key) |
| Public | https://layerlapse.marctew.co.uk (tunnel). `layerlapse-live.marctew.co.uk` only routes `/`, `/watch` and `/static/` (a public viewer), so it never gets a callback: don't register it |
| Env file | `/etc/layerlapse.env` |
| Prefix / client ID | `LAYERLAPSE` / `layerlapse` |
| Callback URLs | `https://layerlapse.marctew.co.uk/auth/callback http://192.168.4.86:8799/auth/callback` |
| Deploy | `sudo scripts/update.sh --pull` on 510. It refuses while a timelapse is armed, capturing or rendering: never `--force`, wait and try again |
| Tests | `python -m pytest` with the pretend camera |
| Updater | **none on 510.** Copy the three files by hand from `stable`; no `[files]` lines anywhere. Say so in the report and the COMPLIANCE row |
| Python | apt. Ask Marc, then `sudo -n apt-get install -y python3-authlib python3-requests` on 510 (check the version is 1.3+; Ubuntu 24.04's is). Record the two packages wherever the repo lists its apt packages (`LXC.md`/install notes) |
| Power | 510 is off when not printing (Boot off). If it's stopped, ask Marc to start it; don't start it yourself |
| Group | **Ask Marc.** Probably `household`. |

## Today

`layerlapse/auth.py`: the hash and generation in the settings table (`settings_store.get/put(conn, "auth.pw_hash" / "auth.gen")`, `_pw(conn)`), `has_password()`, `signed_in()` (`session["ok"]` and the generation), `sign_in(gen)`, `set_password(conn, password)` (bumps the generation), `client_addr()`, `from_home_network()`, the lockout (`locked_for`, `_record_failure`), `csrf_token()`/`_csrf_ok()`, `OPEN_ENDPOINTS`, `/setup` from the home network only, `logout()` at about line 223. The CSP is built in `layerlapse/web.py` (about lines 171 to 176) with extra sources from `streams.csp_sources()`.

## The change

"Single-password apps" in `00-COMMON.md`, shaped like Docket's:

1. **`layerlapse/auth.py`:** `sso_subs` as a JSON string in the settings table under `auth.sso_subs` (with `get_sso_subs(conn)`, `add_sso_sub(conn, sub)`, `clear_sso_subs(conn)`). `OWNER = {"id": "owner", "name": "Layer Lapse"}`. `find(sub)`: `OWNER` if `has_password()` and `sub` is linked. `link`: add, return `None`. `sign_in` for du_auth: a wrapper that reads the current generation and calls the existing `sign_in(gen)`. `current()`: `OWNER if signed_in() else None`. `init_sso(app)` with `prefix="LAYERLAPSE"`, `app_name="Layer Lapse"`, `csrf_ok=_csrf_ok`, `safe_next` (the app's), `settings_endpoint` (the app's settings page). `OPEN_ENDPOINTS |= du_auth.OPEN_ENDPOINTS`. `POST /settings/sso/unlink`. Logout through `end_session_url`.
2. **`layerlapse/web.py`:** `form_action_source("LAYERLAPSE", app.config)` in `form-action`, keeping the stream sources as they are.
3. **Templates:** button on `login.html`, card on `settings.html` (`sso_password_off=None`).
4. The three files by hand, `deploy/layerlapse.env.example`, `CLAUDE.md`, as `00-COMMON.md` says.

## Tests

The common list, plus: `find` is `None` before setup; `/setup` and the home-network rule are unchanged; the watch pages and `/stream/` aren't affected; the CSP keeps the stream sources and gains Pocket ID's origin only while SSO is set up.

## Then

Pocket ID (`00-COMMON.md` 6 and 7):

```
sudo -n pocketid-app app layerlapse --name "Layer Lapse" --group <Marc's answer> \
    --public https://layerlapse.marctew.co.uk --lan http://192.168.4.86:8799 --member marctew --prefix LAYERLAPSE
```

`pocketid-inbox install --env /etc/layerlapse.env --prefix LAYERLAPSE --client-id layerlapse --redirects "https://layerlapse.marctew.co.uk/auth/callback http://192.168.4.86:8799/auth/callback" --sealed /root/.pocketid-inbox/sealed.b64`.

Deploy (when nothing is printing), check, record and report as `00-COMMON.md` 8 to 10.
