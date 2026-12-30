#!/bin/sh
# Entry point of the image; see the contract in the README of the repository.
set -eu

suites=${SUITES:-ofrep goff}
results=${RESULTS_DIR:-/results}

if [ "${1:-}" = selfcheck ]; then
	/app/suite.test -test.list . | grep -q '^TestOFREPProviderScenarios$'
	/app/test2json </dev/null >/dev/null
	echo "selfcheck ok"
	exit 0
fi

: "${RELAY_URL:?RELAY_URL is required}"
[ -w "$results" ] || { echo "RESULTS_DIR $results is not writable" >&2; exit 2; }

status=0
for suite in $suites; do
	case $suite in
	ofrep) set -- -test.run '^TestOFREP' ;;
	goff) set -- -test.skip '^TestOFREP|^TestProvider_segmentRule' ;;
	segments) set -- -test.run '^TestProvider_segmentRule' ;;
	*) echo "unknown suite: $suite" >&2; exit 2 ;;
	esac
	echo "== $suite"
	/app/suite.test -test.v=test2json "$@" >"$results/$suite.log" 2>&1 || status=1
	/app/test2json -p "$suite" <"$results/$suite.log" >"$results/$suite.json"
	tr -d '\026' <"$results/$suite.log"
	rm "$results/$suite.log"
done
exit $status
