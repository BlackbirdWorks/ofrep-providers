# dotnet-inprocess

The GO Feature Flag provider for .NET that can evaluate in process (`goff` suite): each flag as each type, in process
and remote. `differences.txt` lists the answers that differ between the two modes. Moved from semaffore
`provider_tests/dotnet-inprocess-tests`; the relay is no longer started by the tests. Results: `goff.xml` (JUnit).
