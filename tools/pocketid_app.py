#!/usr/bin/env python3
"""Set an app up in Pocket ID: its group, its OIDC client and the client's secret (APP-STANDARD.md 14).

Runs on the Pocket ID LXC (707) as root, through claude-ops. It uses Pocket ID's admin API on 127.0.0.1:1411 with
the API key in /etc/pocket-id-admin.key (POCKET-ID-LXC.md 10). Python's standard library only.

  pocketid_app.py list
      Every client (its type, PKCE, callback and logout URLs, allowed groups, secrets) and every group with its
      people. The first thing to look at when someone gets "You are not allowed to access this service".

  pocketid_app.py app <id> --name "Muddy Paws" --group household --public https://muddypaws.marctew.co.uk \
          --lan http://192.168.4.76:8796 [--member marctew ...] [--prefix PAWS] [--logo-url URL] [--apply]
      A confidential client with the client ID <id>: both apps' /auth/callback, both /login as logout URLs, PKCE
      on, the app's address as its launch URL, and only the group allowed, which is made if it's new, with those
      people in it. The group is always given, never assumed: Marc chooses it for each app (APP-STANDARD 14:
      `household` for most, `homelab` for admin tools). Without --apply it only says what it would do.

  pocketid_app.py new-secret <id> [--apply]
      Another secret for the client (the old one keeps working until it's deleted on the client's page).

  pocketid_app.py seal <id> --to <public key file>
      The saved secret, encrypted for the app's LXC (RSA-OAEP, by openssl) and printed as base64; then the saved
      file is deleted. The public key comes from `pocketid_inbox.py start` on the app's LXC, and only that LXC
      can open what this prints (`pocketid_inbox.py install`). So the secret goes from 707 into /etc/<app>.env
      without anyone seeing it, Claude included (APP-STANDARD 14). There's no copy in Vaultwarden: if it's ever
      lost, new-secret makes another.

Run `app` again at any time: it adds what's missing and changes what's different, and never takes away a member,
a group, a URL or a secret. A client made by hand under another ID is found by its name. The secret is never
printed: it's written to /root/pocket-id-secrets/<id>, readable by root only, until `seal` hands it to the app.
Settings (for tests): POCKETID_URL, POCKETID_KEY_FILE, POCKETID_SECRETS_DIR.
"""
import argparse
import base64
import json
import os
import re
import secrets
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

URL = os.environ.get("POCKETID_URL", "http://127.0.0.1:1411").rstrip("/")
KEY_FILE = os.environ.get("POCKETID_KEY_FILE", "/etc/pocket-id-admin.key")
SECRETS_DIR = os.environ.get("POCKETID_SECRETS_DIR", "/root/pocket-id-secrets")
ISSUER = "https://auth.marctew.co.uk"
TIMEOUT = 15

# The fields a client update takes (OidcClientUpdateDto in v2.19). An update is the whole client: anything left out
# is reset, and isGroupRestricted false clears the allowed groups. So every update starts from the client as it is.
UPDATE_FIELDS = ("name", "description", "callbackURLs", "logoutCallbackURLs", "backchannelLogoutURL", "isPublic",
                 "pkceEnabled", "requiresReauthentication", "requiresPushedAuthorizationRequests", "skipConsent",
                 "launchURL", "isGroupRestricted", "accessTokenDurationMinutes", "refreshTokenDurationMinutes")


class Refused(Exception):
    """Pocket ID said no, or couldn't be reached: the message says which, in words."""


class PocketID:
    def __init__(self, url=URL, key=None):
        self.url = url
        if key is None:
            try:
                with open(KEY_FILE, encoding="utf-8") as f:
                    key = f.read().strip()
            except OSError as e:
                raise Refused(f"Can't read the API key in {KEY_FILE} ({e.strerror}). Make one in Pocket ID "
                              f"(Settings → API Keys) and save it there (POCKET-ID-LXC.md 10).") from None
        if not key:
            raise Refused(f"{KEY_FILE} is empty.")
        self.key = key

    def call(self, method, path, body=None, ok_404=False):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.url + path, data=data, method=method,
                                     headers={"X-API-Key": self.key, "Accept": "application/json",
                                              **({"Content-Type": "application/json"} if data else {})})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                raw = r.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            if e.code == 404 and ok_404:
                return None
            try:
                why = json.loads(e.read()).get("error") or ""
            except Exception:
                why = ""
            if e.code == 401:
                raise Refused(f"Pocket ID refused the API key in {KEY_FILE} (expired or deleted?). Make a new one "
                              "(POCKET-ID-LXC.md 10).") from None
            raise Refused(f"{method} {path}: Pocket ID answered {e.code}{': ' + why if why else ''}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise Refused(f"Can't reach Pocket ID at {self.url} ({getattr(e, 'reason', e)}). "
                          "Is it running (systemctl status pocket-id)?") from None

    def every(self, path, search=None):
        """All pages of a list endpoint."""
        out, page = [], 1
        while True:
            q = {"pagination[page]": page, "pagination[limit]": 100}
            if search:
                q["search"] = search
            r = self.call("GET", f"{path}?{urllib.parse.urlencode(q)}")
            out += r.get("data") or []
            pg = r.get("pagination") or {}
            if page >= (pg.get("totalPages") or 1):
                return out
            page += 1


