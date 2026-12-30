# java

The OFREP provider for Java (`ofrep` suite, the scenarios) and the GO Feature Flag provider for Java, in process and
remote (`goff` suite). Moved from semaffore `provider_tests/ofrep-java-tests` (ports of semaphore's `ofrep-java-tests`
and `java-integration-tests`; semaphore's `ExtrasTests.java` is not moved). The relay is no longer started by the
tests. Results: the surefire JUnit XML files, in one folder per suite.
