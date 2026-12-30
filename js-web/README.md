# js-web

The OFREP web provider for JavaScript. Moved from semaffore `provider_tests/ofrep-js-web` and `js/harness.js` (ports of
semaphore's). Results: `<suite>.json` (jest).

| Suite | What | Needs |
| --- | --- | --- |
| `ofrep` (default) | the scenarios in bulk | `RELAY_URL`, `RELAY_API_KEY` |
| `sequences` | the sequences of `sequences.json`, context change, `eventStreams` | `RELAY_CONTROL_URL` ([control API](../docs/control.md)) |

Sequences with `connect` or `event` steps are left out: the change stream is the provider's own, and `eventStreams`
tests it. The steps a provider cannot send are listed in `sequences.test.js`.
