# ofrep-providers

Test images of OpenFeature provider clients, run by [semaphore](https://github.com/BlackbirdWorks/semaphore) and
[semaffore](https://github.com/BlackbirdWorks/semaffore) against their own relay. One folder per provider client;
each builds one image with every dependency baked in, so a run needs no package registry.

## The contract

Every image follows the same contract.

| Variable | Default | Meaning |
|---|---|---|
| `RELAY_URL` | required, except by control suites | Base URL of the relay under test, without a trailing slash. |
| `RELAY_API_KEY` | required by the `ofrep` suite | API key of the flag set that serves the OFREP scenario flags. |
| `RELAY_FLAGS_API_KEY` | required by the `goff` suite | API key of the flag set that serves the flags of the GO Feature Flag provider suites. |
| `SUITES` | every suite of the image | Space separated: `ofrep`, `goff`. Suites that need the control API are off by default. |
| `RELAY_CONTROL_URL` | required by control suites | The control service of the relay repository's test harness; see [Control suites](#control-suites). |
| `RELAY_SEGMENTS_API_KEY` | required by the `segments` suite | Only the `go` image has this suite, off by default; see `go/README.md`. |
| `SCENARIOS_DIR` | `/scenarios` | Scenarios and expected answers (`scenarios.json`, `provider-answers.json`), mounted read-only by the caller. Read by the `ofrep` suite. |
| `RESULTS_DIR` | `/results` | The result files are written here. It must be writable by user 10001. |

Exit code 0 means that every test passed. The argument `selfcheck` checks the image itself (toolchain and compiled
tests) without a relay.

The images hold no relay logic: what two relays answer differently belongs into the mounted scenarios. The scenarios
and the flags stay in the repository of each relay.

### What the relay must serve

- A flag set with the scenario flags (`flags.yaml` of the scenarios) under `RELAY_API_KEY`.
- A flag set with the flags of the GO Feature Flag suites under `RELAY_FLAGS_API_KEY`. The two keys must differ.
- In-process evaluation on (`GET`/`POST /v1/flag/configuration`), context enrichment `environment: integration-test`,
  and no relay-specific response metadata (`disableSemaphoreMetadata: true`).

## Control suites

Suites that change or watch the relay while they run use the control API of [docs/control.md](docs/control.md):
plain JSON over HTTP, served by the test harness of the relay repository. The harness starts the store, the relays and
the client image on one network. Every operation is idempotent and answers once its effect is visible.

| Operation | Effect |
| --- | --- |
| `GET /v1/health` | the harness is ready |
| `PUT /v1/store` | replace the flag sets (keys, flags, segments) |
| `PUT /v1/relays` | replace the running relays: following the store or held back, with or without a change stream |
| `GET /v1/relays/{name}/streams` | wait until a number of change streams is registered |
| `GET /v1/exporter/events` | wait for exported tracking or evaluation events |

| Image | Suite | Operations |
| --- | --- | --- |
| `js-web` | `sequences`: the sequences of `sequences.json`, context change, `eventStreams` | all but the exporter events |

`control-stub` is an image with a reference of the request and response shapes and a fake relay, used to check the
suites' control client in this repository. It is not a relay.

```sh
docker run --rm --network relay-test \
  -e SUITES=sequences -e RELAY_CONTROL_URL=http://harness:8080 \
  -v "$PWD/provider_tests/ofrep-scenarios:/scenarios:ro" -v "$PWD/results:/results" \
  ghcr.io/blackbirdworks/ofrep-providers/js-web:main
```

## Images

`ghcr.io/blackbirdworks/ofrep-providers/<folder>`, `linux/amd64` and `linux/arm64`. Releases are tagged `vX.Y.Z`,
`vX.Y` and `latest` (see [Versions](#versions)); builds of the default branch are tagged `main` and the short commit sha.

| Folder | Client | Suites | Results |
|---|---|---|---|
| `go` | OFREP and GO Feature Flag providers for Go | `ofrep`, `goff`, `segments` | `go test -json` per suite |
| `js-server` | OFREP server provider for JavaScript | `ofrep` | jest JSON |
| `js-web` | OFREP web provider for JavaScript | `ofrep`, `sequences` (control) | jest JSON |
| `control-stub` | none: reference of the control API | none | none |
| `js-goff` | GO Feature Flag provider for JavaScript | `goff` | jest JSON |
| `python` | OFREP provider for Python | `ofrep` | JUnit XML |
| `java` | OFREP and GO Feature Flag providers for Java | `ofrep`, `goff` | JUnit XML, one folder per suite |
| `dotnet` | OFREP provider for .NET | `ofrep` | JUnit XML |
| `dotnet-goff` | GO Feature Flag provider for .NET, remote | `goff` | JUnit XML |
| `dotnet-inprocess` | GO Feature Flag provider for .NET, in process and remote | `goff` | JUnit XML |

Locally: `task build`, `task build:go`, `task selfcheck`.

## Use

```sh
docker run --rm --network host \
  -e RELAY_URL=http://127.0.0.1:1031 \
  -e RELAY_API_KEY -e RELAY_FLAGS_API_KEY \
  -v "$PWD/provider_tests/ofrep-scenarios:/scenarios:ro" \
  -v "$PWD/results:/results" \
  ghcr.io/blackbirdworks/ofrep-providers/go:main
```

`results/` must be writable by user 10001 (`mkdir -p results && chmod 0777 results`), or run with
`--user "$(id -u)"`.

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
    image: ghcr.io/blackbirdworks/ofrep-providers/go:v0.1.0@sha256:<digest>
  python:
    image: ghcr.io/blackbirdworks/ofrep-providers/python:v0.1.0@sha256:<digest>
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

1. A folder with the test code, its lock file, a `Dockerfile` (base images pinned by digest, dependencies installed at
   build time, user 10001) and a `run.sh` entry point that follows the contract, `selfcheck` included.
2. Add the folder to the matrix of `.github/workflows/build.yml`, to `Taskfile.yml` and to `.github/dependabot.yml`.
