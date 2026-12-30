#!/bin/sh
# Entry point: serves the control API; "selfcheck" checks the image without a network.
set -eu
if [ "${1:-}" = selfcheck ]; then
	node --check server.js
	echo "selfcheck ok"
	exit 0
fi
exec node server.js
