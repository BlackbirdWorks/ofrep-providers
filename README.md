# ofrep-providers

Driver images of OpenFeature provider clients, used by [semaphore](https://github.com/BlackbirdWorks/semaphore) and
[semaffore](https://github.com/BlackbirdWorks/semaffore) to test their relay with real SDKs.

A driver is a long-running container that holds real provider SDK instances and answers requests over HTTP. The images
hold **no tests and no expected answers**. A relay test starts the relay and its stores, starts every image at once,
changes the flag data itself and asks each driver what its SDK answers. Test rows are client x feature tables in the
language of the relay.

## The contract

[docs/driver.md](docs/driver.md), version `/v1`. The container listens on `PORT` (default 8080); everything else comes
with each client instance.

| Request | Effect |
| --- | --- |
| `GET /v1/health` | driver name, kinds and real SDK versions |
| `PUT /v1/clients/{id}` | create an SDK instance (`kind`, `relayUrl`, `apiKey`, `context`, `options`); answers when ready |
| `POST /v1/clients/{id}/evaluate` | the SDK's evaluation details |
| `PUT /v1/clients/{id}/context` | change the static context (web SDKs) |
| `POST /v1/clients/{id}/track` | send a tracking event (GO Feature Flag kinds) |
| `GET /v1/clients/{id}/events?after=&waitMs=` | provider events, long poll |
| `DELETE /v1/clients/{id}` | shut the instance down |

```sh
docker run --rm -p 8080:8080 ghcr.io/blackbirdworks/ofrep-providers/go:main
curl -s localhost:8080/v1/health
```

## One row in a relay test

The driver must reach the relay at `relayUrl` (one Docker network, or the host network).

Go:

```go
call(t, "PUT", driver+"/v1/clients/row-1", ClientConfig{Kind: "ofrep", RelayURL: relay, APIKey: key}, nil)
store.Publish(t, key, "new-banner", true)
var got Details
call(t, "POST", driver+"/v1/clients/row-1/evaluate", Evaluation{
    FlagKey: "new-banner", Type: "boolean", Default: false, Context: map[string]any{"targetingKey": "alice"},
}, &got)
require.Equal(t, true, got.Value)
```

Rust:

```rust
let client = format!("{driver}/v1/clients/row-1");
http.put(&client).json(&ClientConfig { kind: "ofrep", relay_url: &relay, api_key: &key })
    .send().await?.error_for_status()?;
store.publish(&key, "new-banner", true).await?;
let got: Details = http.post(format!("{client}/evaluate"))
    .json(&Evaluation { flag_key: "new-banner", kind: "boolean", default: json!(false),
                        context: json!({"targetingKey": "alice"}) })
    .send().await?.json().await?;
assert_eq!(got.value, json!(true));
```

To wait for a change, long-poll the events (`?after=<last>&waitMs=10000`) instead of sleeping.

## Images

`ghcr.io/blackbirdworks/ofrep-providers/<folder>`, `linux/amd64` and `linux/arm64`, one for each language: `js`, `go`,
`python`, `java` and `dotnet`. Releases are
tagged `vX.Y.Z`, `vX.Y` and `latest`; builds of the default branch are tagged `main` and the short commit sha. The kinds
and options of each are listed in [docs/driver.md](docs/driver.md#images-and-kinds).

Locally: `task build`, `task build:go`, `task selfcheck`. The self-check (`selfcheck/selfcheck.py`) drives an image
through the contract against a tiny fake relay; CI runs it for every image.

## Versions

All images of a release share one version, so one version bump moves every client.

To release, run the `release` workflow on `main` with `bump` (`patch`, `minor` or `major`). `dry_run` is on by
default: it computes the version, builds and self-checks every image, and publishes nothing.

```sh
gh workflow run release.yml --ref main -f bump=minor -f dry_run=false
```

It pushes every image with provenance and SBOM attestations, creates the tag `vX.Y.Z` and a GitHub release whose notes
list every image as `name:vX.Y.Z@sha256:<digest>`.

Do not push a change of a workflow file while a release runs: GitHub then refuses the workflow the tag, and the release
has to run again (it computes the same version, since no tag was made).

### Pinning in a relay repository

A relay repository pins the images in a compose file, by version and digest (copied from the release notes):

```yaml
# provider_tests/images/compose.yaml
services:
  go:
    image: ghcr.io/blackbirdworks/ofrep-providers/go:v0.3.0@sha256:<digest>
  js:
    image: ghcr.io/blackbirdworks/ofrep-providers/js:v0.3.0@sha256:<digest>
```

Dependabot then proposes one pull request per release, with every image in it:

```yaml
# .github/dependabot.yml
version: 2
updates:
  - package-ecosystem: docker-compose
    directory: /provider_tests/images
    schedule: {interval: weekly}
    groups:
      provider-images:
        patterns: ["ghcr.io/blackbirdworks/ofrep-providers/*"]
```

The test harness or script of the relay reads the image references from that file, so the version lives in one place.

## Behind a proxy or a private mirror

The builds take the same settings as the local runs of the relay repositories. `HTTP_PROXY`, `HTTPS_PROXY` and
`NO_PROXY` are build arguments that Docker knows. An extra CA bundle (one PEM file that holds every CA needed) and the
files that may hold credentials are build secrets, so they are not kept in the image:

| Setting | How | Images |
|---|---|---|
| extra CA bundle | `--secret id=ca,src=ca.pem` | all |
| base image mirror | a registry mirror of the Docker daemon | all |
| `GOPROXY`, `GONOSUMDB`, `GOPRIVATE`, `GOFLAGS` | `--build-arg` | Go |
| `NPM_CONFIG_REGISTRY` | `--build-arg` | JavaScript |
| npm user config | `--secret id=npmrc,src=.npmrc` | JavaScript |
| `PIP_INDEX_URL`, `PIP_EXTRA_INDEX_URL`, `PIP_TRUSTED_HOST` | `--build-arg` | Python |
| Maven settings (also for the proxy: Maven ignores `HTTPS_PROXY`) | `--secret id=maven,src=settings.xml` | Java |
| NuGet configuration | `--secret id=nuget,src=nuget.config` | .NET |

```sh
docker build --build-arg HTTPS_PROXY --secret id=ca,src=/path/to/ca.pem go
```

## Adding a client

1. A folder with the driver (the whole contract of `docs/driver.md`, with the HTTP server of the language), its lock
   file and a `Dockerfile` (base images pinned by digest, dependencies installed at build time, user 10001, a
   `HEALTHCHECK` on `/v1/health`).
2. Add the folder to the matrix of `.github/workflows/build.yml`, to `Taskfile.yml`, to `.github/dependabot.yml` and to
   the table of `docs/driver.md`.
