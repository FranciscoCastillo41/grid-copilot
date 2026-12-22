# Serving benchmarks

Budgets from `docs/standards/04-serving.md`. `serve/infer` is deferred (ADR 0011: PCA is scored inside
`serve/alerts`), so its rows are measured as the in-process scorer.

**Machine:** cloud VM, 4 vCPU Intel Xeon @ 2.30 GHz, 15 GB RAM, Linux 6.18, Go 1.27.5. Run on 2026-12-19 (load rows re-run 2026-12-20 after the review fixes),
synthetic plants built on the fixture-fitted PCA (79 input tags, 47 used, 26 components; the real HAI 21.03
model has a similar shape). Re-run on the Mac before quoting these in `business/`.

| Metric | Budget | Measured | How |
|---|---|---|---|
| Scoring per frame (PCA + smoother, top-5 tags) | ≤ 10 ms p99 | 3.4 µs mean | `BenchmarkRawScore` |
| Scoring per frame (20 control checks fitted on HAI 22.04, top-5 tags) ‡ | ≤ 10 ms p99 | 6.6 µs mean | `BenchmarkChecksPush`, with the exported checks in place of the fixture |
| Saving the checks' memory (41 kB, every 30 s) ‡ | n/a | 0.22 ms | same |
| Scoring throughput | ≥ 5,000 windows/s | ~295,000 frames/s per core | same |
| Incident engine step | n/a | 19 ns, 0 allocs | `BenchmarkStep` |
| Sensor → alert visible, 100 plants at 1 Hz (real time, 30 s) | ≤ 2 s p99 | p50 1.79 ms, p99 4.78 ms, max 5.02 ms | `TestLoad` (below) |
| Sensor → alert visible, 1,000 plants at 1 Hz (30 s, 600 incidents open at the end) | ≤ 2 s p99 | p50 1.14 ms, p99 8.87 ms, heap 25.1 MB | `TestLoad` |
| Sensor → alert visible, 100 plants at 20x (2,000 frames/s, 30 s) | ≤ 2 s p99 | p50 0.87 ms, p99 3.32 ms, max 8.42 ms | `TestLoad` |
| alerts memory at 1,000 open incidents | ≤ 150 MB RSS | 25.1 MB Go heap with 600 open (RSS not sampled in-test) | `TestLoad` |
| Keeping one second of history (79 tags) | n/a | 0.12 µs, 0 allocs | `BenchmarkAppend` † |
| Reading 4 h of history, 8 tags, 600 points | n/a | 0.43 ms; 3.3 ms over HTTP (93 kB) | `BenchmarkReadFourHours` †, `curl` |
| Memory with 4 h of history full, 10 / 14 / 16 plants | ≤ 150 MB (143 MiB) RSS | 100 / 130 / 147 MiB peak with the image's `GOGC=30`; 140 / – / 205 MiB with Go's default | synthetic plants, 30,000 s each ‡ |
| Longest wait for a commit while 5 / 20 consoles load, 20,000 incidents in the log | ≤ 2 s | 7 / 16 ms (was 7.2 / 6.2 s) | worst of 3 runs ‡ |
| Listing open incidents out of 20,000 | n/a | 151 ms (was 336 ms); high severity 35 ms (was 694 ms) | `store.List` ‡ |
| Shutdown with a stream client that stopped reading | ≤ 10 s | 0.02 s, the client being dropped after 5 s (was 10.1 s) | SIGTERM ‡ |
| Fixture replay process | n/a | peak RSS 25.8 MB (`VmHWM`) | `alerts serve -config configs/fixture.json` |
| Cold start to ready | ≤ 5 s | 18 ms to `/readyz` 200 | static binary, fixture config |
| Graceful shutdown | ≤ 10 s | 3 ms after SIGTERM at idle | same |
| Binary | single static | 17 MB (`CGO_ENABLED=0 -trimpath -ldflags="-s -w"`) | `file` says statically linked |

‡ Added 2026-12-22 (ADR 0030) on a 4 vCPU cloud VM.

† Added 2026-12-21 (ADR 0024) on a 4 vCPU Intel Xeon @ 2.10 GHz cloud VM. The load rows above predate history; repeated on
that VM (1x, 30 s, so windows had only begun to fill):

| Plants | `history_s` | p50 | p99 | Go heap in use |
|---|---|---|---|---|
| 100 | 14400 (default) | 1.58 ms | 2.94 ms | 7.7 MB |
| 1,000 | 14400 (default) | 3.00 ms | 21.87 ms | 85.0 MB and growing |
| 1,000 | 0 | 1.34 ms | 24.39 ms | 16.2 MB |

Latency is unaffected, but a full default window is about 4.7 MB per plant before garbage-collector overhead: more than about
14 plants needs a lower `history_s`, and 1,000 plants need 0.

‡ Added 2026-12-22 on a 4 vCPU cloud VM with nothing else running. "Was" is the same machine and database before commits
got their own SQLite connection, the lists their own indexes, and streams a write deadline. The log was synthetic: 20,000
incidents, 103,550 events, 215 MB, a commit every 50 ms. `GOGC=30` costs CPU only when replaying at full speed (16 plants:
12.5 s against 10.1 s for 480,000 frames).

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
ALERTS_LOAD_HISTORY_S=0 ALERTS_LOAD_SECONDS=30 ALERTS_LOAD_PLANTS=1000 ALERTS_LOAD_SPEED=1 go test -run TestLoad -v ./internal/app
ALERTS_LOAD_SECONDS=20 ALERTS_LOAD_PLANTS=100 ALERTS_LOAD_SPEED=20 go test -run TestLoad -v ./internal/app
```

Not yet measured: HTTP endpoint load with `vegeta`/`k6` (the standard asks for committed scripts), RSS
sampled under the 1,000-incident load, and the same runs on the Mac.
