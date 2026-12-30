#!/bin/sh
# Entry point of the image; see the contract in the README of the repository.
set -eu
results=${RESULTS_DIR:-/results}

if [ "${1:-}" = selfcheck ]; then
	node_modules/.bin/jest --no-cache --listTests | grep -q 'provider.test.js'
	node -e 'require("@openfeature/core")'
	echo "selfcheck ok"
	exit 0
fi

: "${RELAY_URL:?RELAY_URL is required}"
: "${RELAY_FLAGS_API_KEY:?RELAY_FLAGS_API_KEY is required}"
[ -w "$results" ] || { echo "RESULTS_DIR $results is not writable" >&2; exit 2; }
for suite in ${SUITES:-goff}; do
	[ "$suite" = goff ] || { echo "unknown suite: $suite" >&2; exit 2; }
done
exec node_modules/.bin/jest --no-cache --detectOpenHandles --json --outputFile="$results/goff.json"
