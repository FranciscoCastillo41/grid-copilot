# Multi-stage: build a static binary, ship it on distroless as non-root with a read-only root filesystem
# (compose sets read_only). The only writable path is the store volume.
FROM golang:1.27-bookworm AS build
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . .
RUN CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /out/alerts ./cmd/alerts && mkdir /out/data

FROM gcr.io/distroless/static-debian12:nonroot
COPY --from=build /out/alerts /usr/local/bin/alerts
# A new named volume copies this directory's owner, so the non-root user can write the store.
COPY --from=build --chown=nonroot:nonroot /out/data /data
USER nonroot:nonroot
# Most of the memory is chart history, which barely changes: collecting more often takes
# 16 plants from 210 to 147 MiB, for a CPU cost that only shows in replays at full speed (serve/BENCHMARKS.md).
ENV GOGC=30
WORKDIR /work
EXPOSE 8080
ENTRYPOINT ["/usr/local/bin/alerts"]
CMD ["serve", "-config", "/work/serve/alerts/configs/compose.json"]
