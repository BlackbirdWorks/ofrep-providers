# go

Go providers: the OFREP provider (`ofrep` suite, the scenarios) and the GO Feature Flag provider in process and remote
(`goff` suite). Moved from semaffore `provider_tests/go` (a port of semaphore's `go-integration-tests`); the relay is
no longer started by the tests.

The `segments` suite is off by default (`SUITES="ofrep goff segments"`): it needs `RELAY_SEGMENTS_API_KEY`, a flag set
with the flag `beta` (on for the segment `testers`, default off) and the segment `testers` with the member `alice`.

Results: one `go test -json` file per suite.
