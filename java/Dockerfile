# syntax=docker/dockerfile:1.19
# jars are the same on every platform: they are fetched and compiled once, on the build platform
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
    mvn -B -s "$settings" package

FROM eclipse-temurin:25-jre-alpine@sha256:69c2a26e9894016e274c880fa542956d005b3755f84db765145185e87405bd89
COPY --from=build /app/target/dependency/ /app/lib/
COPY --from=build /app/target/ofrep-java-driver-1.0-SNAPSHOT.jar /app/driver.jar
USER 10001:10001
EXPOSE 8080
HEALTHCHECK --interval=5s --start-period=60s CMD wget -q -O /dev/null "http://127.0.0.1:${PORT:-8080}/v1/health"
ENTRYPOINT ["java", "-cp", "/app/driver.jar:/app/lib/*", "driver.Driver"]
