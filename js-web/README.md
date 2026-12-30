# js-web

The OFREP web provider for JavaScript (`ofrep` suite, the scenarios in bulk). Moved from semaffore
`provider_tests/ofrep-js-web` and `js/harness.js` (ports of semaphore's). Results: `ofrep.json` (jest).

Not moved: the sequences of `sequences.json`, the context change tests and the event stream test. They publish to the
relay's store and start relays with their own settings, which the contract (a running relay) does not offer. They stay
in the relay repositories.
