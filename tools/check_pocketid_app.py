#!/usr/bin/env python3
"""Checks for pocketid_app.py against a fake Pocket ID admin API. Standard library only.

  python3 tools/check_pocketid_app.py

The fake is an HTTP server on 127.0.0.1 that behaves as Pocket ID v2.19's admin API does where it matters: the
X-API-Key header, paged and searchable lists, client IDs chosen by the caller, an update that replaces the whole
client (and clears its groups when isGroupRestricted is false), secrets made by the caller or by Pocket ID, and
logoUrl.
"""
import contextlib
import io
import json
import os
import re
import secrets
import stat
import sys
import tempfile
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
TMP = Path(tempfile.mkdtemp())
os.environ["POCKETID_KEY_FILE"] = str(TMP / "admin.key")
os.environ["POCKETID_SECRETS_DIR"] = str(TMP / "secrets")
KEY = "pid_" + secrets.token_hex(16)

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  ok    {name}")
    else:
        failed += 1
        print(f"  FAIL  {name}{': ' + detail if detail else ''}")


class Fake:
    """Pocket ID's state."""

    def __init__(self):
        self.users = {}
        self.groups = {}
        self.clients = {}
        self.auto_secret = False
        self.writes = 0
        for name in ["marctew", "sarah"] + [f"filler{i:03}" for i in range(120)]:     # more than one page of users
            uid = str(uuid.uuid4())
            self.users[uid] = {"id": uid, "username": name, "displayName": name.title()}

    def client_out(self, c):
        out = {k: v for k, v in c.items() if k not in ("groups", "secrets")}
        out["allowedUserGroups"] = [{"id": g, "name": self.groups[g]["name"]} for g in c["groups"]]
        out["credentials"] = {"secrets": [{"id": s["id"], "isActive": True} for s in c["secrets"]]}
        return out

    def group_out(self, g):
        return {**{k: v for k, v in g.items() if k != "users"}, "users": [self.users[u] for u in g["users"]]}


