#!/usr/bin/env python3
"""Checks for du_notify.py, against a pretend ntfy that accepts, refuses, redirects, stalls and goes away.

  python3 tools/check_du_notify.py                         the pretend one, standard library only
  python3 tools/check_du_notify.py /path/to/ntfy           also a real ntfy, started here with its own empty folder
"""
import base64
import http.server
import json
import logging
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import du_notify  # noqa: E402
from du_notify import Sent, in_quiet, press, send, send_soon, split_address, view  # noqa: E402

TOKEN = "tk_secret123"
passed = failed = 0
got, answer, logged = [], {"code": 200, "wait": 0}, []


def check(name, ok, detail=""):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print(f"  {'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"  {detail!r}"))


class Ntfy(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        got.append({"method": self.command, "path": self.path, "headers": dict(self.headers), "body": body})
        time.sleep(answer["wait"])
        self.send_response(413 if self.command == "POST" and len(body) > 8192 else answer["code"])      # as the real one does
        if 300 <= answer["code"] < 400:
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/elsewhere")
        self.end_headers()

    do_PUT = do_GET = do_POST

    def log_message(self, *a):
        pass


class Keep(logging.Handler):
    def emit(self, r):
        logged.append(r.getMessage())


logging.getLogger("du_notify").addHandler(Keep())
logging.getLogger("du_notify").propagate = False
server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Ntfy)
threading.Thread(target=server.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{server.server_port}"


def go(code=200, **kw):
    got.clear()
    logged.clear()
    answer.update(code=code, wait=kw.pop("wait", 0))
    kw = {"token": TOKEN, "app": "Docket", **kw}
    return send(kw.pop("server", URL), kw.pop("topic", "docket"), kw.pop("title", "Title"), kw.pop("message", "Body"), **kw)


print("What's sent")
s = go(title="Café – it’s 🎉", message="Line 1\nLine 2", priority="high", tags=["warning"], click="https://x/1",
       buttons=[press("Done", "https://x/n/1"), view("Open", "https://x/"), view("3", "https://x/"), view("4", "https://x/")])
b = json.loads(got[0]["body"])
check("ntfy taking it is a yes", s and s == Sent(True) and not logged, s)
check("the title and message arrive as written", (b["title"], b["message"]) == ("Café – it’s 🎉", "Line 1\nLine 2"), b)
check("topic, priority, tags and link", (b["topic"], b["priority"], b["tags"], b["click"]) == ("docket", 4, ["warning"], "https://x/1"), b)
check("three buttons at most, as ntfy refuses a fourth", [a["label"] for a in b["actions"]] == ["Done", "Open", "3"], b["actions"])
check("the token goes in its header", got[0]["headers"]["Authorization"] == f"Bearer {TOKEN}")
go(token=None)
check("no token: no header", "Authorization" not in got[0]["headers"])
go(tags="tada")
check("one tag as plain text", json.loads(got[0]["body"])["tags"] == ["tada"])
for given, sent in (("urgent", 5), ("nonsense", 3), (4, 4), ("2", 2), (9, 5), (None, 3)):
    go(priority=given)
    check(f"priority {given!r} is {sent}", json.loads(got[0]["body"])["priority"] == sent)
go(message="")
check("an empty message is the title, not ntfy's \"triggered\"", json.loads(got[0]["body"])["message"] == "Title")
for what in ("é", "🎉", "\n", "x"):
    s = go(title="é" * 400, message=what * 5000)
    m = json.loads(got[0]["body"])["message"]
    check(f"a long message of {what!r} is cut short enough to be taken", s and 3400 < len(m.encode()) <= 3500 and m.endswith(what + "…"), (s, len(m)))
check("a broken character doesn't stop it", go(title="a\ud83d", message="b\ud83d"), logged)
later = datetime.now(timezone.utc) + timedelta(hours=2)
go(at=later)
check("later: ntfy holds it", json.loads(got[0]["body"])["delay"] == str(int(later.timestamp())))
go(at=time.time() - 60)
check("a time that's gone is now", "delay" not in json.loads(got[0]["body"]))

print("A picture")
with tempfile.TemporaryDirectory() as d:
    pic = Path(d) / "poster – 1.jpg"
    pic.write_bytes(b"\xff\xd8pic")
    s = go(attach=pic, title="Café’s ready", message="One\nTwo", tags=["tada", "cd"], buttons=[view("Öffnen", "https://x/")])
    h = got[0]["headers"]
    said = lambda k: base64.b64decode(h[k][10:-2]).decode()
    check("is the body, to the topic", (got[0]["method"], got[0]["path"], got[0]["body"]) == ("PUT", "/docket", b"\xff\xd8pic"))
    check("the words are coded so nothing is lost", (said("Title"), said("Message"), said("Filename")) == ("Café’s ready", "One\nTwo", "poster – 1.jpg"), h)
    check("tags and buttons too", h["Tags"] == "tada,cd" and json.loads(h["Actions"])[0]["label"] == "Öffnen", h)
    check("a picture that isn't there is said", go(attach=Path(d) / "gone.jpg").error == "Couldn't read the picture to send (FileNotFoundError).")

print("When it doesn't go")
for code, words, again in ((401, "refused Docket's token", False), (403, "can't write to the topic docket", False), (413, "too big", False),
                           (429, "limiting", True), (500, "answered 500", True), (404, "answered 404", False)):
    s = go(code)
    check(f"{code}: says why, and whether to try again", not s and words in s.error and s.temporary is again, s)
    check(f"{code}: is logged, without the token", len(logged) == 1 and words in logged[0] and TOKEN not in str(logged), logged)
for code in (301, 302, 307, 308):
    s = go(code)
    check(f"{code}: isn't followed", len(got) == 1 and "somewhere else" in s.error and not s.temporary, (s, got))
s = go(wait=1.5, timeout=0.3)
check("too slow: worth another try", s.temporary and "took too long" in s.error, s)
s = go(server="http://127.0.0.1:9")
check("nothing there: worth another try", s.temporary and s.error == "Couldn't reach ntfy at 127.0.0.1: Connection refused.", s)
for name, kw, words in (("no server", {"server": ""}, "set up"), ("no topic", {"topic": None}, "set up"), ("not a web address", {"server": "ntfy.local"}, "http://"),
                        ("a file address", {"server": "file:///etc/passwd"}, "http://"), ("a topic with a slash", {"topic": "a/b"}, "letters"),
                        ("a token with a line break in", {"token": TOKEN + "\nX: y"}, "odd character"), ("a token with an accent", {"token": TOKEN + "é"}, "odd character")):
    s = go(**kw)
    check(f"{name}: not sent, and says why", not s and not got and words in s.error and TOKEN not in s.error + str(logged), s)

print("From a thread")
seen = []
go()
got.clear()
send_soon(URL, "docket", "T", "B", done=seen.append).join(5)
check("sends, then says how it went", len(got) == 1 and seen == [Sent(True)], seen)
logged.clear()
send_soon(URL, "docket", "T", "B", done=lambda s: 1 / 0).join(5)
check("a fault in what follows is logged", logged == ["After a push"], logged)

print("Addresses and quiet hours")
check("one address splits in two", split_address(" https://ntfy.example/my-app/ ") == ("https://ntfy.example", "my-app"))
for bad in ("http://host", "http://host/a/b", "host/topic", "", None, "http:///x"):
    try:
        check(f"{bad!r} is refused", False, split_address(bad))
    except ValueError as e:
        check(f"{bad!r} is refused", "topic at the end" in str(e))
at = lambda t: datetime.strptime(t, "%H:%M")
check("overnight", [in_quiet(at(t), "22:00", "07:00") for t in ("21:59", "22:00", "03:00", "06:59", "07:00")] == [False, True, True, True, False])
check("in the day", [in_quiet(at(t), "13:00", "14:00") for t in ("12:59", "13:00", "14:00")] == [False, True, False])
check("the same time twice is never", not in_quiet(at("07:00"), "07:00", "07:00"))

if len(sys.argv) > 1:
    print("A real ntfy")
    with tempfile.TemporaryDirectory() as d:
        port = server.server_port + 1
        p = subprocess.Popen([sys.argv[1], "serve", "--listen-http", f"127.0.0.1:{port}", "--cache-file", f"{d}/c.db", "--attachment-cache-dir", f"{d}/a",
                              "--base-url", f"http://127.0.0.1:{port}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            real = f"http://127.0.0.1:{port}"
            for _ in range(50):
                try:
                    urllib.request.urlopen(f"{real}/v1/health", timeout=1).close()
                    break
                except OSError:
                    time.sleep(0.1)
            pic = Path(d) / "p.jpg"
            pic.write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 200)
            words = dict(title="Café – it’s 🎉", message="Line 1\nLine “2”", priority="high", tags=["warning", "cd"], click="https://x/1",
                         buttons=[press("Fertig – ö", "https://x/n/1"), view("Open", "https://x/")])
            r1 = send(real, "t1", words["title"], words["message"], **{k: v for k, v in words.items() if k not in ("title", "message")})
            r2 = send(real, "t2", words["title"], words["message"], attach=pic, **{k: v for k, v in words.items() if k not in ("title", "message")})
            r3 = send(real, "t3", "x", "é" * 5000)
            back = [json.loads(urllib.request.urlopen(f"{real}/{t}/json?poll=1", timeout=5).read().splitlines()[0]) for t in ("t1", "t2", "t3")]
            check("takes all three", r1 and r2 and r3, (r1, r2, r3))
            for name, m in (("plain", back[0]), ("with a picture", back[1])):
                check(f"{name}: everything comes back as sent", (m["title"], m["message"], m["priority"], m["tags"], m["click"]) ==
                      (words["title"], words["message"], 4, words["tags"], words["click"]) and [a["label"] for a in m["actions"]] == ["Fertig – ö", "Open"]
                      and m["actions"][0]["method"] == "POST" and m["actions"][0]["clear"] is True, m)
            check("the picture is attached", back[1]["attachment"]["name"] == "p.jpg", back[1])
            check("a long message stays a message", "attachment" not in back[2], back[2].keys())
        finally:
            p.terminate()
            p.wait(5)

print(f"\n{passed} passed, {failed} failed")
sys.exit(bool(failed))
