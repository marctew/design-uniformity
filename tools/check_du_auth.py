#!/usr/bin/env python3
"""Checks for du_auth.py and its partials against a fake Pocket ID. Needs Flask, Authlib (1.3+) and requests.

  python3 tools/check_du_auth.py

The fake provider is a real OpenID Connect server on 127.0.0.1 (discovery, keys, token endpoint), so Authlib
does everything it does against Pocket ID: PKCE, the client secret, and every check on the ID token. The
"app" is a tiny Flask app with two people, using the real partials.
"""
import base64
import hashlib
import logging
import socket
import secrets
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from authlib.jose import JsonWebKey, jwt
from flask import Flask, abort, jsonify, render_template, request, session
from jinja2 import ChoiceLoader, FileSystemLoader
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.serving import make_server

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import du_auth  # noqa: E402

passed = failed = 0
CLIENT_ID, CLIENT_SECRET = "homeform-client", "s3cret"


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  ok   {name}")
    else:
        failed += 1
        print(f"  FAIL {name} {detail}")


# ---- the fake Pocket ID -------------------------------------------------------------------------
class FakeIdP:
    def __init__(self):
        self.key = JsonWebKey.generate_key("RSA", 2048, {"kid": "k1"}, is_private=True)
        self.evil = JsonWebKey.generate_key("RSA", 2048, {"kid": "k1"}, is_private=True)
        self.codes = {}
        self.token_calls = 0
        self.jwks_calls = 0
        app = Flask("fake_idp")

        @app.get("/.well-known/openid-configuration")
        def discovery():
            return jsonify(issuer=self.url, authorization_endpoint=f"{self.url}/authorize",
                           token_endpoint=f"{self.url}/token", jwks_uri=f"{self.url}/jwks",
                           end_session_endpoint=f"{self.url}/api/oidc/end-session",
                           id_token_signing_alg_values_supported=["RS256"],
                           code_challenge_methods_supported=["S256"])

        @app.get("/jwks")
        def jwks():
            self.jwks_calls += 1
            return jsonify(keys=[self.key.as_dict(is_private=False)])

        @app.post("/token")
        def token():
            self.token_calls += 1
            auth = request.authorization
            if not auth or auth.username != CLIENT_ID or auth.password != CLIENT_SECRET:
                return jsonify(error="invalid_client"), 401
            grant = self.codes.pop(request.form.get("code"), None)
            if not grant or request.form.get("redirect_uri") != grant["redirect_uri"]:
                return jsonify(error="invalid_grant"), 400
            verifier = request.form.get("code_verifier", "")
            want = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
            if grant["method"] != "S256" or want != grant["challenge"]:
                return jsonify(error="invalid_grant", error_description="PKCE"), 400
            now = int(time.time())
            claims = {"iss": self.url, "aud": CLIENT_ID, "sub": grant["sub"], "nonce": grant["nonce"],
                      "iat": now, "exp": now + 3600, "name": "Someone", "email": "x@example.com"}
            claims.update(grant["over"])
            claims = {k: v for k, v in claims.items() if v is not None}
            key = self.evil if grant["evil"] else self.key
            id_token = jwt.encode({"alg": "RS256", "kid": key.kid}, claims, key).decode()
            return jsonify(access_token="at", token_type="Bearer", expires_in=3600, id_token=id_token)

        logging.getLogger("werkzeug").setLevel(logging.ERROR)
        self.server = make_server("127.0.0.1", 0, app, threaded=True)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def issue(self, query, sub, evil=False, **over):
        """What Pocket ID does after the passkey: a code bound to this request's nonce and PKCE challenge."""
        q = {k: v[0] for k, v in query.items()}
        assert q["client_id"] == CLIENT_ID and q["response_type"] == "code" and "openid" in q["scope"].split()
        code = secrets.token_urlsafe(12)
        self.codes[code] = {"nonce": q["nonce"], "challenge": q["code_challenge"], "method": q["code_challenge_method"],
                            "redirect_uri": q["redirect_uri"], "sub": sub, "evil": evil, "over": over}
        return code


# ---- the app ------------------------------------------------------------------------------------
PEOPLE = {1: {"id": 1, "name": "Marc", "sub": "sub-marc"}, 2: {"id": 2, "name": "Sarah", "sub": None}}