FAKE = Fake()
FIELDS = ("name", "description", "callbackURLs", "logoutCallbackURLs", "backchannelLogoutURL", "isPublic",
          "pkceEnabled", "requiresReauthentication", "requiresPushedAuthorizationRequests", "skipConsent", "launchURL",
          "isGroupRestricted", "accessTokenDurationMinutes", "refreshTokenDurationMinutes")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body=None):
        raw = json.dumps(body).encode() if body is not None else b""
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def paged(self, items, q):
        search = (q.get("search") or [""])[0].lower()
        if search:
            items = [i for i in items if search in json.dumps(i).lower()]
        limit = int((q.get("pagination[limit]") or ["20"])[0])
        page = int((q.get("pagination[page]") or ["1"])[0])
        pages = max(1, -(-len(items) // limit))
        self.send(200, {"data": items[(page - 1) * limit:page * limit],
                        "pagination": {"totalPages": pages, "totalItems": len(items), "currentPage": page,
                                       "itemsPerPage": limit}})

    def handle_any(self, method):
        if self.headers.get("X-API-Key") != KEY:
            return self.send(401, {"error": "You are not signed in"})
        url = urlparse(self.path)
        q = parse_qs(url.query)
        parts = [unquote(p) for p in url.path.strip("/").split("/")]
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"null")
        if method != "GET":
            FAKE.writes += 1
        f = FAKE
        if parts == ["api", "users"]:
            return self.paged(list(f.users.values()), q)
        if parts == ["api", "user-groups"] and method == "GET":
            return self.paged([{k: v for k, v in g.items() if k != "users"} for g in f.groups.values()], q)
        if parts == ["api", "user-groups"] and method == "POST":
            gid = str(uuid.uuid4())
            f.groups[gid] = {"id": gid, "name": body["name"], "friendlyName": body["friendlyName"], "users": []}
            return self.send(201, f.group_out(f.groups[gid]))
        if parts[:2] == ["api", "user-groups"] and len(parts) >= 3:
            g = f.groups.get(parts[2])
            if not g:
                return self.send(404, {"error": "Record not found"})
            if len(parts) == 3:
                return self.send(200, f.group_out(g))
            if parts[3] == "users" and method == "PUT":
                g["users"] = list(dict.fromkeys(body["userIds"]))
                return self.send(200, f.group_out(g))
        if parts == ["api", "oidc", "clients"] and method == "GET":
            return self.paged([f.client_out(c) for c in f.clients.values()], q)
        if parts == ["api", "oidc", "clients"] and method == "POST":
            cid = body.get("id") or str(uuid.uuid4())
            if cid in f.clients:
                return self.send(400, {"error": "Client ID already in use"})
            c = {k: body.get(k) for k in FIELDS}
            c.update(id=cid, hasLogo=False, groups=[], secrets=[])
            c["pkceEnabled"] = bool(c["isPublic"] or c["pkceEnabled"])
            f.clients[cid] = c
            out = f.client_out(c)
            if f.auto_secret and not c["isPublic"]:
                c["secrets"].append({"id": "s1", "value": "auto-" + secrets.token_hex(8)})
                out["credentials"] = f.client_out(c)["credentials"]
                out["createdSecret"] = {"id": "s1", "secret": c["secrets"][0]["value"]}
            return self.send(201, out)
        if parts[:3] == ["api", "oidc", "clients"] and len(parts) >= 4:
            c = f.clients.get(parts[3])
            if not c:
                return self.send(404, {"error": "Record not found"})
            if len(parts) == 4 and method == "GET":
                return self.send(200, f.client_out(c))
            if len(parts) == 4 and method == "PUT":
                if not body.get("name") or "credentials" not in body:
                    return self.send(400, {"error": "name and credentials are required"})
                for k in FIELDS:
                    c[k] = body.get(k)                   # the whole client: what's left out is reset
                c["pkceEnabled"] = bool(c["isPublic"] or c["pkceEnabled"])
                if not c["isGroupRestricted"]:
                    c["groups"] = []
                if body.get("logoUrl"):
                    c["hasLogo"] = True
                return self.send(200, f.client_out(c))
            if parts[4:] == ["allowed-user-groups"] and method == "PUT":
                c["groups"] = [g for g in body["userGroupIds"] if g in f.groups]
                return self.send(200, f.client_out(c))
            if parts[4:] == ["secrets"] and method == "POST":
                value = body.get("secret") or secrets.token_hex(16)
                c["secrets"].append({"id": f"s{len(c['secrets']) + 1}", "value": value})
                return self.send(201, {"id": c["secrets"][-1]["id"], "secret": value})
        return self.send(404, {"error": f"no route {method} {url.path}"})

    def do_GET(self):
        self.handle_any("GET")

    def do_POST(self):
        self.handle_any("POST")

    def do_PUT(self):
        self.handle_any("PUT")


def run(*argv):
    """pocketid_app.main with stdout and stderr caught: (exit code, everything it printed)."""
    import pocketid_app
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = pocketid_app.main(list(argv))
    return code, out.getvalue()


def secret_of(cid):
    return (TMP / "secrets" / cid).read_text()


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    os.environ["POCKETID_URL"] = f"http://127.0.0.1:{server.server_port}"
    import pocketid_app
    pocketid_app.URL = os.environ["POCKETID_URL"]
    f = FAKE
    paws = ["app", "muddypaws", "--name", "Muddy Paws", "--group", "household", "--public", "https://muddypaws.marctew.co.uk",
            "--lan", "http://192.168.4.76:8796", "--member", "marctew", "--prefix", "PAWS"]

    print("The API key")
    code, out = run("list")
    check("no key file: stops and says where the key goes", code == 1 and "admin.key" in out and "POCKET-ID-LXC.md 10" in out, out)
    Path(os.environ["POCKETID_KEY_FILE"]).write_text("pid_wrong\n")
    code, out = run("list")
    check("a refused key: says it was refused, not a stack trace", code == 1 and "refused the API key" in out, out)
    Path(os.environ["POCKETID_KEY_FILE"]).write_text(KEY + "\n")
    code, out = run("list")
    check("the right key: lists (nothing yet)", code == 0 and "Clients:" in out and "Groups:" in out, out)

    print("A new app")
    code, out = run(*paws)
    check("without --apply it only says what it would do", code == 0 and "would" in out and f.writes == 0, out)
    check("  ...and says to run it again with --apply", "--apply" in out)
    code, out = run(*paws[:-2], "--member", "nobody-here", "--apply")
    check("an unknown member stops it before anything is made", code == 1 and "nobody-here" in out and f.writes == 0, out)
    code, out = run(*paws, "--apply")
    check("--apply makes it", code == 0, out)
    c = f.clients.get("muddypaws")
    check("the client ID is the app's short name", c is not None)
    c = c or {}
    check("confidential, with PKCE", c.get("isPublic") is False and c.get("pkceEnabled") is True)
    check("both callback URLs", c.get("callbackURLs") == ["https://muddypaws.marctew.co.uk/auth/callback",
                                                           "http://192.168.4.76:8796/auth/callback"], str(c.get("callbackURLs")))
    check("both logout URLs", c.get("logoutCallbackURLs") == ["https://muddypaws.marctew.co.uk/login",
                                                               "http://192.168.4.76:8796/login"])
    check("the launch URL is the public address", c.get("launchURL") == "https://muddypaws.marctew.co.uk")
    g = next((g for g in f.groups.values() if g["name"] == "household"), {})
    check("the group, with Marc in it", g.get("friendlyName") == "Household" and
          [f.users[u]["username"] for u in g.get("users", [])] == ["marctew"])
    check("only that group may use it", c.get("isGroupRestricted") is True and c.get("groups") == [g.get("id")])
    path = TMP / "secrets" / "muddypaws"
    check("the secret is saved, readable by root only", path.is_file() and stat.S_IMODE(path.stat().st_mode) == 0o600
          and stat.S_IMODE(path.parent.stat().st_mode) == 0o700)
    check("  ...and is the secret Pocket ID has", path.is_file() and c["secrets"][0]["value"] == secret_of("muddypaws"))
    check("the secret is never printed", path.is_file() and secret_of("muddypaws") not in out)
    check("the env lines, with the app's prefix", "PAWS_OIDC_CLIENT_ID=muddypaws" in out and
          "PAWS_OIDC_ISSUER=https://auth.marctew.co.uk" in out and
          "PAWS_OIDC_REDIRECTS=https://muddypaws.marctew.co.uk/auth/callback http://192.168.4.76:8796/auth/callback" in out, out)
    check("  ...the secret's line points at the file", str(path) in out)

    print("Running it again")
    before, writes = secret_of("muddypaws"), f.writes
    code, out = run(*paws, "--apply")
    check("nothing to change, nothing written", code == 0 and "nothing to change" in out and f.writes == writes, out)
    check("  ...and the secret is the same", secret_of("muddypaws") == before and len(c["secrets"]) == 1)
    code, out = run(*paws[:-2], "--prefix", "PAWS", "--member", "sarah", "--apply")
    check("another member is added; Marc stays", [f.users[u]["username"] for u in g["users"]] == ["marctew", "sarah"], out)

    print("A client made by hand (HomeForm's pilot)")
    hid = str(uuid.uuid4())
    other = str(uuid.uuid4())
    f.groups[other] = {"id": other, "name": "family", "friendlyName": "Family", "users": []}
    f.clients[hid] = {**{k: None for k in FIELDS}, "id": hid, "name": "HomeForm", "description": "keep me",
                      "callbackURLs": ["https://homeform.marctew.co.uk/auth/callback", "https://old.example/cb"],
                      "logoutCallbackURLs": [], "isPublic": False, "pkceEnabled": False, "isGroupRestricted": True,
                      "accessTokenDurationMinutes": 60, "hasLogo": False, "groups": [other],
                      "secrets": [{"id": "s1", "value": "hand-made"}]}
    hf = ["app", "homeform", "--name", "HomeForm", "--group", "household", "--public", "https://homeform.marctew.co.uk",
          "--lan", "http://192.168.4.79:8797", "--member", "marctew"]
    code, out = run(*hf)
    check("it's found by name, not made again", code == 0 and "made by hand" in out and hid in out
          and "Make the confidential client" not in out, out)
    check("  ...and the plan names what's missing", "Turn PKCE on" in out and "http://192.168.4.79:8797/login" in out, out)
    code, out = run(*hf, "--apply")
    h = f.clients[hid]
    check("still one HomeForm client, under its own ID", code == 0 and sum(1 for x in f.clients.values() if x["name"] == "HomeForm") == 1
          and "homeform" not in f.clients, out)
    check("missing URLs are added; the others stay", h["callbackURLs"] == [
        "https://homeform.marctew.co.uk/auth/callback", "https://old.example/cb", "http://192.168.4.79:8797/auth/callback"],
        str(h["callbackURLs"]))
    check("PKCE on; the description and token time kept", h["pkceEnabled"] and h["description"] == "keep me"
          and h["accessTokenDurationMinutes"] == 60)
    check("household is added; the group it had stays", h["groups"] == [other, g["id"]], str(h["groups"]))
    check("its secret is left alone: no new one, no file", len(h["secrets"]) == 1 and not (TMP / "secrets" / hid).exists())
    check("  ...and the env lines use its real ID", f"HOMEFORM_OIDC_CLIENT_ID={hid}" in out, out)
    writes = f.writes
    code, out = run(*hf, "--apply")
    check("run again: nothing to change", code == 0 and "nothing to change" in out and f.writes == writes, out)

    print("Secrets")
    f.auto_secret = True
    code, out = run("app", "encore", "--name", "Encore", "--group", "homelab", "--public", "https://encore.marctew.co.uk", "--apply")
    e = f.clients.get("encore", {})
    check("Pocket ID's own new-client secret is the one saved, not a second", code == 0 and len(e.get("secrets", [])) == 1
          and secret_of("encore") == e["secrets"][0]["value"] and secret_of("encore") not in out, out)
    check("no LAN address: one callback, one logout", e.get("callbackURLs") == ["https://encore.marctew.co.uk/auth/callback"]
          and e.get("logoutCallbackURLs") == ["https://encore.marctew.co.uk/login"])
    check("the prefix defaults to the ID", "ENCORE_OIDC_CLIENT_ID=encore" in out, out)
    code, out = run("new-secret", "muddypaws")
    check("new-secret without --apply changes nothing", code == 0 and len(c["secrets"]) == 1 and "--apply" in out)
    old = secret_of("muddypaws")
    code, out = run("new-secret", "muddypaws", "--apply")
    check("new-secret --apply: another secret, saved; the old file kept as .old", code == 0 and len(c["secrets"]) == 2
          and secret_of("muddypaws") == c["secrets"][1]["value"] and (TMP / "secrets" / "muddypaws.old").read_text() == old, out)
    check("  ...not printed", secret_of("muddypaws") not in out)
    code, out = run("new-secret", "nope", "--apply")
    check("new-secret for no such client stops", code == 1 and "no client nope" in out, out)

    print("The handover: seal on 707, install on the app's LXC")
    import pocketid_inbox
    pocketid_inbox.INBOX = str(TMP / "inbox")
    env = TMP / "paws.env"
    env.write_text("# Paws\nPAWS_SECRET_KEY=keep-me\n")
    os.chmod(env, 0o600)
    pub = TMP / "pub.pem"
    pub.write_text(pocketid_inbox.start())
    check("start: a key pair in a 0700 inbox; prints only the public half", "PUBLIC KEY" in pub.read_text()
          and "PRIVATE" not in pub.read_text() and stat.S_IMODE((TMP / "inbox").stat().st_mode) == 0o700)
    want = secret_of("encore")
    code, sealed = run("seal", "encore", "--to", str(pub))
    sealed = sealed.strip()
    check("seal prints only the sealed secret", code == 0 and want not in sealed and len(sealed) > 300, sealed[:80])
    check("  ...and deletes the saved file", not (TMP / "secrets" / "encore").exists())
    code, out = run("seal", "encore", "--to", str(pub))
    check("seal again: nothing saved any more, says so", code == 1 and "handed over already" in out, out)
    (TMP / "inbox" / "sealed.b64").write_text(sealed)
    redirects = "https://encore.marctew.co.uk/auth/callback"
    msg = pocketid_inbox.install(str(env), "ENCORE", "encore", redirects, str(TMP / "inbox" / "sealed.b64"))
    text = env.read_text()
    check("install: the four lines, with the real secret", f"ENCORE_OIDC_CLIENT_SECRET={want}\n" in text and
          "ENCORE_OIDC_CLIENT_ID=encore\n" in text and f"ENCORE_OIDC_REDIRECTS={redirects}\n" in text
          and "ENCORE_OIDC_ISSUER=https://auth.marctew.co.uk\n" in text, text)
    check("  ...the rest of the file kept; its mode kept; a backup", text.startswith("# Paws\nPAWS_SECRET_KEY=keep-me\n")
          and stat.S_IMODE(env.stat().st_mode) == 0o600 and any(TMP.glob("paws.env.bak-*")))
    check("  ...the secret isn't in what it says; the inbox is gone", want not in msg and not (TMP / "inbox").exists())
    pocketid_inbox.start()
    (TMP / "inbox" / "sealed.b64").write_text(sealed)
    try:
        pocketid_inbox.install(str(env), "ENCORE", "encore", redirects, str(TMP / "inbox" / "sealed.b64"))
        ok = False
    except pocketid_inbox.Stop as e:
        ok = "already" in str(e)
    check("install again: stops, file unchanged, inbox still removed", ok and env.read_text() == text and not (TMP / "inbox").exists())
    pocketid_inbox.start()
    (TMP / "inbox" / "sealed.b64").write_text(sealed)          # sealed for the old key pair
    try:
        pocketid_inbox.install(str(env), "ENCORE", "encore", redirects, str(TMP / "inbox" / "sealed.b64"), replace=True)
        ok = False
    except pocketid_inbox.Stop as e:
        ok = "another key pair" in str(e)
    check("a secret sealed for another key pair doesn't open; nothing changes", ok and env.read_text() == text)
    run("new-secret", "encore", "--apply")
    newer = secret_of("encore")
    pub.write_text(pocketid_inbox.start())
    code, sealed = run("seal", "encore", "--to", str(pub))
    (TMP / "inbox" / "sealed.b64").write_text(sealed.strip())
    pocketid_inbox.install(str(env), "ENCORE", "encore", redirects, str(TMP / "inbox" / "sealed.b64"), replace=True)
    text = env.read_text()
    check("--replace: the new secret in place of the old, once, and the note once", f"ENCORE_OIDC_CLIENT_SECRET={newer}\n" in text
          and want not in text and text.count("ENCORE_OIDC_") == 4 and text.count("# Sign in with Pocket ID") == 1, text)
    code, out = run(*hf)
    check("a client whose secret isn't saved here: the env line says it's unchanged, names no file",
          "unchanged: the app has it" in out and "pocket-id-secrets" not in out and str(TMP / "secrets") not in out, out)

    print("The logo, the list and bad input")
    code, out = run(*paws, "--logo-url", "https://muddypaws.marctew.co.uk/static/brand/logo.svg", "--apply")
    check("--logo-url sets the logo, and only that", code == 0 and c["hasLogo"] and c["pkceEnabled"] and c["groups"]
          and c["description"] is None, out)
    f.groups["x"] = {"id": "x", "name": "empty", "friendlyName": "Empty", "users": []}
    f.clients["open"] = {**{k: None for k in FIELDS}, "id": "open", "name": "Open", "callbackURLs": [], "logoutCallbackURLs": [],
                         "isPublic": True, "pkceEnabled": True, "isGroupRestricted": False, "hasLogo": False, "groups": [], "secrets": []}
    code, out = run("list")
    check("list: each client with its groups and URLs", code == 0 and "Muddy Paws  (ID muddypaws)" in out and "only household" in out
          and "http://192.168.4.76:8796/login" in out, out)
    check("list: an unrestricted client and an empty group stand out", "ANYONE in Pocket ID" in out and "empty: NOBODY" in out)
    check("list: Sarah, found past the first page of users", "household: marctew, sarah" in out, out)
    check("a new group's display name defaults to its name, capitalised",
          any(x["name"] == "homelab" and x["friendlyName"] == "Homelab" for x in f.groups.values()))
    for bad, why in ((["app", "Muddy Paws", "--name", "x", "--group", "household", "--public", "https://a.b"], "an ID with a space"),
                     (["app", "x1", "--name", "x", "--group", "household", "--public", "https://a.b/login"], "an address with a path"),
                     (["app", "x1", "--name", "x", "--public", "https://a.b"], "no --group: it's always Marc's choice")):
        with contextlib.redirect_stderr(io.StringIO()):
            try:
                pocketid_app.main(bad)
                ok = False
            except SystemExit as ex:
                ok = ex.code == 2
        check(f"refuses {why}", ok)
    server.shutdown()
    print(f"\n{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
