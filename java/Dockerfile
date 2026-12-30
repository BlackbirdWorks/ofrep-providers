# syntax=docker/dockerfile:1.19
# jars are the same on every platform: they are fetched and compiled once, on the build platform
FROM --platform=$BUILDPLATFORM maven:3.9-eclipse-temurin-21@sha256:99e61abcff91a9b1333463bd8451fb18495d6eba9250ac66a338b518f8278320 AS build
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
    mvn -B -s "$settings" package

FROM eclipse-temurin:21-jre-alpine@sha256:5d7689f47d670aca766b9503a70bccc2d73b4eb9221ae8f714ae958313c4ce70
COPY --from=build /app/target/dependency/ /app/lib/
COPY --from=build /app/target/ofrep-java-driver-1.0-SNAPSHOT.jar /app/driver.jar
USER 10001:10001
EXPOSE 8080
HEALTHCHECK --interval=5s --start-period=60s CMD wget -q -O /dev/null "http://127.0.0.1:${PORT:-8080}/v1/health"
ENTRYPOINT ["java", "-cp", "/app/driver.jar:/app/lib/*", "driver.Driver"]
