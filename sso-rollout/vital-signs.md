# Spec: Pocket ID sign-in for Vital Signs

Read `sso-rollout/00-COMMON.md` (in `marctew/design-uniformity`) and `APP-STANDARD.md` 14 first, and Docket's change once it's done (`docket.md`). This spec only adds what's particular to Vital Signs.

**Size: medium. Ask Marc first whether he wants it:** LAN only, single-password, and most of the app (kiosk pages, agents, e-ink devices) is open without a login by design. **Wait for Docket** unless Marc says otherwise.

Three things the app lacks today that this needs: **a CSRF token** (`du_auth`'s `/auth/sso` checks one, and `/auth/sso/link` relies on the app's), **a session generation** (so a password change signs out a Pocket ID session; today `session["admin"] = True` lives until it expires), and **an env file** (the server is configured by `/etc/vitalsigns/server.toml`; `pocketid_inbox.py` writes an env file). This spec adds all three, scoped to sign-in. Full CSRF on every POST and a login lockout are separate jobs: list them in the report.

## The app

| | |
|---|---|
| Repo | `marctew/vital-signs`, live branch `main` |
| Host | LXC 457 (`vitalsigns`, 192.168.4.70), `/opt/vital-signs`, gunicorn from `.venv` on port 8080 (unit `vitalsigns-server`, from the template `deploy/vitalsigns-server.service`) |
| Public | none: LAN only |
| Env file | **none yet.** Add `EnvironmentFile=-/etc/vitalsigns.env` to the unit template and to the installed unit on 457 (`systemctl cat vitalsigns-server` to find it; back it up; `daemon-reload`). Ask Marc before changing the host's unit. Create `/etc/vitalsigns.env` empty, root:root 0600, before `pocketid-inbox install` (it refuses a missing file) |
| Prefix / client ID | `VITALSIGNS` / `vitalsigns` |
| Callback URL | `http://192.168.4.70:8080/auth/callback` (one) |
| Deploy | `scripts/update.sh` as its `CLAUDE.md` says |
| Tests | `python -m pytest` (install `requirements-dev.txt`); `tests/conftest.py` has a `server` fixture |
| Updater config | `/etc/design-uniformity/vitalsigns.toml` on 457 |
| Python | the venv: `authlib>=1.3,<2` and `requests` in `requirements.txt` |
| Group | **Ask Marc.** |

## Today

`server/auth.py`: the password is optional. `admin-password.hash` in the data folder (`_password_file()`); `enabled()` is whether it exists; no file means the admin pages are open. `set_password(data_dir, pw)`, `clear_password(data_dir)`, `secret_key(data_dir)`, `has_valid_token()` (Bearer tokens), `require_login()` with `OPEN_PREFIXES` (paths, not endpoints: `/static/`, `/pages/`, `/split/`, `/rotate/`, `/photos/`, `/api/agent/`, `/api/data/`, `/api/module/`, `/login`, ...), `_safe_next()`, `login()` (sets `session["admin"] = True`; a 1-second sleep, no lockout), `logout()` (`POST`), `template_flags()`. The server is built in `server/__init__.py` (`app.secret_key = auth.secret_key(data_dir)`). No CSP.

## The change

1. **Generation:** keep it beside the hash, in a small `auth.json` in the data folder (`{"gen": n, "sso_subs": [...]}`) rather than changing the hash file's format. `set_password` and `clear_password` bump `gen`. `login()` stores `session["gen"]`; `require_login()` treats a session as signed in only if `session["admin"]` and `session["gen"] == gen`.
2. **CSRF for the Pocket ID routes:** `csrf_token()` (as Docket's) as a template global, made at sign-in; `_csrf_ok()`; checked in `require_login()` for `POST /auth/sso/link` and `POST /settings/sso/unlink` only.
3. **"Single-password apps" in `00-COMMON.md`:** `sso_subs` in that `auth.json`; `OWNER = {"id": "owner", "name": "Vital Signs"}`; `find` only while `enabled()`; `link`, `current`, `sign_in` (factored out of `login()`); `init_sso(app, prefix="VITALSIGNS", app_name="Vital Signs", ...)`. **Open paths:** `OPEN_PREFIXES` matches by prefix, so don't add `/auth/sso` to it (that would open `/auth/sso/link` too). Let exactly `request.endpoint in du_auth.OPEN_ENDPOINTS` through instead. `clear_password` also empties `sso_subs`. Logout through `end_session_url`.
4. **Templates:** button on the login page, card under the password card in Settings (`sso_password_off=None`).
5. Design files, `[files]` lines on 457, `requirements.txt`, the unit template, an env example (`deploy/vitalsigns.env.example`, new), `CLAUDE.md`, as `00-COMMON.md` says.

## Tests

The common list, plus: an old session (no `gen`) is signed out after the deploy (expected: say so to Marc, once); `set_password` signs every session out; every `OPEN_PREFIXES` path (kiosk pages, agent API, e-ink, photos) still works with no session and SSO on; `/auth/sso/link` is not open; with no password the app is open as now and the button doesn't show; a database/config upgrade test if you touch storage the way `CLAUDE.md` asks.

## Then

Pocket ID (`00-COMMON.md` 6 and 7), LAN only:

```
sudo -n pocketid-app app vitalsigns --name "Vital Signs" --group <Marc's answer> \
    --public http://192.168.4.70:8080 --member marctew --prefix VITALSIGNS
```

`pocketid-inbox install --env /etc/vitalsigns.env --prefix VITALSIGNS --client-id vitalsigns --redirects "http://192.168.4.70:8080/auth/callback" --sealed /root/.pocketid-inbox/sealed.b64`.

Deploy, check (kiosk pages and the Pi agents still reporting), record and report as `00-COMMON.md` 8 to 10. Tell Marc everyone will be signed out once by the new generation.
