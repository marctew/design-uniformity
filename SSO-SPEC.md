# Single sign-on: spec (draft 1, 8 Dec 2026; HomeForm pilot passed on the PC and the iPhone, 8 Dec)

One sign-in for Marc's apps, through **Pocket ID** (a self-hosted OpenID Connect provider that signs in with passkeys), and a shared client, `tools/du_auth.py`, that the design updater copies into each app. When this is agreed and HomeForm's pilot passes, it becomes `APP-STANDARD.md` section 14 and this file goes.

## 1. What it is, and what it isn't

- **Pocket ID checks who you are; each app still decides what you can do.** Every app keeps its own users table (or its single password), its roles, its `gen`, its 90-day session cookie, CSRF and `admin_required`. SSO only replaces the step where the app checks a password.
- **Optional per person (decided).** Someone whose account is linked to Pocket ID gets **Sign in with Pocket ID**. Someone who isn't (Sarah, for now) signs in with their username and password exactly as today. Nobody has to be set up in Pocket ID for an app to keep working.
- **Optional per app (decided).** An app with no Pocket ID settings in its env shows the login page it has today. Apps take SSO one at a time through `COMPLIANCE.md`.
- **Browsers only.** `/api/v1/` tokens (`API-STANDARD.md` 3), ingest device tokens (section 10), `/display/` and `/healthz` don't change.
- **Not single sign-out.** Signing out of one app doesn't sign you out of the others: each has its own cookie, and on iOS each home screen app has its own cookie jar too. Taking someone's access away everywhere is done in each app (section 7 below).

## 2. Pocket ID

