# Spec: Pocket ID sign-in for Box Office

Read `sso-rollout/00-COMMON.md` (in `marctew/design-uniformity`) and `APP-STANDARD.md` 14 first. This spec only adds what's particular to Box Office.

**Size: small.** Box Office's sign-in was copied from Muddy Paws (its `CLAUDE.md` says so), and Muddy Paws already has Pocket ID. This is a port of Muddy Paws commit `2006696`, adjusted to Box Office's names. No other app depends on it, so it can run alongside the others.

## The app

| | |
|---|---|
| Repo | `marctew/BoxOffice`, live branch `main` |
| Host | LXC 459 (`boxoffice`, 192.168.4.77), gunicorn from apt on port 8797, user `boxoffice`, checkout `/opt/boxoffice` |
| Public | https://boxoffice.marctew.co.uk (tunnel) |
| Env file | `/etc/boxoffice.env` (the unit's `EnvironmentFile`) |
| Prefix / client ID | `BOXOFFICE` / `boxoffice` |
| Callback URLs | `https://boxoffice.marctew.co.uk/auth/callback http://192.168.4.77:8797/auth/callback` |
| Deploy | `sudo scripts/update.sh --pull` on 459 |
| Tests | `python -m pytest` from the repo root |
| Updater config | `deploy/design-uniformity.toml` in the repo and `/etc/design-uniformity/boxoffice.toml` on 459 |
| Python | apt (gunicorn from apt), so Authlib from apt: `python3-authlib`, `python3-requests` |
| Group | **Ask Marc.** Probably `household`: it's the film and TV request app the household uses. |

## Today

A users table (APP-STANDARD 9): `boxoffice/auth.py` has `current_user()`, `sign_in(user)`, `_csrf_ok()`, `_safe_next()`, `logout()`, `client_addr()` and `from_home_network()`; `boxoffice/users.py` has the users routes, password change, reset, roles and removal. Migrations are numbered in `boxoffice/migrations/` (the last is `012_clear_space.sql`). `boxoffice/web.py` builds the CSP (`form-action 'self'` at about line 141). Templates `login.html` and `settings.html`.

## The change

Do exactly what Muddy Paws' `2006696` did, mapped across:

1. **Migration `013_sso.sql`:** `oidc_sub`, `password_off`, the unique partial index (APP-STANDARD 14's SQL, as Muddy Paws' `025_sso.sql`).
2. **`boxoffice/auth.py`:** `OPEN_ENDPOINTS | du_auth.OPEN_ENDPOINTS`; `_find_by_sub(sub)` (not removed); `_link_sub(person, sub)` (refuses a `sub` someone else holds); `init_sso(app)` calling `du_auth.init_sso(app, prefix="BOXOFFICE", app_name="Box Office", find=_find_by_sub, link=_link_sub, sign_in=sign_in, current=current_user, csrf_ok=_csrf_ok, settings_endpoint=<Box Office's settings endpoint>, safe_next=_safe_next)`, called from `create_app`. The password route: after the password checks out, if `password_off` is set, refuse with "<Name> signs in with Pocket ID. Use the button above." (said only after a right password). `logout()` goes through `du_auth.end_session_url`.
3. **`boxoffice/users.py`:** `_admins_with_password` and the "Keep a password on at least one admin, so you can get in if Pocket ID is down." rule on turning `password_off` on, demoting and removing; an admin's password reset turns `password_off` off; removing someone sets `oidc_sub = NULL` in the same transaction; `POST /settings/sso/unlink` (clears `oidc_sub` and `password_off`) and `POST /settings/sso/password` (`on` = 1/0; turning it on only when `du_auth.came_via_sso()`).
4. **`boxoffice/web.py`:** `form-action 'self' {du_auth.form_action_source("BOXOFFICE", app.config)}` in every CSP the app builds (Muddy Paws had two: the main one and the map page's; check whether Box Office has more than one).
5. **Templates:** the button on `login.html` (password button `btn-ghost` while SSO is on), the card on `settings.html` under the password card with `sso_linked`, `sso_password_off`, `sso_urls`.
6. The design files, `[files]` lines, `deploy/boxoffice.env.example`, `CLAUDE.md`, as `00-COMMON.md` says.

## Tests

`tests/test_sso.py`, a port of Muddy Paws' 21 tests, plus the common list. Make sure it covers: the keep-an-admin rule in all three places (password off, demote, remove), a reset turning `password_off` off, removal clearing `oidc_sub`, `password_off` refused from a password session, a right password for a `password_off` account giving the Pocket ID message (and a wrong one giving the usual error), and the CSP on every page type that has its own.

## Then

Pocket ID setup (`00-COMMON.md` 6 and 7) with:

```
sudo -n pocketid-app app boxoffice --name "Box Office" --group <Marc's answer> \
    --public https://boxoffice.marctew.co.uk --lan http://192.168.4.77:8797 --member marctew --prefix BOXOFFICE
```

and `pocketid-inbox install --env /etc/boxoffice.env --prefix BOXOFFICE --client-id boxoffice --redirects "https://boxoffice.marctew.co.uk/auth/callback http://192.168.4.77:8797/auth/callback" --sealed /root/.pocketid-inbox/sealed.b64`.

Deploy, check, record and report as `00-COMMON.md` 8 to 10.