# ---- reading --------------------------------------------------------------------------------------

def find_client(api, client_id, name=None):
    """The client with this ID, or else the only one with this name (a client made by hand has a random ID)."""
    c = api.call("GET", f"/api/oidc/clients/{urllib.parse.quote(client_id, safe='')}", ok_404=True)
    if c or not name:
        return c
    named = [c for c in api.every("/api/oidc/clients", search=name) if c.get("name", "").lower() == name.lower()]
    if len(named) > 1:
        raise Refused(f"There are {len(named)} clients called {name}. Delete the spare one, or name them apart.")
    return api.call("GET", f"/api/oidc/clients/{named[0]['id']}") if named else None


def find_group(api, name):
    for g in api.every("/api/user-groups", search=name):
        if g.get("name") == name:
            return api.call("GET", f"/api/user-groups/{g['id']}")
    return None


def find_user(api, username):
    for u in api.every("/api/users", search=username):
        if u.get("username", "").lower() == username.lower():
            return u
    raise Refused(f"There's nobody called {username} in Pocket ID.")


def active_secrets(client):
    return [s for s in ((client.get("credentials") or {}).get("secrets") or []) if s.get("isActive", True)]


# ---- the secret file ------------------------------------------------------------------------------

def save_secret(client_id, value):
    """Write the secret where only root can read it; an earlier one is kept beside it as <id>.old."""
    os.makedirs(SECRETS_DIR, mode=0o700, exist_ok=True)
    os.chmod(SECRETS_DIR, 0o700)
    path = os.path.join(SECRETS_DIR, client_id)
    if os.path.exists(path):
        os.replace(path, path + ".old")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(value)
    return path


def new_secret(api, client_id):
    created = api.call("POST", f"/api/oidc/clients/{urllib.parse.quote(client_id, safe='')}/secrets",
                       {"secret": secrets.token_urlsafe(48)})
    return save_secret(client_id, created["secret"])


# ---- app ------------------------------------------------------------------------------------------

def plan_app(api, a):
    """What `app` would do, as (steps, state): steps are sentences; state is what apply() needs."""
    steps = []
    group = find_group(api, a.group)
    people = [find_user(api, m) for m in a.member]
    if not group:
        steps.append(f"Make the group {a.group} ({a.group_name}).")
    have = {u["id"] for u in (group or {}).get("users") or []}
    adding = [u for u in people if u["id"] not in have]
    if adding:
        steps.append("Add " + ", ".join(u["username"] for u in adding) + f" to the group {a.group}.")

    client = find_client(api, a.id, a.name)
    callbacks = [a.public + "/auth/callback"] + ([a.lan + "/auth/callback"] if a.lan else [])
    logouts = [a.public + "/login"] + ([a.lan + "/login"] if a.lan else [])
    if not client:
        steps.append(f"Make the confidential client {a.id} ({a.name}) with PKCE, only for the group {a.group}: "
                     f"callbacks {' '.join(callbacks)}; logout {' '.join(logouts)}.")
        want = None
    else:
        if client["id"] != a.id:
            steps.append(f"(The client {a.name} was made by hand: its ID is {client['id']}, and stays so.)")
        want = {k: client.get(k) for k in UPDATE_FIELDS}
        want["credentials"] = {"federatedIdentities": (client.get("credentials") or {}).get("federatedIdentities") or []}
        for key, urls, what in (("callbackURLs", callbacks, "callback"), ("logoutCallbackURLs", logouts, "logout")):
            missing = [u for u in urls if u not in (client.get(key) or [])]
            if missing:
                want[key] = (client.get(key) or []) + missing
                steps.append(f"Add the {what} URL{'s' if len(missing) > 1 else ''} {' '.join(missing)}.")
        for key, words in (("isPublic", "Make the client confidential (it's public)."),
                           ("pkceEnabled", "Turn PKCE on."), ("isGroupRestricted", f"Only allow its groups.")):
            target = key != "isPublic"
            if bool(client.get(key)) != target:
                want[key] = target
                steps.append(words)
        if not client.get("launchURL"):
            want["launchURL"] = a.public
            steps.append(f"Set its launch URL to {a.public}.")
        if want == {**{k: client.get(k) for k in UPDATE_FIELDS}, "credentials": want["credentials"]}:
            want = None
    allowed = {g["id"] for g in (client or {}).get("allowedUserGroups") or []}
    if not group or group["id"] not in allowed:
        steps.append(f"Allow the group {a.group} to use the client.")
    if not client or not active_secrets(client):
        steps.append(f"Make its secret and save it in {os.path.join(SECRETS_DIR, a.id if not client else client['id'])}.")
    if a.logo_url and not (client or {}).get("hasLogo"):
        steps.append(f"Fetch its logo from {a.logo_url}.")
    if steps and steps[0].startswith("(The client") and len(steps) == 1:
        steps = []                    # only the note about its ID: nothing to do
    return steps, {"group": group, "adding": adding, "client": client, "want": want, "callbacks": callbacks,
                   "logouts": logouts}


