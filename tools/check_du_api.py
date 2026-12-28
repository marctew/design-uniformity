#!/usr/bin/env python3
"""Checks for du_api.py's lockout key (CF-Connecting-IP only from the tunnel's connector) and its draft 4 parts (v1.11): app tokens and @standard("app"), per-action limits,
meta "inbound", wall-clock times sent in, the reopen rule, and webhook filters. Also that an app passing
nothing new (Binge Stats on v1.10) is unchanged: plain tokens, no "inbound" in meta, no limits.

  python3 tools/check_du_api.py          (needs Flask; any app's venv has it)

Prints one line per check and exits 1 if any fail. Run it before releasing a change to du_api.py.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from flask import Flask, jsonify  # noqa: E402

import du_api  # noqa: E402

failed = 0


def check(name, ok, detail=""):
    global failed
    print(("ok   " if ok else "FAIL ") + name + (f"  ({detail})" if detail and not ok else ""))
    failed += 0 if ok else 1


TOKENS = {
    "r": {"id": 1, "name": "Kitchen", "scope": "read"},
    "w": {"id": 2, "name": "HA", "scope": "write"},
    "a": {"id": 3, "name": "Muddy Paws", "scope": "write", "app": "muddy-paws"},
    "o": {"id": 4, "name": "Junk Drawer", "scope": "write", "actions": "add_task"},
    "oa": {"id": 5, "name": "An app's", "scope": "write", "app": "junk-drawer", "actions": ["add_task"]},
    "none": {"id": 6, "name": "Nothing", "scope": "write", "actions": ""},
    "in": {"id": 8, "name": "Postroom", "scope": "write", "app": "postroom", "actions": "inbound"},
    "ina": {"id": 9, "name": "Both", "scope": "write", "app": "postroom", "actions": "add_task,inbound"},
    "inx": {"id": 10, "name": "No app", "scope": "write", "actions": "inbound"},
    "wn": {"id": 7, "name": "Whole", "scope": "write", "actions": None},
}
now = [1_800_000_000.0]


def make(inbound=True, **kw):
    app = Flask(__name__)
    app.config["TESTING"] = True
    core = du_api.init_api(app, name="t", title="T", version="1", sha=lambda: "abc", accent="fuchsia", icon="/i",
                           time_zone=lambda: "Europe/London", check_token=TOKENS.get,
                           is_admin_session=lambda: False, csrf_ok=lambda: True, clock=lambda: now[0], **{"public": True, **kw})
    core.add_action("add_task", "Add a task", {"text": "str"})
    if inbound:
        core.add_action("notify", "Send a push", {"title": "str"}, limit="2/hour")
        core.add_inbound("task", {"title": "str", "due": "local?"})

    @app.get("/api/v1/meta")
    @du_api.standard("read")
    def meta():
        return jsonify(du_api.core().meta())

    @app.post("/api/v1/actions/<name>")
    @du_api.standard("write")
    def action(name):
        return du_api.core().over_limit(name) or jsonify(ok=True, who=du_api.identity().name)

    @app.put("/api/v1/inbound/items/<key>")
    @du_api.standard("app")
    def put(key):
        return jsonify(ok=True, app=du_api.identity().app, key=key)

    return app, core


app, core = make()
c = app.test_client()
H = lambda t: {"Authorization": f"Bearer {t}"}  # noqa: E731

# app tokens and @standard("app")
r = c.put("/api/v1/inbound/items/treatment-dog1", headers=H("a"))
check("an app token reaches an inbound route", r.status_code == 200 and r.json["app"] == "muddy-paws", r.data)
r = c.put("/api/v1/inbound/items/x", headers=H("w"))
check("a plain write token gets 403 there", r.status_code == 403 and r.json["code"] == "forbidden"
      and "app's own token" in r.json["error"], r.data)
check("a read token gets 403 there", c.put("/api/v1/inbound/items/x", headers=H("r")).status_code == 403)
check("no token gets 401 there", c.put("/api/v1/inbound/items/x").status_code == 401)
check("an app token is still a write token for actions",
      c.post("/api/v1/actions/add_task", headers=H("a")).status_code == 200)

# per-action limits
codes = [c.post("/api/v1/actions/notify", headers=H("w")).status_code for _ in range(3)]
check("a limited action allows its limit then 429", codes == [200, 200, 429], codes)
r = c.post("/api/v1/actions/notify", headers=H("w"))
check("the 429 has Retry-After and says when", r.headers.get("Retry-After") and "can go at" in r.json["error"], r.data)
check("the limit is per token", c.post("/api/v1/actions/notify", headers=H("a")).status_code == 200)
check("an unlimited action isn't counted",
      all(c.post("/api/v1/actions/add_task", headers=H("w")).status_code == 200 for _ in range(5)))
now[0] += 3601
check("the limit resets after its window", c.post("/api/v1/actions/notify", headers=H("w")).status_code == 200)
try:
    core.add_action("bad", "Bad", {}, limit="10 per hour")
    check("a malformed limit is refused", False)
except ValueError:
    check("a malformed limit is refused", True)

# meta
m = c.get("/api/v1/meta", headers=H("r")).json
check("meta lists inbound", m.get("inbound") == {"kind": "task", "fields": {"title": "str", "due": "local?"}}, m)
check("meta shows an action's limit", next(a for a in m["actions"] if a["name"] == "notify").get("limit") == "2/hour")
check("meta has no limit on unlimited actions", "limit" not in next(a for a in m["actions"] if a["name"] == "add_task"))

# an app passing nothing new is unchanged
app0, _ = make(inbound=False)
m0 = app0.test_client().get("/api/v1/meta", headers=H("r")).json
check("no inbound in meta when the app has none", "inbound" not in m0, m0)
check("tokens without 'app' still work", app0.test_client().post("/api/v1/actions/add_task", headers=H("w")).status_code == 200)

# the lockout key: CF-Connecting-IP only when the peer is the tunnel's connector (after v1.31)
import os  # noqa: E402

BAD = {"Authorization": "Bearer nope"}


def bad_tries(client, peer, ips):
    """One bad token per entry from TCP peer `peer`, each with that CF-Connecting-IP (None: no header)."""
    out = []
    for ip in ips:
        h = dict(BAD, **({"CF-Connecting-IP": ip} if ip else {}))
        out.append(client.get("/api/v1/meta", headers=h, environ_base={"REMOTE_ADDR": peer}).status_code)
    return out


os.environ.pop("DU_TUNNEL_PEER", None)
lc = make(inbound=False)[0].test_client()
codes = bad_tries(lc, "192.168.4.50", [f"203.0.113.{i}" for i in range(11)])
check("a LAN peer faking a new CF-Connecting-IP each try is still locked out", codes[9:] == [429, 429], codes)
check("the lockout is keyed on the LAN peer's own address",
      bad_tries(lc, "192.168.4.51", ["203.0.113.1"]) == [401]
      and bad_tries(lc, "192.168.4.50", [None]) == [429])
check("the connector's own requests aren't locked out by a LAN peer's",
      bad_tries(lc, "192.168.4.122", ["198.51.100.1"]) == [401])

tc = make(inbound=False)[0].test_client()
codes = bad_tries(tc, "192.168.4.122", ["198.51.100.7"] * 10)
check("through the connector the lockout is keyed on CF-Connecting-IP", codes[-1] == 429, codes)
check("another visitor through the connector isn't locked out",
      bad_tries(tc, "192.168.4.122", ["198.51.100.8", None]) == [401, 401])
check("a LAN peer claiming the locked visitor's address isn't locked", bad_tries(tc, "192.168.4.50", ["198.51.100.7"]) == [401])

os.environ["DU_TUNNEL_PEER"] = "10.0.0.5"
ec = make(inbound=False)[0].test_client()
codes = bad_tries(ec, "10.0.0.5", ["198.51.100.9"] * 10)
check("DU_TUNNEL_PEER is honoured", codes[-1] == 429 and bad_tries(ec, "10.0.0.5", ["198.51.100.10"]) == [401], codes)
codes = bad_tries(ec, "192.168.4.122", [f"198.51.100.{i}" for i in range(20, 30)])
check("with DU_TUNNEL_PEER set, the default address is just a LAN peer", codes[-1] == 429, codes)
os.environ.pop("DU_TUNNEL_PEER")

ic = make(inbound=False, tunnel_peer="10.0.0.6")[0].test_client()
codes = bad_tries(ic, "10.0.0.6", ["198.51.100.11"] * 10)
check("init_api(tunnel_peer=...) is honoured",
      codes[-1] == 429 and bad_tries(ic, "10.0.0.6", ["198.51.100.12"]) == [401], codes)

pc = make(inbound=False, public=False)[0].test_client()
check("API_PUBLIC=0 still refuses any request carrying CF-Connecting-IP, from the connector or not",
      bad_tries(pc, "192.168.4.122", ["198.51.100.1"]) == [403] and bad_tries(pc, "192.168.4.50", ["1.2.3.4"]) == [403])
check("API_PUBLIC=0 still serves the LAN", pc.get("/api/v1/meta", headers=H("r")).status_code == 200)

# times sent in
check("local time with a clock", du_api.local_time("2026-12-24 09:00") == ("2026-12-24", "09:00"))
check("local date alone is all day", du_api.local_time("2026-12-24") == ("2026-12-24", None))
for bad in ("2026-12-24T09:00:00Z", "24/12/2026", "2026-02-30", "2026-12-24 25:00", ""):
    try:
        du_api.local_time(bad)
        check(f"refuses {bad!r}", False)
    except ValueError as e:
        check(f"refuses {bad!r}", "YYYY-MM-DD" in str(e) or "real date" in str(e), str(e))
out = du_api.local_out("2026-07-01", "09:00", "Europe/London")
check("local_out gives UTC in summer", out == {"due": "2026-07-01 09:00", "due_at": "2026-07-01T08:00:00Z"}, out)
out = du_api.local_out("2026-12-24", None, "Europe/London")
check("local_out for all day", out == {"due": "2026-12-24", "due_at": "2026-12-24T09:00:00Z"}, out)

# keys and the reopen rule
check("a good key", du_api.valid_key("treatment-dog1-worming") and du_api.valid_key("a:b.c_d"))
check("bad keys", not any(du_api.valid_key(k) for k in ("", "has space", "slash/x", "x" * 101)))
check("done + later due reopens", du_api.reopens("done", ("2026-12-24", "09:00"), ("2027-03-18", "09:00")))
check("done + same due stays done", not du_api.reopens("done", ("2026-12-24", "09:00"), ("2026-12-24", "09:00")))
check("done + earlier due stays done", not du_api.reopens("done", ("2026-12-24", None), ("2026-12-01", None)))
check("open never 'reopens'", not du_api.reopens("open", ("2026-12-24", None), ("2027-01-01", None)))

# webhook filters
ev = {"type": "task.done", "source": {"app": "muddy-paws", "key": "k"}}
check("all events, any source", du_api.webhook_matches([], None, ev))
check("event type filter", not du_api.webhook_matches(["task.due"], None, ev))
check("source filter keeps its own", du_api.webhook_matches(["task.done"], "muddy-paws", ev))
check("source filter drops another app's", not du_api.webhook_matches([], "other", ev))
check("source filter drops events with no source", not du_api.webhook_matches([], "muddy-paws", {"type": "task.done"}))

# a token for some actions only (v2.2)
from werkzeug.datastructures import MultiDict  # noqa: E402


def make_old():
    """An app with a feed, a display page and an older route that checks scope for itself, as Binge Stats' do."""
    app, core = make()
    core.add_feed("today", "Today", 60)
    core.add_display("card", "Card", ["800x480"])
    core.add_events(["task.done"])

    @app.get("/api/v1/feeds/today")
    @du_api.standard("read")
    def feed():
        return jsonify(items=[])

    @app.post("/api/v1/items")
    def older():
        return jsonify(ok=du_api.identity().scope == "write")

    @app.get("/display/card")
    @du_api.display
    def card():
        return "<p>card</p>"
    return app, core


