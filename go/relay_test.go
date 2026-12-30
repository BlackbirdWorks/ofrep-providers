package integrationtests_test

import (
	"cmp"
	"os"
	"strings"
	"testing"

	"github.com/stretchr/testify/require"
)

// required is the value of an environment variable of the image contract.
func required(t *testing.T, name string) string {
	t.Helper()

	value := os.Getenv(name)
	require.NotEmpty(t, value, "%s is not set", name)

	return value
}

func relayURL(t *testing.T) string {
	t.Helper()

	return strings.TrimRight(required(t, "RELAY_URL"), "/")
}

// scenarioKey is the API key of the flag set that serves the scenario flags.
func scenarioKey(t *testing.T) string {
	t.Helper()

	return required(t, "RELAY_API_KEY")
}

// flagsKey is the API key of the flag set that serves the flags of the GO Feature Flag provider suites.
func flagsKey(t *testing.T) string {
	t.Helper()

	return required(t, "RELAY_FLAGS_API_KEY")
}

// segmentsKey is the API key of the flag set with the segment rule.
func segmentsKey(t *testing.T) string {
	t.Helper()

	return required(t, "RELAY_SEGMENTS_API_KEY")
}

func scenariosDir() string {
	return cmp.Or(os.Getenv("SCENARIOS_DIR"), "/scenarios")
}
