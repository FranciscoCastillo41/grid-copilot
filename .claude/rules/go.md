---
paths:
  - "**/*.go"
  - "**/go.mod"
---
# Go

- Current stable Go, pinned with the `toolchain` line in `go.mod`. `gofmt`/`goimports`, `go vet`, `golangci-lint run` (errcheck, staticcheck, gosec, revive, contextcheck), `govulncheck`.
- `context.Context` is the first parameter of anything that does I/O or may block; respect cancellation.
- Errors wrapped with `fmt.Errorf("doing x: %w", err)`; no `panic` outside `main` init. Sentinel/typed errors for anything callers branch on.
- Logging with `log/slog` (JSON handler in prod). Metrics and traces with OpenTelemetry.
- Small interfaces defined where they are consumed. No global mutable state. Every goroutine has an owner and a shutdown path.
- Table-driven tests; `go test -race ./...` must pass. Benchmarks with `-benchmem`, compared via `benchstat`.