oapp, ocore = make_old()
o = oapp.test_client()
act = lambda name, t: o.post("/api/v1/actions/" + name, headers=H(t))  # noqa: E731
check("it can use the action it's for", act("add_task", "o").status_code == 200)
r = act("notify", "o")
check("and no other", r.status_code == 403 and r.json["code"] == "forbidden" and "add_task" in r.json["error"], r.data)
check("nor one that only starts the same", act("add_task2", "o").status_code == 403)
check("nor by going round the houses", all(o.post(p, headers=H("o")).status_code in (403, 404, 308) for p in (
    "/api/v1/actions/add_task/../notify", "/api/v1/actions/add_task%2F..%2Fnotify", "/api/v1/actions//notify", "/api/v1/actions/")))
check("nor read a feed", o.get("/api/v1/feeds/today", headers=H("o")).status_code == 403)
check("nor use an older route that checks scope itself", o.post("/api/v1/items", headers=H("o")).status_code == 403)
check("nor see a display page", o.get("/display/card", headers=H("o")).status_code == 403)
check("nor keep items here, even as an app's token", o.put("/api/v1/inbound/items/x", headers=H("oa")).status_code == 403)
check("it's still refused in the URL", o.post("/api/v1/actions/add_task?token=o").status_code == 400)
m = o.get("/api/v1/meta", headers=H("o"))
check("meta says what it can do, and nothing else", m.status_code == 200 and [a["name"] for a in m.json["actions"]] == ["add_task"]
      and not (m.json["feeds"] or m.json["displays"] or m.json["events"]) and "inbound" not in m.json, m.data)
