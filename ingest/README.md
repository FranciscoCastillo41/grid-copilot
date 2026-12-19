# ingest: Phase 1 data pipeline (Rust)

Turns raw HAI CSVs into validated, deterministic Parquet that every later phase trusts.
Standard: [`docs/standards/01-data-pipeline.md`](../docs/standards/01-data-pipeline.md).
Decisions: ADR [0002](../docs/adr/0002-hai-dataset-version-and-timezone.md) (dataset and timezone),
[0003](../docs/adr/0003-arrow-parquet-crates.md) (crates), [0004](../docs/adr/0004-missing-data-policy.md) (bad-data policy).

## Layout

```
crates/hai-schema   column roles, timestamp parsing, issue counters, policy (no I/O)
crates/hai-ingest   read.rs → validate.rs → write.rs, composed in pipeline.rs (threads in parallel.rs);
                    number.rs (fast float parsing); manifest + report
crates/hai-cli      `hai-cli ingest` binary
bench/              compare.py (Rust vs polars vs pandas), python/baseline.py
tests/fixtures/     10-minute slices of HAI 21.03 + golden manifests (CC BY-SA 4.0, see NOTICE.md)
```

The pipeline streams 64k-row Arrow batches, so memory stays bounded whatever the file size.
One thread decompresses and cuts the CSV into line-aligned chunks, the other cores parse them,
and Parquet columns are encoded in parallel per row group (`parallel.rs`, `write.rs`, ADR 0005).
Output bytes do not depend on the thread count.

## Run it

From the repo root:

```bash
just fetch-hai          # HAI 21.03 into data/raw/hai/hai-21.03 (sparse clone, ~180 MB)
just ingest             # → data/processed/hai/21.03/
```

Output per input file (one "split", named after the file):

```
data/processed/hai/21.03/
  validation.md                       every issue type × every split
  train1/features/part-00000.parquet  timestamp (UTC ms) + 79 tags as Float64
  train1/labels/part-00000.parquet    timestamp + attack, attack_P1..P3 as Int8
  train1/manifest.json                source hash, time range, tags, policy, issue counts, output hashes
```

Labels never share a file with features, so a model cannot read them by accident.

## Test and check

```bash
just check-ingest                     # fmt + clippy (-D warnings) + nextest + cargo deny
cd ingest && cargo nextest run        # tests only
cd ingest && cargo bench -p hai-ingest  # per-stage criterion benches
just bench-compare                    # Rust vs polars vs pandas on train3 (needs `just fetch-hai`)
```

If you change the output on purpose, regenerate the golden manifests with
`UPDATE_GOLDEN=1 cargo nextest run -p hai-ingest --test golden` and explain the diff in the PR.

## Contracts

Produces `sensor_frame.v1` (schema version is in each manifest and in the Parquet metadata).
The contract is specified in `contracts/sensor_frame/`; `tests/contract.rs` checks this crate's output against its golden fixture byte for byte.

## Performance budget

Target: ≥ 1M rows/s per core, peak RSS ≤ 2× the largest input. Current numbers in
[`BENCHMARKS.md`](BENCHMARKS.md): train3 (479k rows, gzip) in 1.28 s on 4 cores (~373k rows/s,
faster than polars at 1.74 s), 291 MiB peak. Per core the parse stage is ~450k rows/s, so **not yet at the
per-core target**; single-threaded gzip decompression (~0.7 s on train3) is now the floor.

## Known limits

- Out-of-range checks are not done (no per-tag ranges yet).
- No forward-fill; gaps are flagged only.
- `hai-replay` (live stream) does not exist yet.
- Tested on HAI 21.03, plus synthetic files in the 23.05 layout (separate `label-<split>.csv`). 23.05 itself needs Git LFS to download.

## Roadmap (open Phase 1 items)

1. **Forward-fill with a limit** as an opt-in `Policy` action, recorded in the manifest.
2. **Out-of-range checks** from per-tag ranges computed on train files only, stored as a contract in `contracts/` (needs an ADR).
3. **Per-core throughput to 1M rows/s.** Remaining costs: gzip on one thread (a faster inflate backend such as `zlib-rs` would need a dependency decision) and per-cell parsing.
4. **HAI 23.05**: done in Phase 3. `label-<split>.csv` is paired with `hai-<split>.csv` (`ingest_with_labels`); the manifest does not yet record the label file as a source (needs a contract minor bump). The real `label-test2.csv` writes its times to the minute with the hour unpadded (`2022-08-17 0:00`), apparently saved through a spreadsheet, while `hai-test2.csv` is per second. Such a file is restamped from its features by row (`restamp_minute_labels`), and only when both files have the same number of rows and every label row's minute is its feature row's minute; otherwise ingest refuses. The fetch from GitHub can also fail on the dataset owner's LFS bandwidth budget; the Kaggle mirror `icsdataset/hai-security-dataset` serves the same files (verify them against the LFS pointers' SHA-256).
5. **`hai-replay`**: stream a split's Parquet at 1×–1000× real time through a bounded channel.
6. ~~**Contract `sensor_frame.v1`**~~: done (ADR 0008): JSON Schema + golden fixture in `contracts/`, checked by the Rust producer test and a Python consumer test.