def apply_app(api, a, st):
    done = []
    group = st["group"]
    if not group:
        group = api.call("POST", "/api/user-groups", {"friendlyName": a.group_name, "name": a.group})
        group = api.call("GET", f"/api/user-groups/{group['id']}")
        done.append(f"Made the group {a.group}.")
    if st["adding"]:
        ids = [u["id"] for u in group.get("users") or []] + [u["id"] for u in st["adding"]]
        api.call("PUT", f"/api/user-groups/{group['id']}/users", {"userIds": ids})
        done.append("Added " + ", ".join(u["username"] for u in st["adding"]) + f" to {a.group}.")

    client, secret_path = st["client"], None
    if not client:
        created = api.call("POST", "/api/oidc/clients", {
            "id": a.id, "name": a.name, "callbackURLs": st["callbacks"], "logoutCallbackURLs": st["logouts"],
            "isPublic": False, "pkceEnabled": True, "isGroupRestricted": True, "launchURL": a.public,
            "credentials": {"federatedIdentities": []}})
        if (created.get("createdSecret") or {}).get("secret"):      # Pocket ID's "make a secret with new clients"
            secret_path = save_secret(created["id"], created["createdSecret"]["secret"])
        client = api.call("GET", f"/api/oidc/clients/{created['id']}")
        done.append(f"Made the client {client['id']}.")
    elif st["want"]:
        api.call("PUT", f"/api/oidc/clients/{client['id']}", st["want"])
        client = api.call("GET", f"/api/oidc/clients/{client['id']}")
        done.append(f"Updated the client {client['id']}.")
    allowed = [g["id"] for g in client.get("allowedUserGroups") or []]
    if group["id"] not in allowed:
        api.call("PUT", f"/api/oidc/clients/{client['id']}/allowed-user-groups", {"userGroupIds": allowed + [group["id"]]})
        done.append(f"Allowed {a.group} to use it.")
    if not secret_path and not active_secrets(client):
        secret_path = new_secret(api, client["id"])
    if secret_path:
        done.append(f"Saved its secret in {secret_path} (root only).")
    if a.logo_url and not client.get("hasLogo"):
        body = {k: client.get(k) for k in UPDATE_FIELDS}
        body["credentials"] = {"federatedIdentities": (client.get("credentials") or {}).get("federatedIdentities") or []}
        body["logoUrl"] = a.logo_url
        try:
            api.call("PUT", f"/api/oidc/clients/{client['id']}", body)
            done.append("Fetched its logo.")
        except Refused as e:
            done.append(f"Couldn't fetch the logo ({e}); add it on the client's page instead.")
    return done, client


def env_lines(a, client):
    cid = client["id"] if client else a.id
    path = os.path.join(SECRETS_DIR, cid)
    redirects = " ".join([a.public + "/auth/callback"] + ([a.lan + "/auth/callback"] if a.lan else []))
    secret = (f"   <- from {path}: `seal {cid}` hands it over" if os.path.exists(path)
              else "   <- unchanged: the app has it already (new-secret makes another)")
    return [f"{a.prefix}_OIDC_ISSUER={a.issuer}",
            f"{a.prefix}_OIDC_CLIENT_ID={cid}",
            f"{a.prefix}_OIDC_CLIENT_SECRET={secret}",
            f"{a.prefix}_OIDC_REDIRECTS={redirects}"]


def seal(client_id, pubkey_file):
    """The saved secret, encrypted to the app's public key, as base64; the saved file goes once it's sealed."""
    path = os.path.join(SECRETS_DIR, client_id)
    if not os.path.isfile(path):
        raise Refused(f"There's no saved secret for {client_id} in {SECRETS_DIR}: it was handed over already, or "
                      f"never made here. `new-secret {client_id} --apply` makes one.")
    r = subprocess.run(["openssl", "pkeyutl", "-encrypt", "-pubin", "-inkey", pubkey_file, "-in", path,
                        "-pkeyopt", "rsa_padding_mode:oaep", "-pkeyopt", "rsa_oaep_md:sha256"],
                       capture_output=True)
    if r.returncode or not r.stdout:
        raise Refused(f"openssl couldn't seal it to {pubkey_file}: {r.stderr.decode(errors='replace').strip()[:200]}")
    os.remove(path)
    old = path + ".old"
    if os.path.exists(old):
        os.remove(old)
    return base64.b64encode(r.stdout).decode()


