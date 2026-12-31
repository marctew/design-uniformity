#!/usr/bin/env python3
"""Checks for du_web.py: a small app with a login, tried the ways someone would try to get round it.

  python3 tools/check_du_web.py       needs flask
"""
import base64
import hashlib
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import flask  # noqa: E402
from werkzeug.middleware.proxy_fix import ProxyFix  # noqa: E402

import du_web  # noqa: E402

PEER, LAN = "192.168.4.122", "192.168.4.50"
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print(f"  {'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"  {detail!r}"))


def make(prefix="TEST", extra=None, **lock):
    app = flask.Flask("t")
    app.secret_key = "x"
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=0, x_proto=1, x_host=1)
    app.lockout = du_web.Lockout(**{"delay": 0, **lock})
    du_web.security_headers(app, prefix, extra)

    @app.get("/login")
    def page():
        return du_web.csrf_token()

    @app.post("/login")
    def login():
        if not du_web.csrf_ok():
            return "expired", 400
        with app.lockout.attempt(du_web.client_addr(PEER), flask.request.form.get("username")) as a:
            if a.wait:
                return du_web.too_many(a.wait), 429
            if flask.request.form["password"] == "broken":
                raise ValueError("the password file can't be read")
            a.right = flask.request.form["password"] == "right"
        return ("in", 200) if a.right else ("wrong", 401)

    @app.get("/setup")
    def setup():
        return "no" if du_web.from_outside(PEER) else "yes"

    @app.get("/own")
    def own():
        r = flask.Response("file")
        r.headers["Content-Security-Policy"], r.headers["Referrer-Policy"] = "sandbox", "no-referrer"
        return r

    def shown():
        return flask.Response('<script>1</script><script src="/x.js"></script>', mimetype="text/html")
    shown._du_display = True                      # what du_api's @display leaves on a page
    app.add_url_rule("/display/now", "display.now", shown)
    app.add_url_rule("/display/other", "other", lambda: "not a display page")

    @app.get("/framed")
    def framed():
        r = flask.Response("framed")
        r.headers["Content-Security-Policy"] = "frame-ancestors 'self'"
        return r
    return app


def guess(app, password="wrong", addr=LAN, user="", headers=None):
    c = app.test_client()
    env = {"REMOTE_ADDR": addr}
    token = c.get("/login", environ_base=env).text
    return c.post("/login", data={"password": password, "username": user, "csrf_token": token}, environ_base=env,
                  headers=headers or {}).status_code


print("The address")
check("a LAN address is itself", du_web.real_addr(LAN, None, PEER) == LAN)
check("a made-up header from the LAN is ignored", du_web.real_addr(LAN, "1.2.3.4", PEER) == LAN)
check("the connector's header is believed", du_web.real_addr(PEER, " 1.2.3.4 ", PEER) == "1.2.3.4")
check("the connector without one is itself", du_web.real_addr(PEER, " ", PEER) == PEER)
check("no connector set: never believed", du_web.real_addr("", "1.2.3.4", "") == "?" and du_web.real_addr(None, "1.2.3.4", None) == "?")

print("Lockout")
app = make()
check("five wrong ones, then locked even with the right one",
      [guess(app) for _ in range(5)] + [guess(app, "right")] == [401] * 5 + [429])
check("another address isn't", guess(app, "right", "192.168.4.51") == 200)
for name, headers in {"CF-Connecting-IP": lambda i: {"CF-Connecting-IP": f"203.0.113.{i}"},
                      "X-Forwarded-For": lambda i: {"X-Forwarded-For": f"203.0.113.{i}"},
                      "the connector in X-Forwarded-For": lambda i: {"X-Forwarded-For": PEER, "CF-Connecting-IP": f"203.0.113.{i}"}}.items():
    app = make()
    got = [guess(app, headers=headers(i)) for i in range(6)]
    check(f"a new {name} each time doesn't dodge it", got == [401] * 5 + [429], got)
app = make()
got = [guess(app, addr=PEER, headers={"CF-Connecting-IP": "203.0.113.1"}) for _ in range(6)]
check("through the tunnel it's the visitor who's locked", got[-1] == 429, got)
check("and not the next visitor", guess(app, "right", PEER, headers={"CF-Connecting-IP": "203.0.113.2"}) == 200)
app = make()
got = [guess(app, addr=f"192.168.4.{i}", user="Sam") for i in range(10, 16)]
check("one username from many addresses locks too", got == [401] * 5 + [429], got)
app = make()
got = [guess(app) for _ in range(4)] + [guess(app, "right")] + [guess(app) for _ in range(4)] + [guess(app, "right")]
check("a right one clears the count", got == ([401] * 4 + [200]) * 2, got)
app = make()
app.config["PROPAGATE_EXCEPTIONS"] = False
app.logger.disabled = True
got = [guess(app, "broken") for _ in range(7)] + [guess(app, "right")]
check("a check that breaks counts as nothing", got == [500] * 7 + [200] and not app.lockout._busy, got)
lock = du_web.Lockout(delay=0)
with lock.attempt("a") as a:
    pass
