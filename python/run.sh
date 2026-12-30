#!/bin/sh
# Entry point of the image; see the contract in the README of the repository.
set -eu
results=${RESULTS_DIR:-/results}

if [ "${1:-}" = selfcheck ]; then
	python -c 'import pytest, openfeature.contrib.provider.ofrep'
	python -m compileall -q /app/*.py >/dev/null 2>&1 || PYTHONPYCACHEPREFIX=/tmp/pyc python -m compileall -q /app
	echo "selfcheck ok"
	exit 0
fi

: "${RELAY_URL:?RELAY_URL is required}"
: "${RELAY_API_KEY:?RELAY_API_KEY is required}"
[ -w "$results" ] || { echo "RESULTS_DIR $results is not writable" >&2; exit 2; }
for suite in ${SUITES:-ofrep}; do
	[ "$suite" = ofrep ] || { echo "unknown suite: $suite" >&2; exit 2; }
done
exec python -m pytest --junitxml="$results/ofrep.xml"
