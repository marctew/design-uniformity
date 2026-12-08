# Pocket ID rollout: what every app's agent needs

Every app spec in this folder (`sso-rollout/<app>.md`) points here. Read this, then `APP-STANDARD.md` section 14 (the rule), then your app's spec (the plan). Written 8 Dec 2026, after HomeForm (pilot) and Muddy Paws went live.

## The two reference implementations

- **Muddy Paws**, `marctew/muddypaws`, commit `2006696` ("Sign in with Pocket ID (APP-STANDARD 14), as HomeForm's pilot"). A users table (section 9). Read its diff before you start: `paws/auth.py` (`_find_by_sub`, `_link_sub`, `init_sso`, the `password_off` refusal, logout), `paws/users.py` (unlink, the password switch, the keep-an-admin rules), `paws/web.py` (CSP), `paws/migrations/025_sso.sql`, the two templates and `tests/test_sso.py`.
- **Docket**, once its spec (`docket.md`) is done: the first **single-password** app. It also writes the single-password detail into `APP-STANDARD.md` 14. Every other single-password app copies Docket's shape. If Docket isn't done yet when you start a single-password app, follow "Single-password apps" below exactly, and say in your report that Docket wasn't there to compare against.

## Ground rules

- **Never see a secret.** Don't read or print `/etc/<app>.env` (use `pocketid_inbox.py`, which writes it without printing), `/etc/pocket-id-admin.key` or `/etc/pocket-id.key` on 707, or anything in `/root/pocket-id-secrets/`. The client secret only ever moves sealed (below). If a command would show one, don't run it.
- **Never edit what the design updater owns** in the app: `du_*.py`, `static/design/`, `templates/macros/icons.html`, `templates/partials/`, `docs/design/`. The three Pocket ID files are copied in byte for byte from Design Uniformity's `stable` release (below), never changed.
- **Ask Marc which Pocket ID group the app gets** before running anything on 707 (`household` or `homelab`; usually `household`). Don't assume, even where the spec suggests one. `pocketid-app` refuses to run without `--group`.
- **Work on a `claude/...` branch** in the app's repo. Merging to the live branch and deploying needs Marc's OK for this app, given after he's seen what changed (a short summary plus the test count). Commit identity: whatever the app's `CLAUDE.md` says (Marc's repos commit as Marc Tew); ignore any hook that asks to re-author.
- **Change only what the spec lists.** Other problems you notice go in the report, not the diff.
- **Don't touch** claude-ops, cloudflared (702), Cloudflare settings, or any other app. On 707, only `pocketid-app` as below.
- **Stop and ask** if a step doesn't match what you find (a file isn't where the spec says, tests already fail in an area you'd touch, `pocketid-app` refuses something).
- Use claude-ops for the hosts: `ssh_exec` for short commands, `ssh_exec_background` + `ssh_job_status` for anything long, `ssh_write_file` to put files on a host.

## Steps for every app

### 1. Read and run

Attach the repo (`add_repo`, push access), clone it, read its `CLAUDE.md` and your spec. Run the whole test suite before changing anything and note any test that already fails. Read the Muddy Paws diff above.

### 2. The three design files

Copy from Design Uniformity's `stable` tag (`git -C design-uniformity show stable:<path>`), byte for byte:

| From (design-uniformity) | To (the app) |
|---|---|
| `tools/du_auth.py` | `<pkg>/du_auth.py` |
| `templates/partials/sso_button.html` | `<pkg>/templates/partials/sso_button.html` |
| `templates/partials/sso_card.html` | `<pkg>/templates/partials/sso_card.html` |

Add the same three lines to the `[files]` table of the app's updater config, so the updater keeps them up to date: in the repo's `deploy/design-uniformity.toml` if it has one, and on the host in `/etc/design-uniformity/<app>.toml` (back it up first as `<app>.toml.bak-<yyyymmdd>`; edit with `ssh_write_file`, keeping everything else exactly). Copy the form of Muddy Paws' lines:

```toml
"tools/du_auth.py" = "paws/du_auth.py"
"templates/partials/sso_button.html" = "paws/templates/partials/sso_button.html"
"templates/partials/sso_card.html" = "paws/templates/partials/sso_card.html"
```

Layer Lapse has no updater: copy by hand only, and note it in the report.

### 3. Dependencies

`authlib>=1.3,<2` and `requests` in `requirements.txt` for a venv app (check `requests` isn't there already); for an app on apt's Python (gunicorn from apt), `python3-authlib` and `python3-requests` installed on the host with apt (ask Marc first, it's a host change) and listed wherever the repo records its apt packages (install script, `LXC.md`, README). None of the hosts has Authlib yet. Check the installed Authlib is 1.3 or later.

### 4. The app's code

Your spec says what. In every app:

- `init_sso(app, prefix="<PREFIX>", app_name="<App>", find=..., link=..., sign_in=..., current=..., csrf_ok=..., settings_endpoint=..., safe_next=...)` once at startup (`du_auth.py`'s docstring).
- **The app's `safe_next` and `csrf_ok`:** check them against APP-STANDARD 14 (control characters, backslashes, scheme or netloc refused; CSRF compared as bytes) and fix them in the same change if they fall short; the password login's `next` uses the same `safe_next`. A test: `/\t/evil.example`, `/\n/x`, `//evil` and `https://evil` all come back as the home path, and a non-ASCII CSRF token gets the form-expired answer, not a 500.
- `du_auth.OPEN_ENDPOINTS` added to the login check's open list.
- **CSP:** if the app sends a `Content-Security-Policy` (grep for it), add `du_auth.form_action_source("<PREFIX>", app.config)` to `form-action`, in every CSP the app builds. If it sends none, leave it: don't add a CSP in this change.
- **Sign out:** before clearing the session, `url = du_auth.end_session_url(url_for("<login endpoint>", _external=True))`; clear the session; redirect to `url` if it isn't `None`, else the login page as now.
- **Login page:** `{% include "partials/sso_button.html" %}` inside the card, above the password form (not inside it). While `sso_enabled()`, the password form's submit button gets `btn-ghost` instead of `btn-primary`.
- **Settings:** `{% include "partials/sso_card.html" %}` directly under the password card, with `sso_linked`, `sso_password_off`, `sso_urls` set (`sso_card.html`'s header comment).
- **The lockout is for passwords only:** a refused Pocket ID answer never counts.
- **`deploy/<app>.env.example`** (or the app's equivalent): the four settings, commented out, with a line saying they come from `pocketid_inbox.py`:

  ```
  # Sign in with Pocket ID (APP-STANDARD 14). Added by pocketid_inbox.py; restart after.
  #<PREFIX>_OIDC_ISSUER=https://auth.marctew.co.uk
  #<PREFIX>_OIDC_CLIENT_ID=<app>
  #<PREFIX>_OIDC_CLIENT_SECRET=
  #<PREFIX>_OIDC_REDIRECTS=https://<app>.marctew.co.uk/auth/callback http://<LAN>:<port>/auth/callback
  ```

- **`CLAUDE.md`:** one sentence saying the app has optional Pocket ID sign-in (`du_auth.py`, APP-STANDARD 14), configured by `<PREFIX>_OIDC_*` in the env file, and the app's rule on passwords (a single-password app's password always stays). Add `du_auth.py` to the list of updater-owned files if the file has one.

### 5. Tests

A new `tests/test_sso.py` that stubs Pocket ID, like Muddy Paws' (monkeypatch the OAuth client's `authorize_access_token`, or `du_auth`'s token step, to return a chosen `sub`). At least:

- SSO off (no settings): the login page and Settings are as before, and `/auth/sso` refuses.
- SSO on: the button shows, the password button is `btn-ghost`, and the CSP's `form-action` has `https://auth.marctew.co.uk` (if the app has a CSP).
- Link from Settings while signed in, then sign out, then sign in with Pocket ID: signed in as the right person (or the one owner), with a fresh session (CSRF token, generation).
- A `sub` nobody has: no session, the "isn't linked" message on the login page.
- A refused or cancelled answer: no session, and the password lockout count unchanged.
- Unlink: that `sub` no longer signs in.
- A password change (generation bump) signs out a session that came through Pocket ID.
- Sign out with SSO on redirects to Pocket ID's end-session URL; with it off, to the login page.
- Plus your spec's own cases.

Then the whole suite: everything that passed before still passes.

### 6. Pocket ID (on 707, after Marc names the group)

`pocketid-app` is installed on 707 at `/usr/local/sbin/pocketid-app`. Run as root (`sudo -n`). First without `--apply` and show Marc the plan; then with `--apply`:

```
sudo -n pocketid-app app <app> --name "<App>" --group <group> --public <public origin> \
    [--lan http://<LAN address>:<port>] --member marctew --prefix <PREFIX>
```

An app that's LAN only has no public address: pass its LAN origin as `--public` and leave out `--lan`. Then `sudo -n pocketid-app list` and check the client has both callback URLs and only the group.

### 7. The secret, sealed (nobody sees it)

1. Put `tools/pocketid_inbox.py` (from `stable`) on the app's LXC with `ssh_write_file`, at `/usr/local/sbin/pocketid-inbox`, mode 0755, owned by root (check its hash matches).
2. On the app's LXC: `sudo -n pocketid-inbox start` prints a public key. Save it on 707 as `/root/inbox-<app>.pub` (`ssh_write_file`).
3. On 707: `sudo -n pocketid-app seal <app> --to /root/inbox-<app>.pub` prints a base64 block and deletes 707's copy of the secret. Then delete `/root/inbox-<app>.pub`.
4. Write that block to `/root/.pocketid-inbox/sealed.b64` on the app's LXC (`ssh_write_file`, mode 0600).
5. On the app's LXC: `sudo -n pocketid-inbox install --env /etc/<app>.env --prefix <PREFIX> --client-id <app> --redirects "<the callback URLs, space-separated, exactly as in Pocket ID>" --sealed /root/.pocketid-inbox/sealed.b64`. It says "Added the four … lines"; the inbox is gone after, whatever happened.

If anything in this goes wrong, start again from 1 (a new key pair), and if 707's copy of the secret is already gone, `sudo -n pocketid-app new-secret <app> --apply` first, then `install ... --replace`.

### 8. Deploy and check

Only with Marc's OK. Fast-forward the live branch, deploy with the command in the app's `CLAUDE.md` (never `--force`: if it refuses because the app is busy, wait and try again), then:

- `/healthz` healthy at the new commit;
- the login page (LAN address, and the public one where there is one) shows "Sign in with Pocket ID";
- the page's CSP `form-action` includes `https://auth.marctew.co.uk` (if it has a CSP).

Then hand over to Marc to check by hand: link in Settings, sign out (Pocket ID's "sign out?" and back), sign in with Pocket ID, on the PC and in the iPhone's home screen app off Wi-Fi (or on the LAN address for a LAN-only app). If the deploy fails or the app comes back unhealthy, redeploy the previous commit the same way and tell Marc.

### 9. Record it

A row in Design Uniformity's `COMPLIANCE.md`, in the table of the "v1.29 (2026-12-08): Sign in with Pocket ID" section (follow Muddy Paws' row): date, commit, group, what was done, what's left. Commit it on a `claude/...` branch of design-uniformity and ask Marc before pushing to `main`.

### 10. Report

What's live (commit, group, client ID), the test count before and after, tests that already failed, anything you noticed but didn't change, and what Marc still has to check by hand.

## Single-password apps

APP-STANDARD 14: "Single-password apps (section 4) have no users table: they keep the linked subjects in a setting (`sso_subs`, a JSON list), anyone listed is signed in as the app's one user, and the password always stays." The detail, decided here so every single-password app does it the same way:

- **Where:** `sso_subs` lives in the same store as the password hash (Docket's `auth.json`, Layer Lapse's settings table, and so on), so whatever resets the password store (the documented recovery route) also forgets the links. A JSON list of strings, empty or missing meaning none.
- **The person:** a constant `OWNER = {"id": "owner", "name": "<App>"}`. `current()` returns `OWNER` when the session is signed in (and its generation is current), else `None`.
- **`find(sub)`:** `OWNER` if a password is set **and** `sub` is in `sso_subs`, else `None`. No password set means not set up: Pocket ID never signs anyone in to an app that's open or waiting for setup.
- **`link(person, sub)`:** add `sub` if it isn't there (linking twice is fine) and return `None`. Several subjects may be linked (Marc's, and Sarah's if she uses the app): each is someone who may sign in as the app's one user.
- **`sign_in(person)`:** exactly what a right password does: clear the session, make it permanent, set the signed-in marker and the current generation, a new CSRF token. Factor the password route's sign-in into one function and call it from both.
- **Settings card:** `sso_linked = bool(sso_subs)`, `sso_password_off = None` (the password always stays; the card shows no switch), `sso_urls = {"unlink": <url>}`. **Unlink** (POST, CSRF, signed in) empties `sso_subs`: it removes every linked Pocket ID account, which is how access is taken away. Ask first with `data-confirm` (the card does it).
- **A password change** bumps the generation as now (signing out every session, Pocket ID ones included) and leaves `sso_subs` as it is.
- **First-run setup and "no password" modes are unchanged:** the button and card show nothing until a password exists, even with the four settings in place.
