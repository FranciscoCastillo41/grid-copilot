# Serving benchmarks

Budgets from `docs/standards/04-serving.md`. `serve/infer` is deferred (ADR 0011: PCA is scored inside
`serve/alerts`), so its rows are measured as the in-process scorer.

**Machine:** cloud VM, 4 vCPU Intel Xeon @ 2.30 GHz, 15 GB RAM, Linux 6.18, Go 1.27.5. Run on 2026-12-19 (load rows re-run 2026-12-20 after the review fixes),
synthetic plants built on the fixture-fitted PCA (79 input tags, 47 used, 26 components; the real HAI 21.03
model has a similar shape). Re-run on the Mac before quoting these in `business/`.

| Metric | Budget | Measured | How |
|---|---|---|---|
| Scoring per frame (PCA + smoother, top-5 tags) | ≤ 10 ms p99 | 3.4 µs mean | `BenchmarkRawScore` |
| Scoring throughput | ≥ 5,000 windows/s | ~295,000 frames/s per core | same |
| Incident engine step | n/a | 19 ns, 0 allocs | `BenchmarkStep` |
| Sensor → alert visible, 100 plants at 1 Hz (real time, 30 s) | ≤ 2 s p99 | p50 1.79 ms, p99 4.78 ms, max 5.02 ms | `TestLoad` (below) |
| Sensor → alert visible, 1,000 plants at 1 Hz (30 s, 600 incidents open at the end) | ≤ 2 s p99 | p50 1.14 ms, p99 8.87 ms, heap 25.1 MB | `TestLoad` |
| Sensor → alert visible, 100 plants at 20x (2,000 frames/s, 30 s) | ≤ 2 s p99 | p50 0.87 ms, p99 3.32 ms, max 8.42 ms | `TestLoad` |
| alerts memory at 1,000 open incidents | ≤ 150 MB RSS | 25.1 MB Go heap with 600 open (RSS not sampled in-test) | `TestLoad` |
| Fixture replay process | n/a | peak RSS 25.8 MB (`VmHWM`) | `alerts serve -config configs/fixture.json` |
| Cold start to ready | ≤ 5 s | 18 ms to `/readyz` 200 | static binary, fixture config |
| Graceful shutdown | ≤ 10 s | 3 ms after SIGTERM at idle | same |
| Binary | single static | 17 MB (`CGO_ENABLED=0 -trimpath -ldflags="-s -w"`) | `file` says statically linked |

"Sensor → visible" is measured from the frame entering the service (`Frame.Ingested`, after replay pacing) to
its incident event being committed to SQLite (`synchronous=FULL`) and handed to stream clients. It does not
include the debounce: by design an incident opens `open_after_s` sensor-seconds after the first second above
the line (5 s in the default config). That delay is a detection-latency choice, tracked by Phase 3's time to
detect, not a processing cost.

## Reproduce

```bash
cd serve/alerts
go test -run '^$' -bench . -benchmem -count=10 ./...                     # just bench-alerts
ALERTS_LOAD_SECONDS=30 ALERTS_LOAD_PLANTS=100 ALERTS_LOAD_SPEED=1 go test -run TestLoad -v ./internal/app
ALERTS_LOAD_SECONDS=30 ALERTS_LOAD_PLANTS=1000 ALERTS_LOAD_SPEED=1 go test -run TestLoad -v ./internal/app
ALERTS_LOAD_SECONDS=20 ALERTS_LOAD_PLANTS=100 ALERTS_LOAD_SPEED=20 go test -run TestLoad -v ./internal/app
```

Not yet measured: HTTP endpoint load with `vegeta`/`k6` (the standard asks for committed scripts), RSS
sampled under the 1,000-incident load, and the same runs on the Mac.
