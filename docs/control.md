# The control API

Some suites have to change or watch the relay while they run: publish new flags, hold a replica back, read what was
exported. They do it through a small HTTP service at `RELAY_CONTROL_URL`, which **the relay repository's test harness
provides**. The harness starts the store, the relays and the client image on one network and implements the operations
against its own backend. The images stay relay-agnostic, and the harness can inspect store and exporter output between
steps.

Plain JSON over HTTP, no authentication (test network only). Every operation is idempotent and **answers only when its
effect is visible to the clients of the relays**, so a suite never sleeps. A failure is a non-2xx status with
`{"error": "..."}`; an operation that waits gives up after 30 seconds with status 504.

`control-stub/` is a reference of the request and response shapes, with a fake relay behind it. It is not a relay.

## Operations

| Operation | Needed by |
| --- | --- |
| `GET /v1/health` | every control suite, before its first test |
| `PUT /v1/store` | `js-web` `sequences`: the `publish` steps of `sequences.json`, context change, `eventStreams`. semaphore: `extras.test.js`, `web.test.js`, `extras_test.go`, `ExtrasTests` (Java, .NET): publishing `flags-v1.yaml`, then `flags-v2.yaml`, with a segments file for Go |
| `PUT /v1/relays` | `js-web` `sequences`: relays that follow the store, a replica held back, a relay with a change stream |
| `GET /v1/relays/{name}/streams` | `js-web` `eventStreams` test; semaphore `web.test.js`: a change published before the stream is registered is not told |
| `GET /v1/exporter/events` | semaphore `extras.test.js`, `web.test.js`, `extras_test.go`, `ExtrasTests` (Java, .NET): the tracking and evaluation events |

### `GET /v1/health`

200 `{"status": "ok"}` when the harness takes requests.

### `PUT /v1/store`

Replaces the whole content of the store. A flag set that is not named is removed.

```json
{"flagSets": [
  {"name": "set-a", "apiKeys": ["..."], "flags": "greeting:\n  variations: {hello: hello}\n  defaultRule: {variation: hello}\n"}
]}
```

- `flags` is a flag file (GO Feature Flag format, YAML). `segments`, optional, is a segments file.
- An empty `apiKeys` makes the flag set public.
- The change must be atomic for each file: a relay never reads half of one, and a flag set that stays is never missing.
- Every call gets a configuration date at least one second later than the call before it.

Answers 200 `{"lastModified": <unix seconds of this configuration>}` once every running relay that follows the store
serves the new content. With no relay running it answers once the store is written.

### `PUT /v1/relays`

Replaces the relays of the run: the earlier ones are stopped, these are started against the current store. `[]` stops
them all.

```json
{"relays": [{"name": "a", "follow": true, "stream": true, "adminKeys": []}, {"name": "b", "follow": false}]}
```

- `follow`: the relay applies later `PUT /v1/store` calls (a poll interval of a second or less). `false` keeps what was
  in the store when it started, for the whole run: a replica that is behind.
- `adminKeys`, optional: keys of the relay's admin interface. They are not flag set keys; the `flag sets are
  isolated` sequence sends one to the OFREP API and expects it to be refused.
- `stream`: the server sent events stream is on and bulk answers hold `eventStreams` with a URL that the client
  container reaches.

Answers 200 `{"relays": [{"name": "a", "url": "http://..."}]}` once every relay is ready. `url` is reachable from the
client container. A relay serves the OFREP API as the relay under test is configured for the provider tests.

### `GET /v1/relays/{name}/streams?transport=sse&count=1`

`transport` is `sse` or `websocket`. Answers 200 `{"registered": 1}` once exactly `count` streams of that transport are
registered for events at that relay. When the relay under test has one listener for all, `name` is one of
`PUT /v1/relays`; the single relay of suites that do not call it is `default`.

### `GET /v1/exporter/events?kind=tracking&key=...`

`kind` is `tracking` or `feature` (evaluations). `key` selects the event key (tracking event name, or flag key); `since`
(unix seconds, optional) drops older events. Answers 200 `{"events": [...]}` with the exported documents as the relay
wrote them, once at least one matches. No suite of this repository uses it yet; the stub does not implement it.

## Not covered yet

- semaphore's in-process compatibility tests of dynamic segments: they start a relay with its own limits and a stub
  segment store whose members they set. That needs relay settings and a segment member operation that are not defined
  here; define them when the test moves.
- semaphore's streamed sequences run behind a load balancer that sends the change stream to one relay and everything
  else to a replica. The `sequences` suite does not run sequences with `connect` or `event` steps yet.
