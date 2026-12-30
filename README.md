# ofrep-providers

Test images of OpenFeature provider clients, run by [semaphore](https://github.com/BlackbirdWorks/semaphore) and
[semaffore](https://github.com/BlackbirdWorks/semaffore) against their own relay. One folder per provider client;
each builds one image with every dependency baked in, so a run needs no package registry.

## The contract

Every image follows the same contract.

| Variable | Default | Meaning |
|---|---|---|
| `RELAY_URL` | required | Base URL of the relay under test, without a trailing slash. |
| `RELAY_API_KEY` | required by the `ofrep` suite | API key of the flag set that serves the OFREP scenario flags. |
| `RELAY_FLAGS_API_KEY` | required by the `goff` suite | API key of the flag set that serves the flags of the GO Feature Flag provider suites. |
| `SUITES` | every suite of the image | Space separated: `ofrep`, `goff`. |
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
