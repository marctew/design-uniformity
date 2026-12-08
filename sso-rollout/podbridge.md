# Spec: PodBridge — a proper password first, then Pocket ID

Read `sso-rollout/00-COMMON.md` (in `marctew/design-uniformity`) and `APP-STANDARD.md` 4 and 14 first, and Docket's change once it's done (`docket.md`). This spec only adds what's particular to PodBridge.

**Size: large, in two parts, each merged and deployed on its own.** Part A brings PodBridge's sign-in up to APP-STANDARD 4; part B is Pocket ID as Docket did it. **Part B waits for Docket.** Part A can start any time.

## The app

| | |
|---|---|
| Repo | `marctew/PodBridge`, live branch `main` |
| Host | LXC 456 (`podbridge`, 192.168.4.69), systemd unit `podbridge` (gunicorn, one worker; the scheduler runs in-process) on port 7330, checkout `/opt/podbridge`, venv `.venv` |
| Public | https://podbridge.marctew.co.uk (tunnel) |
| Env file | `/etc/podbridge.env` (`APP_PASSWORD`, `SECRET_KEY`, `ENCRYPTION_KEY`, ...; unprefixed) |
| Data | `/var/lib/podbridge/podbridge.db` (`DATABASE_PATH`) |
| Prefix / client ID | `PODBRIDGE` / `podbridge` |
| Callback URLs | `https://podbridge.marctew.co.uk/auth/callback http://192.168.4.69:7330/auth/callback` |
| Deploy | `sudo scripts/update.sh --pull` on 456 |
| Tests | `.venv/bin/python -m pytest` (no test touches the network) |
| Updater config | `/etc/design-uniformity/podbridge.toml` on 456 |
| Python | the venv: `authlib>=1.3,<2` and `requests` in `requirements.txt` |
| Group | **Ask Marc** (part B). |

## Today

`podbridge/auth.py`: the password is **`APP_PASSWORD` in `/etc/podbridge.env`, in plain text**, compared with `hmac.compare_digest` (`config.py` makes it required). It can only be changed by editing the env file and restarting. A signed-in session is just `session["auth"] = True`: there's **no generation**, so nothing can sign other sessions out short of changing `SECRET_KEY`. There is CSRF (`csrf_token()`, `_check_csrf()` on every POST) and a lockout (10 failures in 15 minutes per `CF-Connecting-IP` else `remote_addr`). `PUBLIC_ENDPOINTS`, `_require_login` (steps aside for `/api/v1/` and `/display/`), `login()`, `logout()` (`POST`), `init_app(app)`. No CSP. Settings (`templates/settings.html`) has no password card.

## Part A: the password, to APP-STANDARD 4

1. **Store a hash and a generation** in the app's database: a numbered migration if the app has a migrations mechanism (check how `podbridge.db` is versioned and follow it), with `password_hash`, `gen`, and (for part B) `sso_subs`, as rows in a settings-style table or a one-row `auth` table, whichever matches the app.
2. **Bootstrap from `APP_PASSWORD`:** at startup, if no hash is stored and `APP_PASSWORD` is set, store `generate_password_hash(APP_PASSWORD)` with `gen = 1`. After that the stored hash is the password and `APP_PASSWORD` is ignored. `config.py` stops requiring `APP_PASSWORD` (still requires `SECRET_KEY` and `ENCRYPTION_KEY`). If there's neither a hash nor `APP_PASSWORD`, every page says how to set one (`python -m podbridge set-password`, added, as Docket's): never open.
3. **Sign-in** checks the hash; the session gets `auth`, `gen` and the CSRF token; `_require_login` also needs `session["gen"] == gen`.
4. **A password card in Settings:** current password, new (at least 12 characters, as Docket), confirm; a change bumps `gen` and keeps this session signed in (sign it in again with the new generation).
5. **Don't read `/etc/podbridge.env`.** Once part A is live and Marc has signed in with his password and changed it in Settings (or confirmed the bootstrap worked), tell him he can delete the `APP_PASSWORD=` line himself; don't edit the file. Update `deploy/podbridge.env.example` to say `APP_PASSWORD` is only for the first start.
6. Tests: the bootstrap (hash stored, plain value never stored), sign-in with the hash, a change signing other sessions out, the generation check, wrong current password refused, `APP_PASSWORD` ignored once a hash exists, the lockout unchanged, `/api/v1/` and `/display/` unchanged.

Merge and deploy part A on its own (Marc's OK), check Marc can sign in, then part B.

## Part B: Pocket ID

"Single-password apps" in `00-COMMON.md`, shaped like Docket's: `sso_subs` from part A's store; `OWNER = {"id": "owner", "name": "PodBridge"}`; `find` (only once a hash exists), `link`, `current`, `sign_in` (factored out of `login()`); `init_sso(app, prefix="PODBRIDGE", app_name="PodBridge", ..., csrf_ok=<a wrapper returning _check_csrf's verdict without aborting>, login_endpoint="auth.login", settings_endpoint=<settings>, safe_next=safe_next)`; `PUBLIC_ENDPOINTS | du_auth.OPEN_ENDPOINTS`. Note `_require_login` checks CSRF on every POST **before** the open-endpoint check: `du_auth`'s `/auth/sso` must still get through it, which it will, as the button sends the token; check it in a test. `POST /settings/sso/unlink`; logout through `end_session_url`; button and card. Design files, `[files]` lines on 456, `requirements.txt`, env example, `CLAUDE.md`. Tests: the common list.

Pocket ID (`00-COMMON.md` 6 and 7):

```
sudo -n pocketid-app app podbridge --name "PodBridge" --group <Marc's answer> \
    --public https://podbridge.marctew.co.uk --lan http://192.168.4.69:7330 --member marctew --prefix PODBRIDGE
```

`pocketid-inbox install --env /etc/podbridge.env --prefix PODBRIDGE --client-id podbridge --redirects "https://podbridge.marctew.co.uk/auth/callback http://192.168.4.69:7330/auth/callback" --sealed /root/.pocketid-inbox/sealed.b64`.

Deploy, check (the scheduler still runs: a feed refresh after the restart), record and report as `00-COMMON.md` 8 to 10. The COMPLIANCE row covers both parts.
