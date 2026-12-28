#!/usr/bin/env python3
"""Checks for du_mqtt.py, against a real broker started here.

  python3 tools/check_du_mqtt.py       needs mosquitto, and paho-mqtt: run it under 1.6 and under 2.x
"""
import json
import logging
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paho.mqtt  # noqa: E402

import du_mqtt  # noqa: E402
from du_mqtt import Bridge, Broker, Device, try_broker  # noqa: E402

passed = failed = 0
logged = []


def check(name, ok, detail=""):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print(f"  {'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f"  {detail!r}"))


def until(test, wait=8):
    end = time.monotonic() + wait
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(0.02)
    return False


class Keep(logging.Handler):
    def emit(self, r):
        logged.append(r.getMessage())


logging.getLogger("du_mqtt").addHandler(Keep())
logging.getLogger("du_mqtt").propagate = False


class Mosquitto:
    def __init__(self, folder, password):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.folder = folder
        (folder / "conf").write_text(f"listener {self.port} 127.0.0.1\nallow_anonymous false\npassword_file {folder}/pw\n"
                                     f"persistence true\npersistence_location {folder}/\nuser root\n")
        subprocess.run([shutil.which("mosquitto_passwd") or "/usr/bin/mosquitto_passwd", "-c", "-b", str(folder / "pw"), "app", password],
                       check=True, capture_output=True)
        self.start()

    def start(self):
        exe = shutil.which("mosquitto") or "/usr/sbin/mosquitto"
        self.p = subprocess.Popen([exe, "-c", str(self.folder / "conf")], stdout=(self.folder / "log").open("a"), stderr=subprocess.STDOUT)

        def up():
            with socket.socket() as s:
                return s.connect_ex(("127.0.0.1", self.port)) == 0
        assert until(up), "mosquitto didn't start: " + (self.folder / "log").read_text()[-500:]

    def stop(self):
        self.p.terminate()
        self.p.wait(5)


class HomeAssistant:
    """Sees every message, like HA: `now` is what each topic says last."""

    def __init__(self, broker):
        self.now, self.all, self.up = {}, [], threading.Event()
        self.c = du_mqtt.make_client("ha")
        self.c.username_pw_set("app", "right")
        self.c.reconnect_delay_set(1, 1)
        self.c.on_connect = lambda c, *a: (c.subscribe("#", 1), self.up.set())
        self.c.on_message = self.heard
        self.c.connect("127.0.0.1", broker.port)
        self.c.loop_start()
        assert self.up.wait(5)

    def heard(self, _c, _d, m):
        self.now[m.topic] = m.payload.decode()
        self.all.append((m.topic, m.payload.decode(), m.retain))

    def say(self, topic, payload, retain=False):
        self.c.publish(topic, payload, qos=1, retain=retain).wait_for_publish()

    def stop(self):
        self.c.disconnect()
        self.c.loop_stop()


def entities():
    d = Device("app", "My App", version="1.2.0", url="http://x")
    d.sensor("n", "Count", icon="mdi:counter")
    d.switch("on", "Working", command="app/on/set")
    if look["extra"]:
        d.button("go", "Go", command="app/go/press")
    return d.discovery()


look = {"extra": True, "n": 1, "on": True, "break": False}
setup = {"broker": None}
did, statuses, kept, threads = [], [], {"topics": []}, set()


def messages():
    threads.add(threading.current_thread().name)
    if look["break"]:
        raise RuntimeError("the app's own fault")
    return {**entities(), "app/state": {"n": look["n"], "on": look["on"]}}


def command(topic, payload):
    threads.add(threading.current_thread().name)
    did.append((topic, payload))
    if payload == "BOOM":
        raise RuntimeError("no")
    if topic == "app/on/set":
        look["on"] = payload == "ON"


def bridge(**kw):
    return Bridge("app", broker=lambda: setup["broker"], messages=messages, command=command, subscribe=["app/+/set", "app/go/press"],
                  every=60, known=(lambda: kept["topics"], lambda t: kept.update(topics=t)), on_status=statuses.append, **kw)


GO, SW = "homeassistant/button/app/go/config", "homeassistant/switch/app/on/config"
tmp = Path(tempfile.mkdtemp(prefix="du-mqtt-check-"))
print(f"paho {paho.mqtt.__version__}")
mq = Mosquitto(tmp, "right")
ha = HomeAssistant(mq)
b = None
try:
    print("What an entity looks like")
    e = entities()
    check("a sensor", e["homeassistant/sensor/app/n/config"] == {
        "name": "Count", "unique_id": "app_n", "default_entity_id": "sensor.app_n", "availability_topic": "app/availability", "state_topic": "app/state",
        "value_template": "{{ value_json.n }}", "icon": "mdi:counter",
        "device": {"identifiers": ["app"], "name": "My App", "manufacturer": "marctew", "model": "My App", "sw_version": "1.2.0", "configuration_url": "http://x"}}, e)
    check("a switch", e[SW]["value_template"] == "{{ 'ON' if value_json.on else 'OFF' }}" and e[SW]["command_topic"] == "app/on/set" and e[SW]["payload_off"] == "OFF")
    check("a button has no state", "state_topic" not in e[GO] and e[GO]["payload_press"] == "PRESS")
    d = Device("a", "A", available="a/status", state="a/s", prefix="ha", node="n")
    c = d.select("m", "Mode", "a/m", ["x", "y"], unique_id="old_m", default_entity_id=None, state_topic="a/other", expire_after=90)
    check("anything can be changed or left out", c["unique_id"] == "old_m" and "default_entity_id" not in c and c["state_topic"] == "a/other"
          and c["expire_after"] == 90 and list(d.discovery()) == ["ha/select/n/m/config"], c)
    check("a password isn't in a Broker's own words", "right" not in repr(Broker("h", 1, "u", "right")))

    print("Connecting")
    b = bridge().start()
    check("off: nothing happens, and that's no error", until(lambda: statuses == ["Switched off"]) and not b.connected and b.error is None, statuses)
    setup["broker"] = Broker("127.0.0.1", 9, "app", "right")
    b.wake()
    check("nothing at that address is said", until(lambda: b.status == "Couldn't reach 127.0.0.1:9; trying again"), b.status)
    setup["broker"] = Broker("127.0.0.1", mq.port, "app", "wrong")
    b.wake()
    check("a wrong password is said", until(lambda: "refused the username or password" in b.status) and not b.connected and b.error == b.status, b.status)
    setup["broker"] = Broker("127.0.0.1", mq.port, "app", "right")          # only the password changes: Postroom missed this
    b.wake()
    check("putting it right connects at once", until(lambda: b.connected, 3) and b.error is None, b.status)
    check("everything arrives", until(lambda: {"app/state", GO, SW} <= set(ha.now)) and json.loads(ha.now["app/state"]) == {"n": 1, "on": True}, ha.now)
    check("and it's marked online", until(lambda: ha.now.get("app/availability") == "online"))
    order = [t for t, _, _ in ha.all]
    check("entities come before their state", order.index(SW) < order.index("app/state") and order.index(GO) < order.index("app/state"), order)
    check("each change of status is passed on, in words", until(lambda: statuses[-1] == "Connected") and statuses[0] == "Switched off", statuses)
    check("and it remembers its entities", until(lambda: GO in kept["topics"] and SW in kept["topics"]), kept)

    print("Keeping up")
    before = len(ha.all)
    b.wake()
    time.sleep(0.4)
    check("nothing changed: nothing sent", len(ha.all) == before, ha.all[before:])
    look["n"] = 2
    b.wake()
    check("a change goes at once, by itself", until(lambda: json.loads(ha.now["app/state"])["n"] == 2) and len(ha.all) == before + 1, ha.all[before:])
    ha.say("app/on/set", "OFF")
    check("a command is done, and HA sees it", until(lambda: json.loads(ha.now["app/state"])["on"] is False) and did == [("app/on/set", "OFF")], did)
    ha.say("app/go/press", "BOOM")
    ha.say("app/on/set", "ON")
    check("one that fails is logged and the next still works", until(lambda: did[-1:] == [("app/on/set", "ON")]) and
          any("a command on app/go/press failed" in m for m in logged), (did, logged))
    check("the app's code all runs on one thread", threads == {"mqtt-app"}, threads)
    look["break"], look["n"] = True, 3
    b.wake()
    check("a fault in the app costs a pass", until(lambda: any("this pass failed" in m for m in logged)) and b.connected, logged)
    look["break"] = False
    b.wake()
    check("not the connection", until(lambda: json.loads(ha.now["app/state"])["n"] == 3))
    look["extra"] = False
    b.wake()
    check("an entity that goes is cleared from HA", until(lambda: ha.now[GO] == "") and until(lambda: GO not in kept["topics"]), kept)
    look["extra"] = True
    b.wake()
    check("and comes back", until(lambda: ha.now[GO] != ""))
    check("an event is sent, not kept", b.publish("app/event", {"a": 1}) and until(lambda: ha.now.get("app/event") == '{"a": 1}'))

    print("When the broker goes")
    mq.stop()
    check("it notices", until(lambda: not b.connected), b.status)
    check("and says so", "Lost the connection" in b.status and not b.publish("app/event", "x"), b.status)
    mq.start()
    ha.all.clear()
    look["n"] = 4
    check("it comes back by itself, with what changed meanwhile", until(lambda: b.connected, 12) and until(lambda: json.loads(ha.now["app/state"])["n"] == 4), b.status)
    check("and sends every entity again, in case the broker forgot", until(lambda: {GO, SW} <= {t for t, _, _ in ha.all}), ha.all)

    print("Old commands and restarts")
    ha.say("app/on/set", "OFF", retain=True)
    until(lambda: did[-1] == ("app/on/set", "OFF"))
    look["on"] = True
    did.clear()
    b.stop()
    check("stopping says it's offline", until(lambda: ha.now["app/availability"] == "offline") and b.status == statuses[-1] == "Stopped", statuses)
    look["extra"] = False                                   # the entity goes while the app is stopped
    b = bridge().start()
    check("a command the broker kept isn't done again", until(lambda: any("ignored an old command" in m for m in logged)) and not did and look["on"], did)
    check("an entity that went while it was stopped is cleared", until(lambda: ha.now[GO] == ""), kept)
    s = b._client.socket()
    s.shutdown(socket.SHUT_RDWR)                            # the app vanishes, as far as the broker can tell
    check("if it disappears, the broker marks it offline", until(lambda: "offline" in [p for t, p, _ in ha.all[-6:] if t == "app/availability"]), ha.all[-6:])
    check("then it reconnects", until(lambda: b.connected and ha.now["app/availability"] == "online", 12))
    setup["broker"] = None
    b.wake()
    check("switched off: it leaves properly", until(lambda: ha.now["app/availability"] == "offline") and until(lambda: statuses[-1] == "Switched off"), statuses)

    print("A status that changes while the app is still saving the last one")
    slow = []

    def save(words):
        time.sleep(0.2)                                     # a busy database: the broker has answered by the time it's done
        slow.append(words)
    b2 = Bridge("slow", broker=lambda: Broker("127.0.0.1", mq.port, "app", "right"), messages=dict, on_status=save).start()
    check("the new one is passed on too", until(lambda: slow and slow[-1] == "Connected", 3), (slow, b2.status))
    b2.stop()

    print("The Test button")
    check("right", try_broker(Broker("127.0.0.1", mq.port, "app", "right")) == (True, f"Connected to 127.0.0.1:{mq.port}."))
    r = try_broker(Broker("127.0.0.1", mq.port, "app", "wrong"))
    check("a wrong password", r == (False, "The broker refused the username or password."), r)
    r = try_broker(Broker("127.0.0.1", 9))
    check("nothing there", r == (False, "Couldn't reach 127.0.0.1:9 (Connection refused)."), r)
    with socket.socket() as mute:
        mute.bind(("127.0.0.1", 0))
        mute.listen()
        r = try_broker(Broker("127.0.0.1", mute.getsockname()[1]), timeout=1)
    check("something else there", r[0] is False and "didn't answer as an MQTT broker" in r[1], r)
    check("no password reached the log", not any("right" in m or "wrong" in m for m in logged), logged)
finally:
    if b:
        b.stop()
    ha.stop()
    mq.stop()
    shutil.rmtree(tmp, ignore_errors=True)

print(f"\n{passed} passed, {failed} failed")
sys.exit(bool(failed))
