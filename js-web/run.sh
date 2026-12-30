#!/bin/sh
# Entry point of the image; see the contract in the README of the repository.
set -eu
results=${RESULTS_DIR:-/results}

if [ "${1:-}" = selfcheck ]; then
	node_modules/.bin/jest --no-cache --listTests | grep -q 'provider.test.js'
	node_modules/.bin/jest --no-cache --listTests | grep -q 'sequences.test.js'
	node -e 'require("@openfeature/core")'
	# with a control service (control-stub) the control client is checked against it
	if [ -n "${RELAY_CONTROL_URL:-}" ]; then node control.js selfcheck; fi
	echo "selfcheck ok"
	exit 0
fi

[ -w "$results" ] || { echo "RESULTS_DIR $results is not writable" >&2; exit 2; }
status=0
for suite in ${SUITES:-ofrep}; do
	case "$suite" in
	ofrep)
		: "${RELAY_URL:?RELAY_URL is required by the ofrep suite}"
		: "${RELAY_API_KEY:?RELAY_API_KEY is required by the ofrep suite}"
		file=provider.test.js
		;;
	sequences)
		: "${RELAY_CONTROL_URL:?RELAY_CONTROL_URL is required by the sequences suite}"
		file=sequences.test.js
		;;
	*) echo "unknown suite: $suite" >&2; exit 2 ;;
	esac
	node --experimental-eventsource node_modules/jest/bin/jest.js --no-cache --detectOpenHandles --json --outputFile="$results/$suite.json" "$file" || status=1
done
exit $status
