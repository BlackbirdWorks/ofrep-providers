"""The driver of the Python provider: the contract of docs/driver.md. It asserts nothing."""

import json
import math
import os
import threading
from dataclasses import asdict, dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import version
from itertools import count
from typing import Any, get_origin
from urllib.parse import parse_qs, urlsplit

from openfeature import api
from openfeature.contrib.provider.ofrep import OFREPProvider
from openfeature.evaluation_context import EvaluationContext
from openfeature.event import EventDetails, ProviderEvent
from openfeature.provider.no_op_provider import NoOpProvider

SDK = "openfeature-provider-ofrep"
OPENFEATURE_SDK = "openfeature-sdk"
KIND = "ofrep"
MAX_WAIT_MS = 60_000


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, error_class: str | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.error_class = status, code, message, error_class


def bad(message: str) -> ApiError:
    return ApiError(400, "BAD_REQUEST", message)


@dataclass
class Options:
    timeoutMs: int | None = None


@dataclass
class ClientConfig:
    kind: str
    relayUrl: str
    apiKey: str = ""
    options: dict[str, Any] = field(default_factory=dict)


@dataclass
class Evaluation:
    flagKey: str
    type: str
    default: Any
    context: dict[str, Any] = field(default_factory=dict)


@dataclass
class Event:
    n: int
    type: str
    flagsChanged: list[str] | None = None
    message: str | None = None
    errorCode: str | None = None


def typed(cls: type, body: Any) -> Any:
    """body as the dataclass cls; a missing, unknown or mistyped field is a bad request."""
    if not isinstance(body, dict):
        raise bad("the body must be an object")
    try:
        value = cls(**body)
    except TypeError as error:
        raise bad(str(error).replace(f"{cls.__name__}.__init__() ", "")) from error
    for name, item in asdict(value).items():
        wanted = cls.__annotations__[name]
        if wanted is Any:
            continue
        # dict[str, Any] is checked as dict; a union (int | None) is checked as it is
        plain = dict if get_origin(wanted) is dict else wanted
        if not isinstance(item, plain) or (isinstance(item, bool) and plain is not bool):
            raise bad(f"{name} has the wrong type")
    return value


def finite(text: str) -> float:
    number = float(text)
    if not math.isfinite(number):
        raise bad(f"the SDK cannot take the number {text} without changing it")
    return number


class Instance:
    def __init__(self, domain: str):
        self.domain = domain
        self.client = api.get_client(domain)
        self.events: list[Event] = []
        self.changed = threading.Condition()
        self.handlers = {
            ProviderEvent.PROVIDER_READY: self.recorder("ready"),
            ProviderEvent.PROVIDER_CONFIGURATION_CHANGED: self.recorder("configurationChanged"),
            ProviderEvent.PROVIDER_ERROR: self.recorder("error"),
            ProviderEvent.PROVIDER_STALE: self.recorder("stale"),
        }

    def recorder(self, kind: str):
        def record(details: EventDetails) -> None:
            with self.changed:
                self.events.append(Event(
                    n=len(self.events) + 1, type=kind, flagsChanged=details.flags_changed,
                    message=details.message, errorCode=details.error_code and details.error_code.value))
                self.changed.notify_all()

        return record

    def close(self) -> None:
        for event, handler in self.handlers.items():
            self.client.remove_handler(event, handler)
        # binding another provider to the domain makes the SDK shut this one down
        api.set_provider(NoOpProvider(), self.domain)

    def evaluate(self, request: Evaluation) -> dict[str, Any]:
        methods = {
            "boolean": (self.client.get_boolean_details, bool),
            "string": (self.client.get_string_details, str),
            "integer": (self.client.get_integer_details, int),
            "float": (self.client.get_float_details, (int, float)),
            "object": (self.client.get_object_details, (dict, list)),
        }
        if request.type not in methods:
            raise bad(f"unknown type {request.type}")
        method, wanted = methods[request.type]
        default = request.default
        if not isinstance(default, wanted) or (isinstance(default, bool) and request.type != "boolean"):
            raise bad(f"default is not a {request.type}")
        if request.type == "float":
            default = float(default)
        # only a non-empty string can be the targeting key of the SDK; any other stays an attribute, as it was sent
        attributes = dict(request.context)
        key = attributes.get("targetingKey")
        if isinstance(key, str) and key:
            del attributes["targetingKey"]
        else:
            key = None
        context = EvaluationContext(key, attributes)
        details = method(request.flagKey, default, context)
        answer = {
            "value": details.value,
            "variant": details.variant,
            "reason": details.reason and str(getattr(details.reason, "value", details.reason)),
            "errorCode": details.error_code and details.error_code.value,
            "errorMessage": details.error_message,
            "flagMetadata": dict(details.flag_metadata or {}) or None,
        }
        return {name: item for name, item in answer.items() if name == "value" or item is not None}

    def wait(self, after: int, wait_ms: int) -> dict[str, Any]:
        with self.changed:
            self.changed.wait_for(lambda: len(self.events) > after, min(wait_ms, MAX_WAIT_MS) / 1000)
            events = [{k: v for k, v in asdict(e).items() if v is not None} for e in self.events[after:]]
            return {"events": events, "last": len(self.events)}


