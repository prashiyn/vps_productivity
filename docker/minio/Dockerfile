# MinIO community images on quay.io / Docker Hub are no longer publicly pullable
# (unauthorized / access denied). Build a local image from the official GitHub
# release so compose can start without losing the existing minio_data volume.
#
# Pin a known-good release; bump intentionally when upgrading.
# Runs as root to match prior official images and keep ownership of /data intact.
ARG MINIO_RELEASE=RELEASE.2025-09-07T16-13-09Z

FROM golang:1.24-alpine AS build
ARG MINIO_RELEASE
RUN apk add --no-cache git ca-certificates
WORKDIR /src
RUN git clone --depth 1 --branch "${MINIO_RELEASE}" https://github.com/minio/minio.git . \
 && CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /minio .

FROM alpine:3.20
RUN apk add --no-cache ca-certificates curl
COPY --from=build /minio /usr/bin/minio
EXPOSE 9000 9001
ENTRYPOINT ["/usr/bin/minio"]
CMD ["server", "/data", "--console-address", ":9001"]
