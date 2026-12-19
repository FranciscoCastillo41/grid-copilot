# 01 · Data pipeline (Rust) — `ingest/`

**Goal:** turn raw HAI CSVs (batch) and a simulated live feed (stream) into clean, validated, versioned Parquet that every later phase trusts, and prove it is faster than a Python baseline.

## Architecture

- Workspace crates: `hai-schema` (types, validation), `hai-ingest` (readers, transforms, writers), `hai-cli` (binary), `hai-replay` (replays a file at 1×–1000× speed as a live stream for phase 4).
- Arrow-native: `arrow` + `parquet` crates (or `polars` if an ADR says so). Columnar end to end; no row-by-row structs on the hot path.
- Stages: **read → validate → normalise → enrich → write**, each a pure function over `RecordBatch`es, composed in the CLI.
- Output layout: `data/processed/hai/<dataset_version>/<split>/part-*.parquet` + `manifest.json` (row counts, time range, schema version, content hashes, source file hashes).

## Data standards

- Schema `sensor_frame.v1`: `timestamp` (UTC, `Timestamp(ms)`), one column per sensor tag with an explicit dtype, `attack` labels kept in a **separate** label file so features can never see them by accident.
- Timezone handled explicitly (HAI timestamps are local; convert and record the source tz).
- Validation rules with counts reported, never silently dropped: missing timestamps, duplicates, gaps > 1 s, out-of-range values (per-tag ranges in `contracts/`), NaN/inf, constant columns.
- Policy per issue is configured (drop / forward-fill with limit / flag) and the policy applied is written into the manifest.
- Idempotent: re-running on the same input produces byte-identical output (stable sort, fixed row-group size, no wall-clock metadata).
- Parquet: ZSTD compression, row groups sized for the reader (~128 MB uncompressed target), statistics on, dictionary encoding for labels.

## Performance budget

- Batch: ≥ 1M rows/s per core on the full HAI train set on a laptop CPU; peak RSS ≤ 2× the largest input file.
- Stream (`hai-replay` → consumer): sustain 1000× real time with bounded memory (backpressure via bounded channels).
- Benchmarks: criterion micro-benches per stage + an end-to-end bench; **Python baseline** (polars and pandas) in `ingest/bench/python/` run on the same machine. Report throughput, p50/p99 batch latency, peak RSS.

## Testing

- Property tests: parsing never panics on arbitrary input; validate→write→read round-trips exactly; gap detection agrees with a naive reference implementation.
- Golden fixtures: 10 minutes of each HAI split (trimmed), expected Parquet schema and manifest checked in.
- Fuzz the CSV reader (`cargo fuzz`) for at least a short run in CI nightly.

## Non-negotiables

- Raw files are read-only; outputs are never written next to inputs.
- No label column in feature files.
- No `unwrap()` on data-dependent values. A bad row is a counted, reported event, not a crash.
- Every output has a manifest; consumers refuse data without one.

## Definition of Done

- [ ] `hai-cli ingest` builds all HAI splits for the chosen version; manifests present
- [ ] Validation report (markdown) lists every issue type with counts per split
- [ ] Byte-identical output across two runs (CI checks hashes)
- [ ] Rust vs Python benchmark table committed in `ingest/BENCHMARKS.md` with machine details
- [ ] `hai-replay` streams a split at configurable speed with backpressure
- [ ] Contract `sensor_frame.v1` + fixtures in `contracts/`, consumed by a Python test
- [ ] ADR: Arrow/Parquet library choice; ADR: missing-data policy
