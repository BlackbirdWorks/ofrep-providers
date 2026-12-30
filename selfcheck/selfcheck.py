#!/usr/bin/env python3
"""Self-check of a driver image without a relay, used by this repository's CI only.

It starts a tiny fake relay (OFREP and GO Feature Flag paths, one boolean flag), starts the image on the host
network and drives it through the contract of docs/driver.md.

    python3 selfcheck/selfcheck.py IMAGE [--providers-out FILE]
"""

import base64
import json
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FLAG = "selfcheck-flag"
KEY = base64.b64decode("c2VsZmNoZWNr").decode()
WRONG = KEY[::-1]

# Kinds whose SDK reports a configuration change as a provider event.
CHANGE_EVENTS = {
    ("js", "ofrep-web"),
    ("js", "goff-inprocess"),
    ("go", "goff-inprocess"),
    ("java", "goff-inprocess"),
    ("dotnet", "goff-inprocess"),
}
WEB_KINDS = {"ofrep-web"}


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

    def route(self, _body):
        path = self.path.split("?")[0]
        if path in ("/health", "/v1/health/info", "/info"):
            return self.reply(200, {"status": "UP", "initialized": True, "ready": True})
        if not self.authorised():
            return self.reply(401, {"errorCode": "GENERAL", "errorDetails": "refused API key"})
        etag = f'"{Flag.revision}"'
        unchanged = self.headers.get("If-None-Match") == etag
        answer = {"key": FLAG, "value": Flag.value, "variant": Flag.variant(), "reason": "STATIC", "metadata": {}}
        if path == "/ofrep/v1/evaluate/flags":
            return self.reply(304, etag=etag) if unchanged else self.reply(200, {"flags": [answer]}, etag)
        if path.startswith("/ofrep/v1/evaluate/flags/"):
            if path.rsplit("/", 1)[1] != FLAG:
                return self.reply(404, {"key": path.rsplit("/", 1)[1], "errorCode": "FLAG_NOT_FOUND"})
            return self.reply(200, answer)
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


def check_kind(base, relay, driver, kind):
    web = kind in WEB_KINDS
    client = f"/v1/clients/{kind}"
    config = {"kind": kind, "relayUrl": relay, "apiKey": KEY, "options": {}}
    if kind in ("ofrep-web", "goff-inprocess"):
        config["options"]["pollIntervalMs"] = 500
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

    if web:
        status, body = call(base, "PUT", client + "/context", {"context": {"targetingKey": "bob"}})
        expect(status == 200, f"context change: {status} {body}")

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
        for provider in health["providers"]:
            expect(provider["sdk"] and provider["version"][:1].isdigit(), f"version: {provider}")
        print(json.dumps(health))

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
