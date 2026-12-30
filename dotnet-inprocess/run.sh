#!/bin/sh
# Entry point of the image; see the contract in the README of the repository.
set -eu
results=${RESULTS_DIR:-/results}
# the test runner needs a home it can write to
HOME=$(mktemp -d)
export HOME DOTNET_CLI_HOME="$HOME"
run_tests() {
	dotnet test /app/InProcessTests.dll --results-directory "$HOME/results" "$@"
}

if [ "${1:-}" = selfcheck ]; then
	run_tests --list-tests >"$HOME/list.log"
	grep -q 'The following Tests are available' "$HOME/list.log"
	echo "selfcheck ok"
	exit 0
fi

: "${RELAY_URL:?RELAY_URL is required}"
: "${RELAY_FLAGS_API_KEY:?RELAY_FLAGS_API_KEY is required}"
[ -w "$results" ] || { echo "RESULTS_DIR $results is not writable" >&2; exit 2; }
for suite in ${SUITES:-goff}; do
	[ "$suite" = goff ] || { echo "unknown suite: $suite" >&2; exit 2; }
done
run_tests --logger "junit;LogFilePath=$results/goff.xml" --logger "console;verbosity=normal"
