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

A split is written to `.<split>.tmp` beside its final place and renamed in once its manifest is written, so a run that
fails keeps the previous output, and a run that is killed leaves only dot names that the next run clears; if it was
killed while swapping the two, the next run first puts the previous output back. A run locks each split it writes
(`.<split>.lock`), so a second run on the same split stops with an error instead of mixing the two outputs.
A file whose every row is dropped (for example a time format it cannot read) is an error, not an empty split.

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
[`BENCHMARKS.md`](BENCHMARKS.md). On train3 (479k rows, gzip, 4 CPUs) it takes as long as polars (medians of 3.6–4.1 s
against 3.1–4.2 s on a shared cloud VM), in less than half the memory (359 against 740 MiB peak), and about half as
long as pandas. The parse stage does ~450k rows/s per core, so **not yet at the per-core target**; single-threaded
gzip decompression is the floor.

## Known limits

- Out-of-range checks are not done (no per-tag ranges yet).
- No forward-fill; gaps are flagged only.
- `hai-replay` (live stream) does not exist yet.
- The manifest does not record the 23.05 label file as a source.

What is planned: [`docs/ROADMAP.md`](../docs/ROADMAP.md).

## HAI 23.05 quirks

- Labels come in separate `label-<split>.csv` files, paired with `hai-<split>.csv` (`ingest_with_labels`).
- The real `label-test2.csv` writes its times to the minute with the hour unpadded (`2022-08-17 0:00`), apparently saved
  through a spreadsheet, while `hai-test2.csv` is per second. Such a file is restamped from its features by row
  (`restamp_minute_labels`), and only when both files have the same number of rows and every label row's minute is its
  feature row's minute; otherwise ingest refuses.
- The manifest counts the feature file's issues only, so a label file with a dropped row or a bad cell is refused, with
  the counts in the error.
- The download needs Git LFS and can fail on the dataset owner's bandwidth budget. The Kaggle mirror
  `icsdataset/hai-security-dataset` serves the same files (verify them against the LFS pointers' SHA-256).