clients: dict[str, Instance] = {}
lock = threading.Lock()
domains = count(1)


def remove(client_id: str) -> bool:
    with lock:
        instance = clients.pop(client_id, None)
    if instance:
        instance.close()
    return instance is not None


def create(client_id: str, config: ClientConfig) -> dict[str, Any]:
    if config.kind != KIND:
        raise bad(f"unknown kind {config.kind}")
    options = typed(Options, config.options)
    headers = {"Authorization": f"Bearer {config.apiKey}"} if config.apiKey else {}
    remove(client_id)
    domain = f"{client_id}#{next(domains)}"
    try:
        timeout = {} if options.timeoutMs is None else {"timeout": options.timeoutMs / 1000}
        api.set_provider_and_wait(
            OFREPProvider(config.relayUrl, headers_factory=lambda: headers, **timeout), domain)
    except Exception as error:
        api.set_provider(NoOpProvider(), domain)  # the failed provider must not stay bound
        code = getattr(error, "error_code", None)
        raise ApiError(422, code.value if code else "GENERAL", str(error), type(error).__name__) from error
    instance = Instance(domain)
    for event, handler in instance.handlers.items():
        instance.client.add_handler(event, handler)
    with lock:
        clients[client_id] = instance
    return {"id": client_id, "ready": True}


def find(client_id: str) -> Instance:
    with lock:
        instance = clients.get(client_id)
    if instance is None:
        raise ApiError(404, "NOT_FOUND", f"no client {client_id}")
    return instance


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args: Any) -> None:
        pass

    def body(self) -> Any:
        try:
            return json.loads(self.raw, parse_float=finite, parse_constant=finite)
        except ValueError as error:
            raise bad(f"the body is not JSON: {error}") from error

    def route(self) -> tuple[int, Any]:
        url = urlsplit(self.path)
        parts = url.path.strip("/").split("/")
        if self.command == "GET" and parts == ["v1", "health"]:
            openfeature = {"sdk": OPENFEATURE_SDK, "version": version(OPENFEATURE_SDK)}
            provider = {"kind": KIND, "sdk": SDK, "version": version(SDK), "openfeature": openfeature}
            return 200, {"driver": "python", "providers": [provider]}
        if len(parts) not in (3, 4) or parts[:2] != ["v1", "clients"]:
            raise ApiError(404, "NOT_FOUND", "no such path")
        client_id, action = parts[2], parts[3] if len(parts) == 4 else ""
        match self.command, action:
            case "PUT", "":
                return 200, create(client_id, typed(ClientConfig, self.body()))
            case "DELETE", "":
                find(client_id)
                remove(client_id)
                return 204, None
            case "POST", "evaluate":
                instance = find(client_id)
                return 200, instance.evaluate(typed(Evaluation, self.body()))
            case "POST", "track":
                find(client_id)
                raise ApiError(501, "NOT_SUPPORTED", f"kind {KIND} does not support tracking")
            case "PUT", "context":
                find(client_id)
                raise bad("only a web SDK has a static context")
            case "GET", "events":
                instance = find(client_id)
                query = parse_qs(url.query)
                numbers = [query.get(name, ["0"])[0] for name in ("after", "waitMs")]
                if not all(number.isdigit() for number in numbers):
                    raise bad("after and waitMs must be numbers >= 0")
                return 200, instance.wait(int(numbers[0]), int(numbers[1]))
        raise ApiError(404, "NOT_FOUND", "no such operation")

    def handle_one(self) -> None:
        # read the body first: the connection is reused
        self.raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        try:
            status, body = self.route()
        except ApiError as error:
            status = error.status
            body = {"error": {"code": error.code, "message": error.message, "class": error.error_class}}
        except Exception as error:  # an unexpected failure is answered, not dropped
            status = 500
            body = {"error": {"code": "INTERNAL", "message": str(error), "class": type(error).__name__}}
        data = b"" if body is None else json.dumps(body).encode()
        self.send_response(status)
        if body is not None:
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_PUT = do_POST = do_DELETE = handle_one


if __name__ == "__main__":
    server = ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT") or 8080)), Handler)
    server.daemon_threads = True
    server.serve_forever()