check("an empty list allows nothing", act("add_task", "none").status_code == 403)
check("no list, or None, is a whole write token", act("notify", "w").status_code == 200 and act("notify", "wn").status_code == 200
      and o.post("/api/v1/items", headers=H("wn")).status_code == 200)
m = o.get("/api/v1/meta", headers=H("w")).json
check("and its meta is whole", len(m["actions"]) == 2 and m["feeds"] and m["displays"] and "inbound" in m, m)
form = lambda **kw: ocore.token_access(MultiDict([(k, x) for k, v in kw.items() for x in (v if isinstance(v, list) else [v])]))  # noqa: E731
check("the form: read, write, and anything else is read", [form(scope="read"), form(scope="write"), form(), form(scope="admin")]
      == [("read", None), ("write", None), ("read", None), ("read", None)])
check("the form: some actions, in the app's own order", form(scope="actions", actions=["notify", "add_task"]) == ("write", "add_task,notify"))
check("the form: ticks are ignored unless that's the access picked", form(scope="write", actions=["notify"]) == ("write", None))
for bad in ({"scope": "actions"}, {"scope": "actions", "actions": ["add_task", "wipe"]}):
    try:
        got = form(**bad)
        check(f"the form refuses {bad}", False, got)
    except ValueError as e:
        check(f"the form refuses {bad}", str(e).endswith("."))

