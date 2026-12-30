# syntax=docker/dockerfile:1.19
# the assemblies are the same on every platform: they are built once, on the build platform
FROM --platform=$BUILDPLATFORM mcr.microsoft.com/dotnet/sdk:9.0@sha256:1dfdb27e9c2c345cb598925ccf6b13719ecfebea8467bd4745c23a3c108cdf84 AS build
WORKDIR /src
COPY InProcessTests.csproj packages.lock.json ./
# a configuration given as the secret "nuget" is used for the restore and is not kept in the image
RUN --mount=type=secret,id=ca --mount=type=secret,id=nuget \
    if [ -f /run/secrets/ca ]; then export SSL_CERT_FILE=/run/secrets/ca; fi; \
    if [ -f /run/secrets/nuget ]; then config="--configfile /run/secrets/nuget"; fi; \
    dotnet restore --locked-mode $config
COPY *.cs differences.txt ./
RUN dotnet publish InProcessTests.csproj --no-restore -c Release -o /out

FROM mcr.microsoft.com/dotnet/sdk:9.0@sha256:1dfdb27e9c2c345cb598925ccf6b13719ecfebea8467bd4745c23a3c108cdf84
ENV DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1
COPY --from=build /out /app
COPY --chmod=0755 run.sh /app/run.sh
USER 10001:10001
WORKDIR /app
ENTRYPOINT ["/app/run.sh"]