- **Its own LXC**, built with the claude-ops new-container workflow: static IP from IPAM, then Pocket ID's release binary under systemd, as the `pocket-id` user, data in `/var/lib/pocket-id` (SQLite), settings in `/etc/pocket-id.env` (`chmod 600 root`). No Docker. It isn't a Flask app, so it isn't on the design updater and has no Design system card. Its own UI is left as it is.
- **Always at `https://auth.marctew.co.uk`, from home as well (decided).** Passkeys only work on an HTTPS origin, and every app's sign-in must agree on one issuer URL. So it goes through the cloudflared tunnel on LXC 702, and apps on the LAN reach it through the internet too. With the internet down, nobody can sign in with Pocket ID, but existing sessions carry on and passwords still work (section 6).
- **Zone rules** as `APP-STANDARD.md` 13: its own Cache Rule (`respect_origin`), and `auth.marctew.co.uk` added to the shared rule that keeps everything but `/static/` out of Cloudflare's cache. **No Cloudflare Access in front of it**: the apps' redirects and their server-to-server token calls have to reach it.
- **Boot order:** Control Panel starts it before the apps (it doesn't need Unraid).
- **Backups:** the LXC is in the PBS jobs like any other; Control Room already alerts on a failed one.
- **People:** Marc is Pocket ID's admin and its only user to begin with. Each person registers a passkey; Marc keeps one in Vaultwarden (it works where Bitwarden is the passkey provider, as on his PC) and one in the iPhone's iCloud Keychain, which is also his spare. A lost passkey is fixed with a one-time sign-in code from Pocket ID's admin page, then a new passkey.
- **One client per app** in Pocket ID: its name and logo, and its callback URLs (section 3). Each client is limited to a Pocket ID group (`homeform`, `docket`...), so who may use which app is one switch in one place. A person who isn't in an app's group is turned away by Pocket ID before the app sees them, with "You are not allowed to access this service": the first thing to check when someone sees that is that they're in the group (it caught Marc in the pilot).
- **Making a client:** Pocket ID's create form only has the name, type (Confidential) and callback URLs. The logout callback URLs, PKCE and allowed groups are on the client's own page after it's made. Copy the secret when it's shown; **Create new secret** there makes another.

## 3. In each app

### Settings

In `/etc/<app>.env`, next to the secret key (`APP-STANDARD.md` 3):

```
<APP>_OIDC_ISSUER=https://auth.marctew.co.uk
<APP>_OIDC_CLIENT_ID=...
<APP>_OIDC_CLIENT_SECRET=...
<APP>_OIDC_REDIRECTS=https://homeform.marctew.co.uk/auth/callback http://192.168.4.79:8797/auth/callback
```

Without all four, SSO is off and the app behaves as it does today. `deploy/<app>.env.example` lists them, commented out, with a line saying where they come from (the app's client in Pocket ID).

**Callback URLs.** The app builds its callback from the request (ProxyFix's `x_proto` and `x_host`, `APP-STANDARD.md` 4), so whoever came in on the LAN address goes back to the LAN address. It's used only if it's one of `<APP>_OIDC_REDIRECTS`; anything else gets a page saying which addresses are set up, so a stray hostname can't become a redirect. The same list goes in the app's client in Pocket ID. Plain `http://` LAN callbacks are allowed: the code they carry is useless without the client secret, and it's exchanged server to server over HTTPS.

### `tools/du_auth.py`

Copied in as `<app>/du_auth.py` by the updater (a new line in each app's `[files]`), never edited in the app. It holds the OpenID Connect side and nothing about the app's users:

- **Authlib 1.3 or later**, with `requests`: `python3-authlib` from apt (1.3.0 on Ubuntu 24.04), or `authlib>=1.3,<2` in the requirements of an app with a venv (HomeForm). Checked against 1.3.0 and 1.9. Authorization code flow, with a client secret and PKCE, scopes `openid profile`. The discovery document and signing keys are fetched on first use and cached in memory; a key the cache doesn't know makes it fetch once more.
- **The ID token is checked by Authlib**: signature, `iss`, `aud`, `exp` and the `nonce`. `state` and `nonce` live in the app's session cookie between the redirect and the callback, which `SameSite=Lax` sends back on the return. A callback is good for 10 minutes.
- **Only `sub` identifies someone.** The name and email Pocket ID sends are never used to find or link an account.
- **Routes**, in a blueprint `du_auth`. `du_auth.OPEN_ENDPOINTS` (start and callback) go in the app's open list; the link route goes through the app's login and CSRF check like any other:
  - `POST /auth/sso`: starts a sign-in. CSRF checked.
  - `POST /auth/sso/link`: starts linking the signed-in person's account. CSRF checked; only a signed-in person.
  - `GET /auth/callback`: finishes either, then calls the app (below).
- **The app tells it three things** when it calls `init_sso(app, find, link, sign_in)`:
  - `find(sub)`: the current person with that `sub`, or `None`.
  - `link(person, sub)`: store `sub` on that person; refuse if someone else has it.
  - `sign_in(person)`: the app's own sign-in, as from its password login (HomeForm's `auth.sign_in`).
- **Partials** in `templates/partials/`: `sso_button.html` for the login page, and `sso_card.html` for Settings (section 5). Messages for the person (a refused sign-in, a link made) are kept in the session and shown by whichever partial is on the next page, so the app's own login and Settings pages need no new message handling.
- **The CSP's `form-action` must include Pocket ID's origin.** Browsers apply `form-action` to where a form's redirect lands, so with `form-action 'self'` the **Sign in with Pocket ID** button and **Sign out** are silently blocked. `du_auth.form_action_source("<APP>")` gives the origin while SSO is set up (found building HomeForm's pilot, 8 Dec).
- **Every call to Pocket ID gives up after 10 seconds**, so a Pocket ID that hangs can't tie up the app's threads.
- **Tested** by `tools/check_du_auth.py` against a fake provider served on 127.0.0.1 (discovery, keys, a token endpoint that checks the client secret and PKCE): a good sign-in; a bad signature, the wrong `aud`, `iss` or `nonce`, an expired ID token, no `sub`, a code for another PKCE challenge; a wrong or expired `state`; a cancel; no CSRF token; an unsafe `next`; an unregistered callback address; Pocket ID down or hanging; SSO off; linking, someone else's `sub`, and a different person signed in by the end; a new signing key; and sign-out.

### The users table (section 9 apps)

A numbered migration:

```sql
ALTER TABLE users ADD COLUMN oidc_sub TEXT;                     -- Pocket ID's subject, once linked
ALTER TABLE users ADD COLUMN password_off INTEGER NOT NULL DEFAULT 0;  -- 1: only Pocket ID signs this person in
CREATE UNIQUE INDEX users_oidc_sub ON users (oidc_sub) WHERE oidc_sub IS NOT NULL;
```

### Single-password apps (section 4)

No users table, so the setting `sso_subs` (a JSON list) holds the linked Pocket ID subjects. Anyone listed is signed in as the app's one user. Linking is the same as below, from the password card in Settings. The password stays, as the way back in.

## 4. Signing in

The login page shows **Sign in with Pocket ID** (`btn-primary`, with the `lock` glyph) when SSO is on, then a divider, then the username and password form as it is today.

1. **Sign in with Pocket ID** posts to `/auth/sso`, which redirects to Pocket ID with `state`, `nonce` and the PKCE challenge. `next` goes in the session, through the same `_safe_next` check as the password login.
2. Pocket ID asks for a passkey (Face ID, Touch ID, or Bitwarden offering it), or goes straight through if it already has a session in this browser.
3. Back at `/auth/callback`, the app looks up `sub`:
   - **Linked to a current person:** signed in, `gen` and all, and sent to `next`. `session["via"] = "sso"`.
   - **Not linked:** no session, and the login page says "That Pocket ID account isn't linked to anyone in HomeForm yet. Sign in with your password, then link it in Settings."
   - **Linked to someone who's been removed:** can't happen; removing clears `oidc_sub` (section 7).

**Errors say what to do**, on the login page, never a traceback:

| What went wrong | What it says |
|---|---|
| Pocket ID can't be reached | "Couldn't reach Pocket ID, so it can't sign you in just now. Sign in with your password." |
| The callback is over 10 minutes old, or its `state` doesn't match | "That sign-in had expired. Try again." |
| The ID token fails a check | "Pocket ID's answer didn't check out, so you're not signed in. Try again." (and the reason in the journal, without the token) |
| The person cancelled at Pocket ID | Back to the login page, no message. |

**The lockout (section 9) is for passwords only.** A failed Pocket ID sign-in doesn't count against an address or a username: there's nothing to guess.

## 5. Linking, unlinking, passwords

A **Pocket ID** card in Settings, under the password card, for the signed-in person only. An admin can't link someone else: it would need their passkey.

- **Not linked:** "Sign in to HomeForm with your Pocket ID passkey instead of a password." and **Link Pocket ID**, which posts to `/auth/sso/link`. After Pocket ID, the callback checks that the same person is still signed in, stores `sub`, and flashes "Linked. Next time, sign in with Pocket ID." If that `sub` is already on someone else: "That Pocket ID account is already linked to <name>."
- **Linked:** "Linked to Pocket ID." with **Unlink** (inline confirm, `DESIGN-SPEC.md` 7.10), and a switch **Only sign in with Pocket ID** (`password_off`).
- **Only sign in with Pocket ID** stops the password working for that person; the password form then says "Marc signs in with Pocket ID." if they try. It can only be turned on from a Pocket ID session, so you've just shown it works. **At least one admin always keeps a password:** turning it on for the last admin who has one is refused with "Keep a password on at least one admin, so you can get in if Pocket ID is down."
- **Unlink** turns `password_off` back off first. If the person has never set a password (a section 9 app always has one, so this only matters if an app ever adds people through Pocket ID), unlinking is refused until they set one.
- A **reset by an admin** (section 9) also turns `password_off` off, so a reset password always works.

## 6. When Pocket ID or the internet is down

- Everyone already signed in stays signed in: the app's own 90-day cookie doesn't depend on Pocket ID.
- New sign-ins use passwords. Every app keeps at least one admin with a working password, and those passwords live in Vaultwarden.
- Control Panel and claude-ops don't depend on Pocket ID at all until they choose to.

## 7. Taking access away

- **From one app:** remove the person or reset their password there (section 9). Bumping `gen` signs them out at once. Removing also sets `oidc_sub = NULL` in the same transaction.
- **From everything new:** take them out of the app's group in Pocket ID, or disable their Pocket ID account. That stops new sign-ins everywhere, but **sessions already open keep going until they expire (up to 90 days)**, because the apps don't ask Pocket ID again. For someone who must be out at once, do the per-app step too.
- Re-checking with Pocket ID during a session (refresh tokens, back-channel logout) is left out on purpose: it would put Pocket ID in the path of every app, all the time. It can come later if it's ever needed.

## 8. Signing out

**Sign out** ends the app's session. If this session came from Pocket ID (`via == "sso"`), it then goes to Pocket ID's end-session endpoint with `client_id` and `post_logout_redirect_uri` (the app's login page; no ID token is kept, to keep the cookie small), so the next sign-in in this browser asks for a passkey again. Pocket ID asks "sign out?" and then returns to the login page (checked in the pilot, 8 Dec). The login pages must be the client's **logout callback URLs** in Pocket ID. Other apps stay signed in (section 1).

## 9. iOS and macOS

- **Safari tabs (iPhone and Mac):** the first app asks for a passkey; the next ones go through Pocket ID without asking while its session lasts.
- **iPhone home screen apps:** each has its own cookie jar, so each asks for a passkey once, then its own 90-day session covers it. The redirect to `auth.marctew.co.uk` shows inside the app with a small bar along the top and returns to the app on the callback.
- **Mac Dock web apps (Safari, Add to Dock):** also a cookie jar each. Not yet known whether the redirect to `auth.marctew.co.uk` stays in the web app or opens in Safari; the pilot finds out (section 10). If it opens in Safari, use those apps in a browser tab on the Mac.
- **Bitwarden as the passkey provider:** iPhone Settings → General → AutoFill & Passwords → Bitwarden on. On the Mac, the Bitwarden browser extension (or the app, where macOS offers it as a passkey provider).
- **Icons:** `PWA-ICONS.md` already says the app's own login must let `/static/` through; nothing changes.

## 10. Rollout

1. **Pocket ID LXC** (section 2): built, on the tunnel with the zone rules, in Control Panel's boot order and the PBS jobs. Marc's passkey registered and saved in Vaultwarden.
2. **`tools/du_auth.py`, the two partials and `check_du_auth.py`** in this repo, released as the next design version. Nothing changes in an app until its `[files]` gets the new line and its env gets the settings.
3. **HomeForm pilot:** the migration, `init_sso` in `auth.py`, the login page and the Settings card, with tests (a fake provider as in `check_du_auth.py`: sign in, unknown `sub`, link, unlink, `password_off`, the last-admin rule, removal clearing `oidc_sub`). Then on Marc's devices:
   - [x] Link from Settings, sign in with Pocket ID, sign out through Pocket ID's "sign out?" page and back to the login (Marc's PC, 8 Dec).
   - [x] The iPhone: the Bitwarden passkey didn't show there, so Marc added a second passkey for the phone (iCloud Keychain) from Pocket ID's account page; it signs in with that (8 Dec). Worth knowing for Sarah: a passkey per device is simpler than relying on Bitwarden's provider on iOS.
   - [x] HomeForm from the iPhone's home screen: the redirect stays in the app and comes back signed in, on Wi-Fi and on 4G (8 Dec).
   - [ ] HomeForm in a Safari tab on the Mac, then a second SSO app in the next tab goes straight through (once there is one).
   - [ ] HomeForm as a Mac Dock web app: does the redirect stay in the app?
   - [x] Away from home (phone on 4G). [ ] The LAN address.
   - [ ] A deploy and a restart: no sign-in loop, at most one more tap.
   - [ ] Pocket ID stopped: the password form still works and the button's error says so.
   - [ ] Sarah signs in with her password as before, and sees no Pocket ID card unless she opens Settings.
   - Found in the pilot and fixed: the CSP's `form-action` (section 3); `/etc/homeform.env` read only at start, so restart after editing it.
4. **Into `APP-STANDARD.md` as section 14**, and a `COMPLIANCE.md` table for it, then the other apps one at a time: Muddy Paws (section 9), then the single-password apps. Binge Stats keeps its viewer logins as they are until it's looked at on its own. claude-ops and Control Room last, by hand, if at all: they're how the lab is fixed when something's wrong, so they must never need Pocket ID.

## 11. Open questions

- **Mac Dock web apps:** answered by the pilot.
- **Should an app ever create people from Pocket ID** (someone in the `homeform` group with no account gets one as a member)? Not in draft 1: linking only. It would need the "never set a password" case in section 5.
- **Pocket ID's port and exact endpoint paths:** take them from its discovery document when it's built; nothing here depends on them.