# a token that can only keep its own items here (v2.6)
app, core = make_old()
c = app.test_client()
put = lambda t: c.put("/api/v1/inbound/items/x", headers=H(t)).status_code  # noqa: E731
check("an inbound token keeps its items here", put("in") == 200)
others = [c.post("/api/v1/actions/add_task", headers=H("in")).status_code, c.get("/api/v1/feeds/today", headers=H("in")).status_code,
          c.post("/api/v1/items", headers=H("in")).status_code, c.get("/display/card", headers=H("in")).status_code,
          c.get("/api/v1/inboundish", headers=H("in")).status_code]
check("and does nothing else", others == [403] * 5, others)
check("one that has an action as well does both", put("ina") == 200 and c.post("/api/v1/actions/add_task", headers=H("ina")).status_code == 200)
check("without an app it can't", put("inx") == 403)
check("a token for an action alone can't", put("oa") == 403)
m = c.get("/api/v1/meta", headers=H("in")).json
check("meta tells it about inbound, and no actions", "inbound" in m and not m["actions"] and not m["feeds"], m)
m = c.get("/api/v1/meta", headers=H("o")).json
check("and doesn't tell a token that can't use it", "inbound" not in m, m)
form = lambda **kw: core.token_access(MultiDict([(k, x) for k, v in kw.items() for x in (v if isinstance(v, list) else [v])]))  # noqa: E731
check("the form: inbound, for an app", form(scope="actions", actions=["inbound"], app="postroom") == ("write", "inbound"))
check("the form: with an action too", form(scope="actions", actions=["inbound", "add_task"], app="postroom") == ("write", "add_task,inbound"))
plain = make(inbound=False)[1]
for who, bad in ((core, {"scope": "actions", "actions": "inbound"}), (core, {"scope": "actions", "actions": "inbound", "app": " "}),
                 (plain, {"scope": "actions", "actions": "inbound", "app": "postroom"})):
    try:
        check(f"the form refuses {bad}", False, who.token_access(MultiDict(bad)))
    except ValueError as e:
        check(f"the form refuses {bad}" + ("" if who is core else " where nothing's kept"), str(e).endswith("."))
try:
    core.add_action("inbound", "Clash", {})
    check("no action can be called inbound", False)
except ValueError:
    check("no action can be called inbound", True)

# caching (v1.20): nothing the API answers may be kept by a shared cache
check("an error is no-store", "no-store" in (c.put("/api/v1/inbound/items/x").headers.get("Cache-Control") or ""))
try:
    import io
    import tempfile

    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (400, 300), "teal").save(buf, "JPEG")
    img_app = Flask(__name__)
    cache_dir = tempfile.mkdtemp()

    @img_app.get("/api/v1/images/<kind>/<ident>")
    def image(kind, ident):
        return du_api.image_response(cache_dir, kind, ident, lambda box: buf.getvalue())

    r = img_app.test_client().get("/api/v1/images/poster/1?w=160", headers={"Accept": "image/webp"})
    cc = r.headers.get("Cache-Control", "")
    check("an image is private, never public", r.status_code == 200 and "private" in cc and "public" not in cc, cc)
except ImportError:
    print("--   image caching: no Pillow here, skipped")

print(f"\n{'All passed' if not failed else f'{failed} failed'}.")
sys.exit(1 if failed else 0)
