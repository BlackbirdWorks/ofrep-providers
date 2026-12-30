# syntax=docker/dockerfile:1.19
FROM --platform=$BUILDPLATFORM golang:1.27.5-alpine@sha256:8a75a689dd0c842764e6df05ff6d8a06fd2c2824f3668352f747bef28e6b39fa AS build
ARG TARGETOS TARGETARCH
ARG GOPROXY GONOSUMDB GOPRIVATE GOFLAGS
WORKDIR /src
COPY go.mod go.sum ./
# an extra CA bundle, when one is given as the secret "ca", replaces the system certificates for the downloads
RUN --mount=type=secret,id=ca \
    if [ -f /run/secrets/ca ]; then export SSL_CERT_FILE=/run/secrets/ca; fi; go mod download
COPY *_test.go ./
RUN CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go test -c -trimpath -o /out/suite.test . \
    && CGO_ENABLED=0 GOOS=$TARGETOS GOARCH=$TARGETARCH go build -trimpath -o /out/test2json cmd/test2json

FROM alpine:3.25@sha256:deacde40308b959536d03736c06b3d40e090189155a25fe244ec5c606cf9dc2e
COPY --from=build /out/ /app/
COPY --chmod=0755 run.sh /app/run.sh
USER 10001:10001
WORKDIR /app
ENTRYPOINT ["/app/run.sh"]