def make_app(idp, configured=True, redirects=None):
    tmp = Path(tempfile.mkdtemp())
    (tmp / "login.html").write_text('<main>{% include "partials/sso_button.html" %}<form>password form</form></main>')
    (tmp / "settings.html").write_text('<main>{% include "partials/sso_card.html" %}</main>')
    app = Flask("app_under_test")
    app.secret_key = "test"
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=0, x_proto=1, x_host=1)      # as every app (APP-STANDARD 4)
    app.jinja_loader = ChoiceLoader([FileSystemLoader(str(tmp)), FileSystemLoader(str(ROOT / "templates"))])
    app.jinja_env.globals["csrf_token"] = lambda: session.setdefault("csrf", "tok")
    if configured:
        app.config.update(TEST_OIDC_ISSUER=idp.url, TEST_OIDC_CLIENT_ID=CLIENT_ID, TEST_OIDC_CLIENT_SECRET=CLIENT_SECRET,
                          TEST_OIDC_REDIRECTS=redirects or "https://homeform.test/auth/callback http://app.test/auth/callback")
    linked = []

    def find(sub):
        return next((p for p in PEOPLE.values() if p["sub"] == sub), None)

    def link(person, sub):
        linked.append((person["id"], sub))
        person["sub"] = sub

    def sign_in(person):
        session.clear()
        session["uid"] = person["id"]

    def current():
        return PEOPLE.get(session.get("uid"))

    @app.get("/login", endpoint="auth.login")
    def login():
        return render_template("login.html", next="/home")

    @app.get("/settings", endpoint="settings")
    def settings():
        me = current()
        if not me:
            abort(401)
        return render_template("settings.html", sso_linked=bool(me["sub"]), sso_password_off=False,
                               sso_urls={"unlink": "/unlink", "password_off": "/pwoff"})

    du_auth.init_sso(app, prefix="TEST", app_name="HomeForm", find=find, link=link, sign_in=sign_in,
                     current=current, settings_endpoint="settings")
    app.linked = linked
    return app


def client(app, base="http://app.test"):
    """A test client whose requests come in on `base` (scheme and host), as ProxyFix would give them."""
    u = urlparse(base)
    c = app.test_client()
    c.environ_base.update({"HTTP_X_FORWARDED_HOST": u.netloc, "HTTP_X_FORWARDED_PROTO": u.scheme})
    return c


def begin(c, path="/auth/sso", next_url="/home", csrf="tok"):
    with c.session_transaction() as s:
        s["csrf"] = "tok"
    return c.post(path, data={"csrf_token": csrf, "next": next_url})


def query_of(resp):
    return parse_qs(urlparse(resp.headers["Location"]).query)


def callback(c, q, code):
    return c.get("/auth/callback", query_string={"code": code, "state": q["state"][0]})


def message(c):
    with c.session_transaction() as s:
        m = s.get(du_auth.MESSAGE)
    return m["text"] if m else None


def signed_in(c):
    with c.session_transaction() as s:
        return s.get("uid"), bool(s.get(du_auth.VIA))


def reset_people():
    PEOPLE[1]["sub"], PEOPLE[2]["sub"] = "sub-marc", None


