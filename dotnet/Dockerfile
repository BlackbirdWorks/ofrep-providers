# syntax=docker/dockerfile:1.19
# the assemblies are the same on every platform: they are built once, on the build platform
FROM --platform=$BUILDPLATFORM mcr.microsoft.com/dotnet/sdk:11.0@sha256:d50f6bd1a60bcc7a16eb0ea542e5663a7ddba5308a35f106c53e5c4465873831 AS build
WORKDIR /src
COPY Driver.csproj packages.lock.json ./
# a configuration given as the secret "nuget" is used for the restore and is not kept in the image
RUN --mount=type=secret,id=ca --mount=type=secret,id=nuget \
    if [ -f /run/secrets/ca ]; then export SSL_CERT_FILE=/run/secrets/ca; fi; \
    if [ -f /run/secrets/nuget ]; then config="--configfile /run/secrets/nuget"; fi; \
    dotnet restore --locked-mode $config
COPY *.cs ./
RUN dotnet publish Driver.csproj --no-restore -c Release -p:UseAppHost=false -o /out

# Debian: the wasm runtime of the in-process provider needs glibc
FROM mcr.microsoft.com/dotnet/aspnet:11.0@sha256:7307feb1b08419ff3d001b9f0280fbc090f5ec31f8de3caddac5b460e9e284a9
ENV DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1
COPY --from=build /out /app
USER 10001:10001
WORKDIR /app
EXPOSE 8080
HEALTHCHECK --interval=5s --start-period=60s CMD ["dotnet", "/app/driver.dll", "healthcheck"]
ENTRYPOINT ["dotnet", "/app/driver.dll"]
