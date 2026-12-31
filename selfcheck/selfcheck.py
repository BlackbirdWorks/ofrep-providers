#!/usr/bin/env python3
"""Self-check of a driver image without a relay, used by this repository's CI only.

It starts a tiny fake relay (OFREP and GO Feature Flag paths, one boolean flag), starts the image on the host
network and drives it through the contract of docs/driver.md.

    python3 selfcheck/selfcheck.py IMAGE [--providers-out FILE]
"""

import base64
import hashlib
import json
import pathlib
import re
import select
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FLAG = "selfcheck-flag"
KEY = "".join(("self", "check"))
WRONG = KEY[::-1]
ROOT = pathlib.Path(__file__).resolve().parent.parent
WEBSOCKET_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

# Kinds whose SDK reports a configuration change as a provider event.
CHANGE_EVENTS = {
    ("js", "ofrep-web"),
    ("js", "goff-inprocess"),
    ("js", "goff-web"),
    ("go", "goff-inprocess"),
    ("java", "goff-inprocess"),
    ("dotnet", "goff-inprocess"),
}
WEB_KINDS = {"ofrep-web", "goff-web"}
# Kinds whose provider sends tracking events to the data collector; every other kind answers 501.
TRACKING = {
    ("js", "goff"), ("js", "goff-inprocess"), ("js", "goff-web"),
    ("go", "goff"), ("go", "goff-inprocess"),
    ("java", "goff"), ("java", "goff-inprocess"),
    ("dotnet", "goff"), ("dotnet", "goff-inprocess"),
}
# Kinds that evaluate in process: the relay never sees their evaluation context.
IN_PROCESS = {"goff-inprocess"}
# A context with every JSON type, and a targetingKey that is not a string.
TYPED = {
    "targetingKey": 42, "num": 7, "ratio": 1.5, "yes": True, "no": False, "numberText": "12",
    "date": "2026-01-02T03:04:05Z", "nested": {"n": 3, "on": True, "list": [1, "a", False, {"k": 2}]},
}


class Flag:
    value = True
    revision = 1

    @classmethod
    def flip(cls):
        cls.value = not cls.value
        cls.revision += 1

    @classmethod
    def variant(cls):
        return "on" if cls.value else "off"


class Seen:
    """What the fake relay received: evaluation contexts and collector events."""

    lock = threading.Condition()
    contexts = []
    events = []

    @classmethod
    def context(cls, body):
        context = body.get("context") or body.get("evaluationContext") or body.get("user")
        if context is None:
            return
        if "custom" in context:
            custom = context["custom"] or {}
            context = {**custom, **({"targetingKey": context["key"]} if "key" in context else {})}
        with cls.lock:
            cls.contexts.append(context)

    @classmethod
    def collected(cls, body):
        with cls.lock:
            cls.events.extend(body.get("events") or [])
            cls.lock.notify_all()