check("nor does one that's never answered", a.right is None and not lock._busy and not lock._failed)

clock = [1000.0]
with mock.patch.object(du_web.time, "monotonic", lambda: clock[0]):
    seen = []
    lock = du_web.Lockout(delay=0, on_lock=seen.append)

    def wrong(*keys):
        with lock.attempt(*keys) as a:
            if not a.wait:
                a.right = False
        return a.wait
    for _ in range(5):
        wrong("a")
    check("locked for 15 minutes, and logged once", 899 <= lock.wait("a") <= 901 and seen == ["a"], (lock.wait("a"), seen))
    wrong("a")
    clock[0] += 901
    check("then let back in", lock.wait("a") == 0 and wrong("a") == 0)
    lock.clear()
    for i in range(6):
        wrong("slow")
        clock[0] += 400
    check("wrong ones too far apart never lock", lock.wait("slow") == 0)
    for i in range(300):
        wrong(f"address {i}")
    clock[0] += 901
    wrong("last")
    check("old addresses are forgotten", list(lock._failed) == ["last"] and not lock._until, len(lock._failed))
    lock.clear()
    wrong("u" * 5000, "u" * 5000, None, "")
    check("a key is bounded, counts once, and blanks don't", {k: len(t) for k, t in lock._failed.items()} == {"u" * 200: 1})

lock, started, results = du_web.Lockout(delay=0), [], []
go, all_in = threading.Event(), threading.Barrier(31)


def parallel():
    all_in.wait()
    with lock.attempt("a") as a:
        if not a.wait:
            started.append(1)
            go.wait(10)
            a.right = False
    results.append(a.wait)


threads = [threading.Thread(target=parallel) for _ in range(30)]
[t.start() for t in threads]
all_in.wait()
until = time.time() + 10
while len(results) < 25 and time.time() < until:
    time.sleep(.01)
go.set()
[t.join() for t in threads]
check("30 guesses at once: only 5 are checked", len(started) == 5 and lock.wait("a") > 0 and not lock._busy, (len(started), lock._busy))
began = time.time()
with du_web.Lockout(delay=.2).attempt("a") as a:
    a.right = False
check("a wrong one waits before it's answered", time.time() - began >= .2)
check("the message", (du_web.too_many(900), du_web.too_many(1)) == ("Too many wrong passwords. Try again in 15 minutes.",
                                                                    "Too many wrong passwords. Try again in 1 minute."))

print("CSRF")
app = make()
c = app.test_client()
check("no session, no token", c.post("/login", data={"password": "right"}).status_code == 400)
token = c.get("/login").text
check("the same token each time", c.get("/login").text == token and len(token) >= 32)
send = lambda **k: c.post("/login", data={"password": "right", **k.pop("data", {})}, **k).status_code
check("none, a wrong one and one that isn't ASCII are refused",
      [send(), send(data={"csrf_token": "x"}), send(data={"csrf_token": "é"}), send(headers={"X-CSRF-Token": "\xe9"})] == [400] * 4)
check("as a field or a header", [send(data={"csrf_token": token}), send(headers={"X-CSRF-Token": token})] == [200, 200])

print("Where next= may go")
for bad in ("https://evil.example", "//evil.example", "/\t/evil.example", "\t//evil.example", "/\n/evil.example", "/\\evil.example",
            "\\\\evil.example", "javascript:alert(1)", "evil.example", "/a\r\nSet-Cookie: x=1", "///evil.example", "http://[", "/\x7f/x", "", None):
    check(f"not {bad!r}", du_web.safe_next(bad, "/home") == "/home", du_web.safe_next(bad, "/home"))
for good in ("/", "/a/b?c=d&e=//f#g", "/caf%C3%A9", "/two words"):
    check(f"{good!r} is fine", du_web.safe_next(good) == good)

print("The home network, for /setup")
c = make().test_client()
ask = lambda addr, **h: c.get("/setup", environ_base={"REMOTE_ADDR": addr}, headers={k.replace("_", "-"): v for k, v in h.items()}).text
check("a LAN address is", [ask(LAN), ask("127.0.0.1"), ask("fd00::1")] == ["yes"] * 3)
check("the tunnel, the internet and nonsense aren't", [ask(PEER), ask("8.8.8.8"), ask(""), ask("unix:"), ask("2a00::1")] == ["no"] * 5)
check("nor a LAN address with either Cloudflare header", [ask(LAN, CF_Connecting_IP=LAN), ask(LAN, CF_Ray="1")] == ["no"] * 2)

print("Headers")
app = make()
h = app.test_client().get("/login").headers
csp = h["Content-Security-Policy"]
check("all four", (h["X-Frame-Options"], h["X-Content-Type-Options"], h["Referrer-Policy"]) == ("DENY", "nosniff", "same-origin")
      and "default-src 'self'; " in csp and csp.endswith("frame-ancestors 'none'"), csp)
