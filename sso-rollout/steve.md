# Spec: Pocket ID sign-in for Steve

Read `sso-rollout/00-COMMON.md` (in `marctew/design-uniformity`) and `APP-STANDARD.md` 14 first, and Docket's change once it's done (`docket.md`). This spec only adds what's particular to Steve.

**Size: small. Low value, so ask Marc first whether he wants it.** Steve's login only protects its log page (with undo), which is reachable on the LAN only: the tunnel routes `^/alexa$` and nothing else. The Alexa endpoint never changes. **Wait for Docket** unless Marc says otherwise.

## The app

| | |
|---|---|
| Repo | `marctew/steve`, live branch `main` |
| Host | LXC 997 (`steve`, 192.168.4.97), gunicorn from `/opt/steve/.venv` on port 8000, user `steve`, `--workers 1 --threads 32` |
| Public | only `https://steve.marctew.co.uk/alexa` (the Alexa skill). The login and callback are LAN only |
| Env file | `/etc/steve.env` |
| Prefix / client ID | `STEVE` / `steve` |
| Callback URL | `http://192.168.4.97:8000/auth/callback` (one) |
| Deploy | push to `main`, then `sudo scripts/update.sh --pull` on 997 |
| Tests | as its `CLAUDE.md` says |
| Updater config | `/etc/design-uniformity/steve.toml` on 997 |
| Python | the venv: `authlib>=1.3,<2` and `requests` in `requirements.txt` |
| Group | **Ask Marc.** |

## Today

`steve/auth.py`: the hash and generation live in the settings DB (`steve/settings.py`: `password_hash()`, `session_gen()`, `set_password_hash(h)` which bumps the generation; `_raw` and the `settings` table). `logged_in()`, `_log_in()` (sets `session["gen"]`), `csrf_token()`/`_csrf_ok()`, `lockout_keys()` (it counts the direct peer as well as `CF-Connecting-IP`), `from_home_network()`, `OPEN_ENDPOINTS` (includes `alexa`), `require_login()`, `login()` (about line 222), `logout()` (about line 277). No CSP is sent: don't add one.

## The change

"Single-password apps" in `00-COMMON.md`, shaped like Docket's:

1. **`steve/settings.py`:** `sso_subs()`, `add_sso_sub(sub)`, `clear_sso_subs()` on the `Settings` class, a JSON list under a new key next to the password key.
2. **`steve/auth.py`:** `OWNER = {"id": "owner", "name": "Steve"}`; `find` (only once a password is set), `link`, `current` (`OWNER if logged_in()`), `sign_in` calling `_log_in()`; `init_sso(app)` with `prefix="STEVE"`, `app_name="Steve"`, `csrf_ok=_csrf_ok`, `safe_next=_safe_next`, the settings page as `settings_endpoint`. `OPEN_ENDPOINTS |= du_auth.OPEN_ENDPOINTS`. `POST /settings/sso/unlink`. Logout through `end_session_url`.
3. **Templates:** button on the login page, the card under the password card in Settings (`sso_password_off=None`).
4. Design files, `[files]` lines on 997, `requirements.txt`, `deploy/steve.env.example`, `CLAUDE.md`, as `00-COMMON.md` says.

## Tests

The common list, plus: `/alexa` is untouched (its signature checks and answers exactly as before, with SSO on and off), and a request arriving through the tunnel to anything but `/alexa` still gets nothing (that's cloudflared's job, but the app mustn't depend on it: `/auth/callback` with `CF-Connecting-IP` set behaves like any other path).

## Then

Pocket ID (`00-COMMON.md` 6 and 7), LAN only:

```
sudo -n pocketid-app app steve --name "Steve" --group <Marc's answer> \
    --public http://192.168.4.97:8000 --member marctew --prefix STEVE
```

`pocketid-inbox install --env /etc/steve.env --prefix STEVE --client-id steve --redirects "http://192.168.4.97:8000/auth/callback" --sealed /root/.pocketid-inbox/sealed.b64`.

Deploy, check (including an Alexa request, or its test, still working), record and report as `00-COMMON.md` 8 to 10.
