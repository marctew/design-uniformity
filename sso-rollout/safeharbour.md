# Spec: Pocket ID sign-in for SafeHarbour

Read `sso-rollout/00-COMMON.md` (in `marctew/design-uniformity`) and `APP-STANDARD.md` 14 first, and Docket's change once it's done (`docket.md`). This spec only adds what's particular to SafeHarbour.

**Size: small.** A single-password app with a hash, a generation, CSRF and a CSP already. LAN only, so there's one callback URL. **Wait for Docket** unless Marc says otherwise.

**Ask Marc first whether he wants it at all.** SafeHarbour is the backup app, and recovery is the moment Pocket ID (or the network it's reached through) might be down. The password always keeps working, so it's safe either way, but the value is small for a LAN-only admin tool.

## The app

| | |
|---|---|
| Repo | `marctew/SafeHarbour`, live branch `main` |
| Host | LXC 464 (`safeharbour`, 192.168.4.91), gunicorn from `/opt/safeharbour/.venv` on port 8650, user `safeharbour`, unit with `ProtectSystem=strict` |
| Public | none: LAN only |
| Env file | `/etc/safeharbour.env` |
| Prefix / client ID | `SAFEHARBOUR` / `safeharbour` |
| Callback URL | `http://192.168.4.91:8650/auth/callback` (one) |
| Deploy | `sudo scripts/update.sh --pull` on 464. Never while a backup, check or restore is running (`/healthz` lists them as busy; `update.sh` refuses): wait, never `--force` |
| Tests | `.venv/bin/python -m pytest` (restic and rclone on the PATH) |
| Updater config | `deploy/design-uniformity.toml` in the repo and `/etc/design-uniformity/safeharbour.toml` on 464 |
| Python | the venv: `authlib>=1.3,<2` and `requests` in `requirements.txt` |
| Group | **Ask Marc.** Probably `homelab` (an admin tool, Marc only). |

## Today

`safeharbour/auth.py`: one password as an argon2 hash in `settings` (`admin.password_hash`), `auth.gen` (`_gen()`), `signed_in()` (`session["user"]` and the generation), `sign_in()`, `set_password(pw, keep_this_session=True)` (bumps the generation), `csrf_ok()`, `OPEN = {...}`, `init(app)` (the `before_request`), `setup()`, `login()`, `logout()`. `safeharbour/settings.py` has `get`, `set`, `set_many`. The CSP is in `safeharbour/web.py` (about line 90); `previews.py` has a separate `PDF_CSP` with `form-action 'none'`: leave that one alone. The password card is on Settings → System (`settings_page.py`). `recovery.py` (the recovery sheet) is behind a re-auth: check how it re-asks, and keep it asking for the **password** even for a Pocket ID session (say so in a test).

## The change

"Single-password apps" in `00-COMMON.md`, shaped like Docket's:

1. **`safeharbour/auth.py`:** `sso_subs` in `settings` as `auth.sso_subs` (a JSON list); `OWNER = {"id": "owner", "name": "SafeHarbour"}`; `find` (only once a password is set), `link`, `current`, and `sign_in` wrapping the existing one; `init_sso(app)` with `prefix="SAFEHARBOUR"`, `app_name="SafeHarbour"`, `csrf_ok=csrf_ok`, `safe_next=_safe_next`, the System tab as `settings_endpoint`. `OPEN |= du_auth.OPEN_ENDPOINTS`. `POST /settings/sso/unlink`. Logout through `end_session_url`.
2. **`safeharbour/web.py`:** `form_action_source("SAFEHARBOUR", app.config)` in the main CSP's `form-action` only.
3. **Templates:** button on the login page, the card under the password card on Settings → System (`sso_password_off=None`).
4. Design files, `[files]` lines (repo and host), `requirements.txt`, `deploy/safeharbour.env.example`, `CLAUDE.md`, as `00-COMMON.md` says.

## Tests

The common list, plus: `find` is `None` before setup; the recovery sheet's re-auth still wants the password after a Pocket ID sign-in; the PDF preview CSP is unchanged; `/api/v1/` tokens unaffected.

## Then

Pocket ID (`00-COMMON.md` 6 and 7), LAN only:

```
sudo -n pocketid-app app safeharbour --name "SafeHarbour" --group <Marc's answer> \
    --public http://192.168.4.91:8650 --member marctew --prefix SAFEHARBOUR
```

`pocketid-inbox install --env /etc/safeharbour.env --prefix SAFEHARBOUR --client-id safeharbour --redirects "http://192.168.4.91:8650/auth/callback" --sealed /root/.pocketid-inbox/sealed.b64`.

Deploy when nothing is running, check, record and report as `00-COMMON.md` 8 to 10. Marc checks by hand on the LAN address only.