class Relay(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def reply(self, status, body=None, etag=None):
        data = b"" if body is None else json.dumps(body).encode()
        self.send_response(status)
        if etag:
            self.send_header("ETag", etag)
        if status != 304:
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if status != 304:
            self.wfile.write(data)

    def authorised(self):
        return KEY in (self.headers.get("X-API-Key"), (self.headers.get("Authorization") or "")[len("Bearer "):])

    def do_GET(self):
        self.route(None)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            self.route(self.rfile.read(length))
        else:
            self.route(b"")

    def websocket(self, query):
        """The flag change stream of the GO Feature Flag web provider: it only ever sends text frames."""
        if f"apiKey={KEY}" not in query.split("&"):
            return self.reply(401, {"errorCode": "GENERAL", "errorDetails": "refused API key"})
        accept = self.headers["Sec-WebSocket-Key"] + WEBSOCKET_GUID
        self.send_response(101)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", base64.b64encode(hashlib.sha1(accept.encode()).digest()).decode())
        self.end_headers()
        self.close_connection = True
        sent = Flag.revision
        try:
            # anything the client sends is its close frame
            while not select.select([self.connection], [], [], 0.2)[0]:
                if sent != Flag.revision:
                    sent = Flag.revision
                    message = json.dumps({"updated": {FLAG: {}}}).encode()
                    self.wfile.write(bytes([0x81, len(message)]) + message)
            self.wfile.write(bytes([0x88, 0]))
        except OSError:
            pass

    def route(self, raw):
        path, _, query = self.path.partition("?")
        if path == "/stream/v1/ws/flag/change":
            return self.websocket(query)
        if path in ("/health", "/v1/health/info", "/info"):
            return self.reply(200, {"status": "UP", "initialized": True, "ready": True})
        if not self.authorised():
            return self.reply(401, {"errorCode": "GENERAL", "errorDetails": "refused API key"})
        body = json.loads(raw) if raw and not self.headers.get("Content-Encoding") else {}
        if path == "/v1/data/collector":
            Seen.collected(body)
        else:
            Seen.context(body)
        etag = f'"{Flag.revision}"'
        unchanged = self.headers.get("If-None-Match") == etag
        answer = {"key": FLAG, "value": Flag.value, "variant": Flag.variant(), "reason": "STATIC", "metadata": {}}
        if path == "/ofrep/v1/evaluate/flags":
            return self.reply(304, etag=etag) if unchanged else self.reply(200, {"flags": [answer]}, etag)
        if path.startswith("/ofrep/v1/evaluate/flags/"):
            if path.rsplit("/", 1)[1] != FLAG:
                return self.reply(404, {"key": path.rsplit("/", 1)[1], "errorCode": "FLAG_NOT_FOUND"})
            return self.reply(200, answer)
        if path == "/v1/allflags":
            return self.reply(200, {"flags": {FLAG: {
                "value": Flag.value, "variant": Flag.variant(), "reason": "STATIC", "errorCode": "", "metadata": {},
            }}})
        if path == f"/v1/feature/{FLAG}/eval":
            return self.reply(200, {
                "value": Flag.value, "variationType": Flag.variant(), "reason": "STATIC", "failed": False,
                "errorCode": "", "trackEvents": False, "version": "", "cacheable": False, "metadata": {},
            })
        if path == "/v1/flag/configuration":
            flag = {"variations": {"on": True, "off": False}, "defaultRule": {"variation": Flag.variant()},
                    "trackEvents": False}
            if unchanged:
                return self.reply(304, etag=etag)
            return self.reply(200, {"flags": {FLAG: flag}, "evaluationContextEnrichment": {}}, etag)
        if path == "/v1/flag/change":
            return self.reply(304, etag=etag) if unchanged else self.reply(200, {"hash": Flag.revision}, etag)
        if path == "/v1/data/collector":
            return self.reply(200, {"ingestedContentCount": 1})
        print(f"fake relay: no route for {self.command} {path}", file=sys.stderr)
        return self.reply(404, {"errorCode": "GENERAL", "errorDetails": "no route"})


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def call(base, method, path, body=None, raw=None):
    data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
    request = urllib.request.Request(base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            text = response.read()
            return response.status, json.loads(text) if text else None
    except urllib.error.HTTPError as error:
        text = error.read()
        return error.code, json.loads(text) if text else None


def expect(condition, what):
    if not condition:
        raise AssertionError(what)


def arrived(sent, got):
    """Whether got is sent with the same JSON types; an SDK may add fields."""
    wrong = {name: got.get(name) for name, item in sent.items()
             if name not in got or json.dumps(got[name], sort_keys=True) != json.dumps(item, sort_keys=True)}
    return not wrong, wrong


def send_context(base, client, kind, evaluation, context):
    """Gives the SDK a context and returns the driver's answer and the contexts the relay then received."""
    mark = len(Seen.contexts)
    if kind in WEB_KINDS:
        status, body = call(base, "PUT", client + "/context", {"context": context})
    else:
        status, body = call(base, "POST", client + "/evaluate", {**evaluation, "context": context})
    return status, body, Seen.contexts[mark:]


def check_context(base, client, kind, evaluation):
    status, body, contexts = send_context(base, client, kind, evaluation, TYPED)
    expect(status in (200, 422), f"typed context: {status} {body}")
    for context in contexts:
        ok, wrong = arrived(TYPED, context)
        expect(ok, f"the context reached the relay changed: {wrong} in {context}")
    if not contexts and kind not in IN_PROCESS:
        # the SDK refused the context itself
        expect(body.get("errorCode") or body.get("error"), f"typed context never reached the relay: {status} {body}")

    huge = {"targetingKey": "alice", "huge": 2 ** 70}
    status, body, contexts = send_context(base, client, kind, evaluation, huge)
    if status == 400:
        expect(body["error"]["code"] == "BAD_REQUEST" and str(2 ** 70) in body["error"]["message"],
               f"huge number: {body}")
    else:
        expect(status == 200, f"huge number: {status} {body}")
        for context in contexts:
            expect(context.get("huge") == 2 ** 70, f"huge number changed: {context}")


def check_tracking(base, client, driver, kind):
    name = f"tracked-{driver}-{kind}"
    request = {"name": name, "details": {"value": 12.5, "attributes": {"currency": "EUR", "items": 3}}}
    if kind not in WEB_KINDS:
        request["context"] = {"targetingKey": "tracker"}
    status, body = call(base, "POST", client + "/track", request)
    if (driver, kind) not in TRACKING:
        expect(status == 501 and body["error"]["code"] == "NOT_SUPPORTED", f"track: {status} {body}")
        return
    expect(status == 200, f"track: {status} {body}")

    def event():
        return next((e for e in Seen.events if e.get("key") == name), None)

    with Seen.lock:
        expect(Seen.lock.wait_for(event, 30), f"no tracking event {name} at the collector")
        got = event()
    expect(got.get("kind") == "tracking", f"tracking event: {got}")
    expect(got.get("userKey") == ("alice" if kind in WEB_KINDS else "tracker"), f"tracking user: {got}")
    text = json.dumps(got)
    expect(all(part in text for part in ('"currency"', '"EUR"', '"items"')), f"tracking attributes: {got}")
    # the Go, Java and .NET providers leave details.value out of what they send
    expect(driver != "js" or got["trackingEventDetails"].get("value") == 12.5, f"tracking value: {got}")


def locked(driver):
    """The versions this repository pins for a driver, read from its lock file."""
    directory = ROOT / driver
    if driver == "go":
        text = (directory / "go.mod").read_text()
        return dict(re.findall(r"^\s*(?:require )?(\S+/\S+) v(\S+)", text, re.M))
    if driver == "js":
        packages = json.loads((directory / "package-lock.json").read_text())["packages"]
        return {path.removeprefix("node_modules/"): item["version"] for path, item in packages.items() if path}
    if driver == "python":
        return dict(re.findall(r"^([A-Za-z0-9_.-]+)==([0-9][^ ;\\]*)", (directory / "requirements.txt").read_text(), re.M))
    if driver == "java":
        ns = {"m": "http://maven.apache.org/POM/4.0.0"}
        root = xml.etree.ElementTree.parse(directory / "pom.xml").getroot()
        return {f"{d.findtext('m:groupId', '', ns)}:{d.findtext('m:artifactId', '', ns)}": d.findtext("m:version", "", ns)
                for d in root.findall("m:dependencies/m:dependency", ns)}
    frameworks = json.loads((directory / "packages.lock.json").read_text())["dependencies"]
    expect(len(frameworks) == 1, f"expected one target framework in packages.lock.json, got {list(frameworks)}")
    return {name: item.get("resolved") for name, item in next(iter(frameworks.values())).items()}


def check_versions(health):
    pins = locked(health["driver"])
    for provider in health["providers"]:
        for library in (provider, provider["openfeature"]):
            expect(library["sdk"] and library["version"][:1].isdigit(), f"version: {provider}")
            expect(pins.get(library["sdk"]) == library["version"],
                   f"{library['sdk']} is {library['version']}, the lock file has {pins.get(library['sdk'])}")


def check_kind(base, relay, driver, kind):
    web = kind in WEB_KINDS
    client = f"/v1/clients/{kind}"
    config = {"kind": kind, "relayUrl": relay, "apiKey": KEY, "options": {}}
    if kind in ("ofrep-web", "goff-inprocess"):
        config["options"]["pollIntervalMs"] = 500
    if (driver, kind) in TRACKING:
        config["options"]["dataFlushIntervalMs"] = 500
    if web:
        config["context"] = {"targetingKey": "alice"}
    evaluation = {"flagKey": FLAG, "type": "boolean", "default": False}
    if not web:
        evaluation["context"] = {"targetingKey": "alice"}
    Flag.value = True
    Flag.revision += 1

    status, body = call(base, "PUT", client, config)
    expect(status == 200 and body["ready"], f"create: {status} {body}")
    status, body = call(base, "POST", client + "/evaluate", evaluation)
    expect(status == 200 and body["value"] is True and not body.get("errorCode"), f"evaluate: {status} {body}")

    status, body = call(base, "GET", client + "/events?after=0&waitMs=10000")
    expect(status == 200 and any(e["type"] == "ready" for e in body["events"]), f"ready event: {status} {body}")
    last = body["last"]

    if (driver, kind) in CHANGE_EVENTS:
        threading.Timer(1.0, Flag.flip).start()
        deadline = time.monotonic() + 30
        changed = False
        while not changed and time.monotonic() < deadline:
            status, body = call(base, "GET", f"{client}/events?after={last}&waitMs=10000")
            expect(status == 200, f"events: {status} {body}")
            last = body["last"]
            changed = any(e["type"] == "configurationChanged" for e in body["events"])
        expect(changed, "no configurationChanged event after a flag change")
        status, body = call(base, "POST", client + "/evaluate", evaluation)
        expect(status == 200 and body["value"] is False, f"evaluate after the change: {status} {body}")
    else:
        started = time.monotonic()
        status, body = call(base, "GET", f"{client}/events?after={last}&waitMs=500")
        expect(status == 200 and body["events"] == [] and time.monotonic() - started >= 0.45,
               f"long poll: {status} {body}")

    check_tracking(base, client, driver, kind)

    if web:
        status, body = call(base, "PUT", client + "/context", {"context": {"targetingKey": "bob"}})
        expect(status == 200, f"context change: {status} {body}")

    check_context(base, client, kind, evaluation)

    refused = f"/v1/clients/{kind}-refused"
    status, body = call(base, "PUT", refused, {**config, "apiKey": WRONG})
    if status == 422:
        expect(body["error"]["class"] and body["error"]["code"], f"refused key: {body}")
    else:
        expect(status == 200, f"refused key: {status} {body}")
        status, body = call(base, "POST", refused + "/evaluate", evaluation)
        expect(status == 200 and body.get("errorCode") and body["value"] is False, f"refused key: {status} {body}")
        call(base, "DELETE", refused)

    status, body = call(base, "DELETE", client)
    expect(status == 204, f"delete: {status} {body}")
    status, body = call(base, "POST", client + "/evaluate", evaluation)
    expect(status == 404 and body["error"]["code"] == "NOT_FOUND", f"after delete: {status} {body}")


def check(image, providers_out):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Relay)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    relay = f"http://127.0.0.1:{server.server_port}"
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    container = subprocess.check_output(
        ["docker", "run", "-d", "--network", "host", "-e", f"PORT={port}", image], text=True).strip()
    try:
        deadline = time.monotonic() + 120
        while True:
            state = subprocess.check_output(
                ["docker", "inspect", "-f", "{{.State.Health.Status}} {{.Config.User}}", container], text=True).split()
            if state[0] == "healthy":
                break
            expect(time.monotonic() < deadline, f"the container did not get healthy: {state}")
            time.sleep(1)
        expect(state[1].startswith("10001"), f"user: {state}")

        status, health = call(base, "GET", "/v1/health")
        expect(status == 200 and health["providers"], f"health: {status} {health}")
        print(json.dumps(health))
        check_versions(health)

        status, body = call(base, "PUT", "/v1/clients/bad", raw=b"{not json")
        expect(status == 400 and body["error"]["message"], f"malformed body: {status} {body}")

        for provider in health["providers"]:
            print(f"checking {provider['kind']}", flush=True)
            check_kind(base, relay, health["driver"], provider["kind"])

        if providers_out:
            with open(providers_out, "w", encoding="utf-8") as out:
                out.write(json.dumps(health["providers"], separators=(",", ":")))
        print("self-check passed")
    except BaseException:
        subprocess.run(["docker", "logs", "--tail", "80", container], check=False)
        raise
    finally:
        subprocess.run(["docker", "rm", "-f", container], check=False, stdout=subprocess.DEVNULL)
        server.shutdown()


if __name__ == "__main__":
    arguments = sys.argv[1:]
    out = arguments[2] if len(arguments) == 3 and arguments[1] == "--providers-out" else None
    check(arguments[0], out)
