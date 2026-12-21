---
name: bench
description: Run benchmarks for a component and compare against the committed baseline, reporting throughput, latency percentiles and memory.
argument-hint: "<component>"
---
Component: $ARGUMENTS (default: all hot-path components)

1. Make sure the machine is quiet; note CPU model, core count, and build profile in the report.
2. Run `just bench-$ARGUMENTS` (or `just bench`). Rust uses criterion, Go uses `go test -bench . -benchmem -count=10` with benchstat, Python uses pytest-benchmark.
3. Compare against the committed numbers in `ingest/BENCHMARKS.md` or `serve/BENCHMARKS.md`. Report a table: metric | baseline | now | delta %. Mark any regression over 5% as a FAIL.
4. Never overwrite a baseline yourself. If the user wants to accept a new baseline, they say so and you write it with the commit hash and machine details.
