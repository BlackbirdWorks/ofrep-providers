# Driver contract, `/v1`

An image of this repository is a **driver**: a long-running container that holds real provider SDK instances and
answers requests over HTTP. It holds no tests and no expected answers. Those live in the relay repository, which starts
the relay and its stores, starts every image at once, changes the flag data itself and asks each driver what its SDK
answers.

## Container

- Listens on `PORT` (default `8080`). Nothing else is configured at start: everything comes with each client instance,
  so one container serves many flag sets and test rows in parallel.
- Runs as user 10001 and has a `HEALTHCHECK` on `/v1/health`.
- Requests and answers are JSON. An unknown field, an unknown kind, an option or operation that the kind does not have,
  and a body that does not parse are answered with `400` and `{"error":{"code":"BAD_REQUEST","message":"..."}}`.
  An unknown client id is `404` with code `NOT_FOUND`.

## Values

A driver hands the evaluation context to the SDK as the caller sent it, typed: a number stays a number, a boolean a
boolean, dates written as text stay text, and objects and lists stay nested. Only a non-empty string can be the
targeting key field of an SDK. A `targetingKey` of any other type stays an attribute of that name and type, so the SDK
or the relay reports the invalid context itself.

A number that the SDK cannot hold without changing it is answered with `400` `BAD_REQUEST`, not rounded:

| Image | Numbers it takes |
|---|---|
| `js` | integers up to 2^53 - 1 either way, finite doubles |
| `go` | integers from -2^63 to 2^64 - 1, finite doubles |
| `python` | any integer, finite doubles |
| `java` | 64-bit integers, finite doubles |
| `dotnet` | 32-bit integers, other integers below 2^53 either way (as doubles), finite doubles |

## `GET /v1/health`

```json
{"driver":"js","providers":[{"kind":"ofrep-web","sdk":"@openfeature/ofrep-web-provider","version":"0.4.3",
  "openfeature":{"sdk":"@openfeature/web-sdk","version":"1.10.0"}}]}
```

One entry for each kind of the image: the provider package and, in `openfeature`, the OpenFeature SDK it runs on. The
versions are read from the package metadata at run time, and the self-check compares them with the lock files. A released image
carries the same list in the label `io.github.blackbirdworks.ofrep-providers.providers`.

## `PUT /v1/clients/{id}`

Creates one SDK and provider instance, or replaces the one with this id.

```json
{
  "kind": "ofrep",
  "relayUrl": "http://relay:1031",
  "apiKey": "key-of-the-flag-set",
  "context": {"targetingKey": "alice"},
  "options": {"pollIntervalMs": 1000, "stream": false, "cache": "disabled", "timeoutMs": 5000,
              "disableDataCollection": true, "dataFlushIntervalMs": 1000}
}
```