check("on a 404 too", "Content-Security-Policy" in app.test_client().get("/nothing").headers)
check("sign-in off: form-action is only this site", "form-action 'self';" in csp, csp)
app.config["TEST_OIDC_ISSUER"] = "https://id.example/x"
csp = app.test_client().get("/login").headers["Content-Security-Policy"]
check("sign-in on: Pocket ID is in form-action", "form-action 'self' https://id.example;" in csp, csp)
host = ["one.example"]
csp = make(extra={"img-src": "https://tile.example", "frame-src": lambda: host[0], "frame-ancestors": "https://ha.example"}
           ).test_client().get("/login")
check("extra sources are added, and frame-ancestors loses its 'none'",
      all(s in csp.headers["Content-Security-Policy"] for s in ("img-src 'self' data: https://tile.example;", "frame-src 'self' one.example",
          "frame-ancestors https://ha.example")) and "'none'" not in csp.headers["Content-Security-Policy"], csp.headers["Content-Security-Policy"])
check("and X-Frame-Options goes with it", "X-Frame-Options" not in csp.headers)
h = app.test_client().get("/own").headers
check("a page's own headers are left alone", (h["Content-Security-Policy"], h["Referrer-Policy"], h["X-Frame-Options"]) == ("sandbox", "no-referrer", "DENY"))
check("one that may be framed isn't refused", "X-Frame-Options" not in app.test_client().get("/framed").headers)

print("Display pages")
c = make(extra={"img-src": "https://tile.example"}).test_client()
h = c.get("/display/now").headers
one = "'sha256-" + base64.b64encode(hashlib.sha256(b"1").digest()).decode() + "'"
check("may be framed by anyone", h["Content-Security-Policy"].endswith("frame-ancestors *") and "X-Frame-Options" not in h, dict(h))
check("their one inline script runs, by its hash", f"script-src 'self' {one};" in h["Content-Security-Policy"], h["Content-Security-Policy"])
check("but there's nothing to send a form to", "form-action 'none';" in h["Content-Security-Policy"])
check("and the app's own sources are kept", "img-src 'self' data: https://tile.example;" in h["Content-Security-Policy"])
h = c.get("/display/other").headers
check("a page that only has the address isn't one", h["X-Frame-Options"] == "DENY" and "frame-ancestors 'none'" in h["Content-Security-Policy"], dict(h))

print("Without Flask")
with tempfile.TemporaryDirectory() as d:
    (Path(d) / "du_web.py").write_bytes((HERE / "du_web.py").read_bytes())
    code = """
import sys
sys.modules["flask"] = None                       # importing it fails, as where it isn't installed
import du_web
out = lambda *a: du_web.outside(*a)
assert du_web.real_addr("10.0.0.1", "1.2.3.4", "10.0.0.1") == "1.2.3.4"
assert [out("192.168.4.5", {}, "10.0.0.1"), out("10.0.0.1", {}, "10.0.0.1"), out("8.8.8.8", {}, None), out("", {}, None)] == [False, True, True, True]
assert out("192.168.4.5", {"cf-ray": "1"}, None) and out("192.168.4.5", {"CF-Connecting-IP": "x"}, None)
assert du_web.same_token("abc", "abc") and not du_web.same_token("", "") and not du_web.same_token("\u00e9", "abc") and not du_web.same_token(None, None)
assert du_web.safe_next("//evil") == "/" and du_web.too_many(61)
h = du_web.headers({"img-src": "https://a.example", "form-action": "https://id.example"})
assert h["X-Frame-Options"] == "DENY" and "form-action 'self' https://id.example;" in h["Content-Security-Policy"], h
assert "X-Frame-Options" not in du_web.headers({"frame-ancestors": "https://ha.example"})
with du_web.Lockout(delay=0).attempt("a") as a:
    a.right = True
try:
    du_web.csrf_token()
except RuntimeError as e:
    assert "Flask" in str(e)
else:
    raise SystemExit("csrf_token worked without Flask")
print("fine")
"""
    r = subprocess.run([sys.executable, "-c", code], cwd=d, capture_output=True, text=True)
    check("everything that doesn't need a request works", r.stdout.strip() == "fine", r.stderr[-400:])

print("In an app's folder")
with tempfile.TemporaryDirectory() as d:
    for pkg, files in {"with_auth": ("du_web.py", "du_auth.py"), "without": ("du_web.py",)}.items():
        (Path(d) / pkg).mkdir()
        (Path(d) / pkg / "__init__.py").touch()
        for f in files:
            (Path(d) / pkg / f).write_bytes((HERE / f).read_bytes())
        code = (f"import flask; from {pkg} import du_web; a = flask.Flask('a'); a.config['X_OIDC_ISSUER'] = 'https://id.example'; "
                "du_web.security_headers(a, 'X'); print(a.test_client().get('/').headers['Content-Security-Policy'])")
        r = subprocess.run([sys.executable, "-c", code], cwd=d, capture_output=True, text=True)
        check(f"{pkg}: starts" + (", with Pocket ID" if pkg == "with_auth" else ""),
              r.returncode == 0 and ("id.example" in r.stdout) == (pkg == "with_auth"), r.stderr[-300:] or r.stdout)

print(f"\n{passed} passed, {failed} failed")
sys.exit(bool(failed))