def main():
    idp = FakeIdP()
    app = make_app(idp)
    base = "http://app.test"

    print("signing in")
    c = client(app)
    r = begin(c)
    check("start redirects to Pocket ID", r.status_code == 302 and r.headers["Location"].startswith(idp.url + "/authorize"))
    q = query_of(r)
    check("asks for openid profile, with S256 PKCE and a nonce",
          q.get("scope") == ["openid profile"] and q.get("code_challenge_method") == ["S256"] and q.get("nonce"))
    check("callback is the request's own address", q["redirect_uri"] == [f"{base}/auth/callback"])
    r = callback(c, q, idp.issue(q, "sub-marc"))
    check("linked person is signed in and sent to next", r.status_code == 302 and r.headers["Location"].endswith("/home")
          and signed_in(c) == (1, True), f"{r.status_code} {r.headers.get('Location')} {signed_in(c)}")
    check("the code is good once", idp.codes == {})

    c = client(app)
    q = query_of(begin(c))
    r = callback(c, q, idp.issue(q, "sub-stranger"))
    check("unknown sub isn't signed in", signed_in(c) == (None, False))
    check("unknown sub is told to link", r.headers["Location"].endswith("/login")
          and message(c) == du_auth.NOT_LINKED.format(app="HomeForm"), message(c))
    page = c.get("/login").get_data(as_text=True)
    check("login page shows the message once", "linked to anyone in HomeForm" in page
          and "linked to anyone" not in c.get("/login").get_data(as_text=True))

    print("refusing bad answers")
    for name, kw in [("bad signature", {"evil": True}), ("wrong aud", {"aud": "someone-else"}),
                     ("old nonce", {"nonce": "an-old-nonce"}), ("expired token", {"exp": int(time.time()) - 3600, "iat": int(time.time()) - 7200}),
                     ("wrong issuer", {"iss": "https://evil.example"}), ("no sub", {"sub": None})]:
        c = client(app)
        q = query_of(begin(c))
        sub = kw.pop("sub", "sub-marc") if "sub" in kw else "sub-marc"
        code = idp.issue(q, sub, **kw)
        r = callback(c, q, code)
        check(f"{name}: not signed in, says so", signed_in(c) == (None, False) and message(c) == du_auth.BAD_ANSWER,
              f"{signed_in(c)} {message(c)}")

    c = client(app)
    q = query_of(begin(c))
    q2 = dict(q, code_challenge=["x" * 43])
    code = idp.issue(q2, "sub-marc")                      # a code bound to someone else's PKCE challenge
    callback(c, q, code)
    check("a code for another PKCE challenge is refused", signed_in(c) == (None, False) and message(c) == du_auth.BAD_ANSWER)

    c = client(app)
    q = query_of(begin(c))
    r = c.get("/auth/callback", query_string={"code": idp.issue(q, "sub-marc"), "state": "not-the-state"})
    check("wrong state: expired", signed_in(c) == (None, False) and message(c) == du_auth.EXPIRED, message(c))

    c = client(app)
    q = query_of(begin(c))
    with c.session_transaction() as s:
        s[du_auth.STATE] = dict(s[du_auth.STATE], t=s[du_auth.STATE]["t"] - du_auth.TTL - 1)
    callback(c, q, idp.issue(q, "sub-marc"))
    check("a callback over 10 minutes old: expired", signed_in(c) == (None, False) and message(c) == du_auth.EXPIRED)

    c = client(app)
    r = c.get("/auth/callback", query_string={"code": "x", "state": "y"})
    check("a callback nobody started: expired", message(c) == du_auth.EXPIRED and r.headers["Location"].endswith("/login"))

    c = client(app)
    q = query_of(begin(c))
    r = c.get("/auth/callback", query_string={"error": "access_denied", "state": q["state"][0]})
    check("cancelled at Pocket ID: back to login, no message", r.headers["Location"].endswith("/login") and message(c) is None)

    print("starting")
    c = client(app)
    r = begin(c, csrf="wrong")
    check("start without the CSRF token is refused", r.headers["Location"].endswith("/login") and message(c) == du_auth.FORM_EXPIRED)

    c = client(app)
    r = begin(c, next_url="//evil.example/x")
    q = query_of(r)
    r = callback(c, q, idp.issue(q, "sub-marc"))
    check("next can't leave the app", r.headers["Location"] in ("/", "http://app.test/"), r.headers["Location"])

    # Browsers and Werkzeug drop tabs and newlines, so "/\t/evil" would come out as "//evil"; a raw
    # newline in a Location header is a 500.
    for bad in ["/\t/evil.example", "/\n/x", "/\r/x", "/\\evil", "//evil", "https://evil", "javascript:x",
                "/\x7f/evil", " //evil", "", None]:
        check(f"default safe_next refuses {bad!r}", du_auth._safe_next(bad) == "/", du_auth._safe_next(bad))
    check("default safe_next keeps a path with a query", du_auth._safe_next("/settings?x=1") == "/settings?x=1")
    c = client(app)
    q = query_of(begin(c, next_url="/\t/evil.example"))
    r = callback(c, q, idp.issue(q, "sub-marc"))
    check("a tab in next doesn't make //evil.example", r.headers["Location"] in ("/", "http://app.test/"), r.headers["Location"])
    c = client(app)
    q = query_of(begin(c, next_url="/\n/x"))
    r = callback(c, q, idp.issue(q, "sub-marc"))
    check("a newline in next isn't a 500", r.status_code == 302 and r.headers["Location"] in ("/", "http://app.test/"),
          f"{r.status_code} {r.headers.get('Location')}")

    c = client(app)
    r = begin(c, csrf="tök€")
    check("a non-ASCII CSRF token is refused, not a 500", r.status_code == 302 and r.headers["Location"].endswith("/login")
          and message(c) == du_auth.FORM_EXPIRED, f"{r.status_code} {message(c)}")

    c = client(app, "http://192.168.4.79:8797")
    with c.session_transaction() as s:
        s["csrf"] = "tok"
    r = c.post("/auth/sso", data={"csrf_token": "tok"})
    check("an address that isn't registered is refused, naming the ones that are",
          r.headers["Location"].endswith("/login") and "isn't set up for this address" in (message(c) or "")
          and "https://homeform.test/auth/callback" in (message(c) or ""), message(c))

    c = client(app, "https://homeform.test")
    q = query_of(begin(c))
    check("through the tunnel, the callback is the https one", q["redirect_uri"] == ["https://homeform.test/auth/callback"])

    print("Pocket ID down")
    gone = FakeIdP()
    gone.server.shutdown()
    gone.server.server_close()
    down = make_app(gone)
    c = client(down)
    t0 = time.time()
    r = begin(c)
    check("unreachable: back to login, says to use the password", r.headers["Location"].endswith("/login")
          and message(c) == du_auth.UNREACHABLE and time.time() - t0 < du_auth.TIMEOUT + 2, message(c))

    hang = socket.socket()
    hang.bind(("127.0.0.1", 0))
    hang.listen(8)                                        # accepts connections, never answers
    stuck = make_app(type("Stuck", (), {"url": f"http://127.0.0.1:{hang.getsockname()[1]}"})())
    saved, du_auth.TIMEOUT = du_auth.TIMEOUT, 2
    c = client(stuck)
    t0 = time.time()
    begin(c)
    took = time.time() - t0
    du_auth.TIMEOUT = saved
    check("Pocket ID that never answers: gives up after the timeout", message(c) == du_auth.UNREACHABLE and took < 5,
          f"{took:.1f}s {message(c)}")
    hang.close()

    print("off")
    off = make_app(idp, configured=False)
    c = client(off)
    page = c.get("/login").get_data(as_text=True)
    check("no settings: the login page has no Pocket ID button", "Pocket ID" not in page and "password form" in page)
    r = begin(c)
    check("no settings: starting says it isn't set up", "isn't set up for this app" in (message(c) or ""))

    print("linking")
    reset_people()
    c = client(app)
    with c.session_transaction() as s:
        s["uid"], s["csrf"] = 2, "tok"
    page = c.get("/settings").get_data(as_text=True)
    check("unlinked card offers Link Pocket ID", "Link Pocket ID" in page and 'value="/settings"' in page)
    r = c.post("/auth/sso/link", data={"csrf_token": "tok", "next": "/settings"})
    q = query_of(r)
    r = callback(c, q, idp.issue(q, "sub-sarah"))
    check("linking stores the sub on the person who started it", app.linked[-1:] == [(2, "sub-sarah")])
    check("linking says so and goes back to Settings", r.headers["Location"].endswith("/settings")
          and message(c) == du_auth.LINKED and signed_in(c) == (2, True))
    page = c.get("/settings").get_data(as_text=True)
    check("linked card offers Unlink and the password switch", "Unlink" in page and "Turn the password off" in page
          and "Sign in with Pocket ID first" not in page and du_auth.LINKED in page)

    reset_people()
    c = client(app)
    with c.session_transaction() as s:
        s["uid"], s["csrf"] = 2, "tok"
    q = query_of(c.post("/auth/sso/link", data={"csrf_token": "tok", "next": "/settings"}))
    n = len(app.linked)
    callback(c, q, idp.issue(q, "sub-marc"))
    check("a sub someone else has isn't linked", len(app.linked) == n and PEOPLE[2]["sub"] is None
          and message(c) == du_auth.SOMEONE_ELSE.format(name="Marc"), message(c))

    c = client(app)
    with c.session_transaction() as s:
        s["uid"], s["csrf"] = 2, "tok"
    q = query_of(c.post("/auth/sso/link", data={"csrf_token": "tok", "next": "/settings"}))
    with c.session_transaction() as s:
        s["uid"] = 1                                     # someone else signed in on this browser meanwhile
    callback(c, q, idp.issue(q, "sub-sarah"))
    check("linking refuses if a different person is signed in by the end", len(app.linked) == n
          and message(c) == du_auth.SIGNED_OUT and PEOPLE[1]["sub"] == "sub-marc")

    c = client(app)
    r = c.post("/auth/sso/link", data={"csrf_token": "tok"})
    check("linking needs someone signed in", r.headers["Location"].endswith("/login") and "Location" in r.headers)

    print("keys and sign out")
    reset_people()
    old = idp.key
    idp.key = JsonWebKey.generate_key("RSA", 2048, {"kid": "k2"}, is_private=True)
    calls = idp.jwks_calls
    c = client(app)
    q = query_of(begin(c))
    callback(c, q, idp.issue(q, "sub-marc"))
    check("a new signing key is fetched once and accepted", signed_in(c) == (1, True) and idp.jwks_calls == calls + 1,
          f"{signed_in(c)} {idp.jwks_calls - calls}")
    idp.key = old

    with app.test_request_context(base_url=base):
        session[du_auth.VIA] = True
        url = du_auth.end_session_url("http://app.test/login")
        check("sign out after Pocket ID goes to its end-session endpoint",
              url and url.startswith(idp.url + "/api/oidc/end-session?") and f"client_id={CLIENT_ID}" in url
              and "post_logout_redirect_uri=http%3A%2F%2Fapp.test%2Flogin" in url, url)
    with app.test_request_context(base_url=base):
        check("sign out after a password sign-in stays in the app", du_auth.end_session_url("http://app.test/login") is None)

    check("form-action source is Pocket ID's origin", du_auth.form_action_source("TEST", {"TEST_OIDC_ISSUER": "https://auth.example/x/"}) == "https://auth.example")
    check("form-action source is empty while SSO is off", du_auth.form_action_source("NOPE") == "")

    print(f"\n{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