- `context` is the static context of a web SDK; other kinds refuse it.
- `options` only holds what the SDK of the kind really has (see [Images](#images-and-kinds)).
- It answers once the provider reports ready: `200` `{"id":"...","ready":true}`.
- A provider that cannot get ready: `422` with the SDK's own error:
  `{"error":{"code":"PROVIDER_FATAL","message":"...","class":"ProviderFatalError"}}`. No instance is kept.

Some SDKs do not call the relay when they start, so they get ready with a refused key. The error then shows on the
first evaluation (`errorCode` in the answer).

## `POST /v1/clients/{id}/evaluate`

```json
{"flagKey": "new-banner", "type": "boolean", "default": false, "context": {"targetingKey": "alice"}}
```

`type` is `boolean`, `string`, `integer`, `float` or `object`. A web SDK refuses `context` (it has the static one).
The answer is the SDK's evaluation details, without interpretation. Fields the SDK leaves empty are left out.

```json
{"value": true, "variant": "on", "reason": "TARGETING_MATCH", "errorCode": "", "errorMessage": "", "flagMetadata": {}}
```

## `PUT /v1/clients/{id}/context`

Web SDKs only. Body `{"context": {...}}`. Answers `200` when the SDK has finished its context change, or `422` with its
error.

## `POST /v1/clients/{id}/track`

Calls the tracking API of the OpenFeature SDK.

```json
{"name": "checkout", "context": {"targetingKey": "alice"},
 "details": {"value": 12.5, "attributes": {"currency": "EUR"}}}
```

`context` and `details` are optional, and so are both fields of `details`. A web SDK refuses `context` (it has the
static one). Answers `200` `{}` once the SDK has the event; the provider sends it to the data collector of the relay
later, after `dataFlushIntervalMs` or when the instance is deleted. With `disableDataCollection` nothing is sent.

| Image | Kinds that track |
|---|---|
| `js` | `goff`, `goff-inprocess`, `goff-web` |
| `go` | `goff`, `goff-inprocess` |
| `java` | `goff`, `goff-inprocess` |
| `dotnet` | `goff`, `goff-inprocess` |

Every other kind (all OFREP kinds, `goff-contrib` and the `python` image) has a provider without tracking and answers
`501` `{"error":{"code":"NOT_SUPPORTED","message":"..."}}`.

## `GET /v1/clients/{id}/events?after=<n>&waitMs=<ms>`

The provider events of the instance, numbered from 1. When there is none after `after`, the request waits up to
`waitMs` (at most 60000) for one, so a test waits for a change without sleeping.

```json
{"events": [{"n": 2, "type": "configurationChanged", "flagsChanged": ["new-banner"]}], "last": 2}
```

`type` is `ready`, `configurationChanged`, `error` or `stale`; `message` and `errorCode` are set when the SDK gives
them. What `flagsChanged` holds is what the SDK reports; some SDKs report no keys, some no events at all.

## `DELETE /v1/clients/{id}`

Shuts the instance down: `204`.

## Images and kinds

| Image | Kind | Provider | Options |
|---|---|---|---|
| `js` | `ofrep-web` | `@openfeature/ofrep-web-provider` (web SDK) | `pollIntervalMs`, `stream`, `cache`, `timeoutMs` |
| `js` | `ofrep-server` | `@openfeature/ofrep-provider` (server SDK) | `timeoutMs` |
| `js` | `goff` | `@openfeature/go-feature-flag-provider`, remote | `timeoutMs`, `disableDataCollection`, `dataFlushIntervalMs` |
| `js` | `goff-inprocess` | the same, in process | those of `goff` and `pollIntervalMs` |
| `js` | `goff-web` | `@openfeature/go-feature-flag-web-provider` (web SDK) | those of `goff`, `pollIntervalMs`, `mode` (`ws`, the default, or `sse`) |
| `go` | `ofrep` | `go-sdk-contrib/providers/ofrep` | `timeoutMs` |
| `go` | `goff` | `go-sdk-contrib/providers/go-feature-flag`, remote | `cache` (`disabled`), `timeoutMs`, `disableDataCollection`, `dataFlushIntervalMs` |
| `go` | `goff-inprocess` | the same, in process | `pollIntervalMs`, `timeoutMs`, `disableDataCollection`, `dataFlushIntervalMs` |
| `python` | `ofrep` | `openfeature-provider-ofrep` | `timeoutMs` |
| `java` | `ofrep` | `dev.openfeature.contrib.providers:ofrep` | `timeoutMs` |
| `java` | `goff` | `dev.openfeature.contrib.providers:go-feature-flag`, remote | `timeoutMs`, `disableDataCollection`, `dataFlushIntervalMs` |
| `java` | `goff-inprocess` | the same, in process | those of `goff` and `pollIntervalMs` |
| `dotnet` | `ofrep` | `OpenFeature.Providers.Ofrep` | `timeoutMs` |
| `dotnet` | `goff` | `OpenFeature.Providers.GOFeatureFlag`, remote | `timeoutMs`, `disableDataCollection`, `dataFlushIntervalMs` |
| `dotnet` | `goff-inprocess` | the same, in process | those of `goff` and `pollIntervalMs` |
| `dotnet` | `goff-contrib` | `OpenFeature.Contrib.GOFeatureFlag`, remote only | `timeoutMs` |

## Known SDK limits

- `ofrep` (Go, .NET, Java, Python, JavaScript server) and the `goff-contrib` kind do not call the relay when they start,
  so a refused key shows on the first evaluation, not on `PUT`. The self-check accepts either.
- Change events come from the web SDKs (`ofrep-web` when it polls or streams, `goff-web`) and from the in-process GO
  Feature Flag providers. The other kinds report `ready` only.
- `goff-web` reads the flags from `/v1/allflags` and hears of changes on `/stream/v1/ws/flag/change` (or the `sse` path
  with `mode`). `pollIntervalMs` is only used while that stream is down. A first fetch that fails does not fail the
  start: a refused key shows on the first evaluation.
- `details.value` of a tracking call reaches the relay from the `js` kinds only: the Go, Java and .NET GO Feature Flag
  providers send the attributes without it. The `js` providers have no separate field, so `details.attributes` may not
  use the name `value`.
- `ofrep-web` in a container has no local storage, so `cache` has nothing to persist between instances.
- `dotnet`: the error class of a failed start is the .NET exception type. The SDK has no way to list flag metadata, so
  the driver reads it from the SDK's internal field.
