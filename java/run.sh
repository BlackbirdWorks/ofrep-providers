#!/bin/sh
# Entry point of the image; see the contract in the README of the repository.
set -eu
results=${RESULTS_DIR:-/results}

# Maven writes beside the project: run it in a copy
work=$(mktemp -d)
cp -r /app/pom.xml /app/.mvn /app/target "$work/"
mkdir -p "$work/src" && cp -r /app/src/. "$work/src/"
cd "$work"
export MAVEN_CONFIG="$work/m2-config"
mvn_offline() {
	mvn -B -o -Duser.home="$work" -s /app/settings.xml -Dmaven.repo.local=/app/repository "$@"
}

if [ "${1:-}" = selfcheck ]; then
	# without a relay the tests fail, but only after everything they need was resolved offline
	RELAY_URL='' mvn_offline -q test -Dtest=OfrepProviderTest -Dmaven.test.failure.ignore=true >/dev/null 2>&1
	ls target/surefire-reports/*.xml >/dev/null
	echo "selfcheck ok"
	exit 0
fi

: "${RELAY_URL:?RELAY_URL is required}"
[ -w "$results" ] || { echo "RESULTS_DIR $results is not writable" >&2; exit 2; }

status=0
for suite in ${SUITES:-ofrep goff}; do
	case $suite in
	ofrep) tests='OfrepProviderTest' ;;
	goff) tests='GoFeatureFlagProviderTest,EvaluationModesTest' ;;
	*) echo "unknown suite: $suite" >&2; exit 2 ;;
	esac
	rm -rf target/surefire-reports
	mvn_offline test -Dtest="$tests" || status=1
	mkdir -p "$results/$suite"
	cp target/surefire-reports/*.xml "$results/$suite/" || status=1
done
exit $status
