# syntax=docker/dockerfile:1.19
# jars and class files are the same on every platform: they are fetched and compiled once, on the build platform
FROM --platform=$BUILDPLATFORM maven:3.10.2-eclipse-temurin-27@sha256:f290c21ed5f807f94c4d9cb4bfd7d73fa2be3b3905ee508130352935eea0e23f AS build
WORKDIR /app
COPY pom.xml maven-settings.xml ./
COPY .mvn .mvn
COPY src src
# a settings file given as the secret "maven" replaces the committed one, and is not kept in the image
RUN --mount=type=secret,id=ca --mount=type=secret,id=maven \
    set -e; settings=maven-settings.xml; if [ -f /run/secrets/maven ]; then settings=/run/secrets/maven; fi; \
    if [ -f /run/secrets/ca ]; then \
      cp "$JAVA_HOME/lib/security/cacerts" /tmp/cacerts; \
      keytool -importcert -noprompt -keystore /tmp/cacerts -storepass changeit -alias extra -file /run/secrets/ca; \
      export MAVEN_OPTS="-Djavax.net.ssl.trustStore=/tmp/cacerts"; \
    fi; \
    # the tests run here without a relay and fail: that fetches everything a real run resolves, the test provider too
    mvn -B -s "$settings" -Dmaven.repo.local=/app/repository test -Dmaven.test.failure.ignore=true; \
    rm -rf target/surefire-reports; \
    cp maven-settings.xml settings.xml

FROM maven:3.10.2-eclipse-temurin-27@sha256:f290c21ed5f807f94c4d9cb4bfd7d73fa2be3b3905ee508130352935eea0e23f
COPY --from=build /app /app
COPY --chmod=0755 run.sh /app/run.sh
USER 10001:10001
WORKDIR /app
ENTRYPOINT ["/app/run.sh"]