# ---- list -----------------------------------------------------------------------------------------

def show_list(api):
    out = ["Clients:"]
    for c in sorted(api.every("/api/oidc/clients"), key=lambda c: c.get("name", "").lower()):
        c = api.call("GET", f"/api/oidc/clients/{c['id']}")
        groups = ", ".join(g["name"] for g in c.get("allowedUserGroups") or []) or "none"
        out += [f"  {c['name']}  (ID {c['id']})",
                f"    {'public' if c.get('isPublic') else 'confidential'}, PKCE {'on' if c.get('pkceEnabled') else 'OFF'}, "
                f"{'only ' + groups if c.get('isGroupRestricted') else 'ANYONE in Pocket ID (no group limit)'}, "
                f"{len(active_secrets(c))} secret(s)",
                f"    callbacks: {' '.join(c.get('callbackURLs') or []) or 'none'}",
                f"    logout:    {' '.join(c.get('logoutCallbackURLs') or []) or 'none'}"]
    out.append("Groups:")
    for g in sorted(api.every("/api/user-groups"), key=lambda g: g.get("name", "")):
        g = api.call("GET", f"/api/user-groups/{g['id']}")
        people = ", ".join(u["username"] for u in g.get("users") or []) or "NOBODY (so nobody can use its apps)"
        out.append(f"  {g['name']}: {people}")
    return out


# ---- the command line -----------------------------------------------------------------------------

def _origin(value):
    value = value.rstrip("/")
    if not re.fullmatch(r"https?://[^/\s]+", value):
        raise argparse.ArgumentTypeError(f"{value} isn't an address like https://app.marctew.co.uk (no path)")
    return value


def _client_id(value):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,63}", value):
        raise argparse.ArgumentTypeError("the ID is the app's short name: lower-case letters, digits and dashes")
    return value


def main(argv=None, api=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    ap = sub.add_parser("app")
    ap.add_argument("id", type=_client_id)
    ap.add_argument("--name", required=True)
    ap.add_argument("--public", required=True, type=_origin)
    ap.add_argument("--group", required=True, type=_client_id,
                    help="the Pocket ID group allowed to use it: ask Marc (household for most apps, homelab for admin tools)")
    ap.add_argument("--group-name", help="the group's display name, if it's new (default: its name, capitalised)")
    ap.add_argument("--lan", type=_origin)
    ap.add_argument("--member", action="append", default=[])
    ap.add_argument("--prefix")
    ap.add_argument("--issuer", default=ISSUER)
    ap.add_argument("--logo-url")
    ap.add_argument("--apply", action="store_true")
    sp = sub.add_parser("new-secret")
    sp.add_argument("id")
    sp.add_argument("--apply", action="store_true")
    xp = sub.add_parser("seal")
    xp.add_argument("id")
    xp.add_argument("--to", required=True, help="the app LXC's public key file (pocketid_inbox.py start)")
    a = p.parse_args(argv)

    try:
        api = api or PocketID()
        if a.cmd == "list":
            print("\n".join(show_list(api)))
        elif a.cmd == "seal":
            print(seal(a.id, a.to))
        elif a.cmd == "new-secret":
            client = find_client(api, a.id)
            if not client:
                raise Refused(f"There's no client {a.id}.")
            if not a.apply:
                print(f"Would make another secret for {a.id} and save it in {os.path.join(SECRETS_DIR, a.id)}. "
                      "Run again with --apply.")
            else:
                print(f"Saved a new secret in {new_secret(api, client['id'])} (root only). The old one still works "
                      "until you delete it on the client's page in Pocket ID.")
        else:
            a.prefix = (a.prefix or a.id.replace("-", "_")).upper()
            a.group_name = a.group_name or a.group.replace("-", " ").title()
            steps, st = plan_app(api, a)
            if not steps:
                print(f"{a.name} is set up in Pocket ID already; nothing to change.")
                client = st["client"]
            elif not a.apply:
                print(f"{a.name} in Pocket ID: would\n" + "\n".join(f"  - {s}" for s in steps) +
                      "\nRun again with --apply to do it.")
                return 0
            else:
                done, client = apply_app(api, a, st)
                print("\n".join(done))
            print("\nFor the app's /etc/<app>.env (then restart the app):\n" + "\n".join(env_lines(a, client)))
    except Refused as e:
        print(f"Stopped: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
