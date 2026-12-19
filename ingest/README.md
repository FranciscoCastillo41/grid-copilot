# ingest: Phase 1 data pipeline (Rust)

Turns raw HAI CSVs into validated, deterministic Parquet that every later phase trusts.
Standard: [`docs/standards/01-data-pipeline.md`](../docs/standards/01-data-pipeline.md).
Decisions: ADR [0002](../docs/adr/0002-hai-dataset-version-and-timezone.md) (dataset and timezone),
[0003](../docs/adr/0003-arrow-parquet-crates.md) (crates), [0004](../docs/adr/0004-missing-data-policy.md) (bad-data policy).

## Layout

```
crates/hai-schema   column roles, timestamp parsing, issue counters, policy (no I/O)
crates/hai-ingest   read.rs → validate.rs → write.rs, composed in pipeline.rs; manifest + report
crates/hai-cli      `hai-cli ingest` binary
bench/              compare.py (Rust vs polars vs pandas), python/baseline.py
tests/fixtures/     10-minute slices of HAI 21.03 + golden manifests (CC BY-SA 4.0, see NOTICE.md)
```

The pipeline streams 64k-row Arrow batches, so memory stays flat whatever the file size.
Look for `LEARN:` comments in the code: they explain the parts worth understanding first.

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
The formal contract files in `contracts/` are not written yet (exercise 6).

## Performance budget

Target: ≥ 1M rows/s per core, peak RSS ≤ 2× the largest input. Current numbers in
[`BENCHMARKS.md`](BENCHMARKS.md): about 170k rows/s on one core, 153 MiB peak. **Not yet at target.**

## Known limits

- Out-of-range checks are not done (no per-tag ranges yet).
- No forward-fill; gaps are flagged only.
- `hai-replay` (live stream) does not exist yet.
- Tested on HAI 21.03 only. 23.05 needs Git LFS to download and keeps labels in separate files.

## Your turn: exercises

Each one is a real Definition-of-Done item. Write the failing test first, then the code, then `just check-ingest`.

1. **Forward-fill with a limit.** Add a `Policy` option that fills nulls from the previous row for at most
   *N* seconds, and record it in the manifest. Start in `hai-schema/src/issues.rs` (`Action`) and
   `hai-ingest/src/validate.rs`. Test: a null after a value is filled; the (N+1)th is not; nothing is
   filled across a batch boundary incorrectly.
2. **Out-of-range checks.** Compute per-tag min/max on the *train* files only (why not test?), write them
   as a contract file in `contracts/`, and count values outside them. Needs an ADR (it is a contract).
3. **Hit 1M rows/s per core.** Profile first (`cargo install samply`, then
   `samply record target/release/hai-cli ingest ...`). Suspects: float parsing, the per-cell `match`,
   gzip on the same thread. Keep the criterion bench that proves each win and update `BENCHMARKS.md`.
4. **HAI 23.05.** `just fetch-hai 23.05` (needs `brew install git-lfs`). Its labels are in
   `label-test*.csv`; decide how to pair them with `hai-test*.csv` and record it in an ADR.
5. **`hai-replay`.** New crate that reads a split's Parquet and emits batches at 1×–1000× real time
   through a bounded `std::sync::mpsc::sync_channel` (that is the backpressure).
6. **Contract `sensor_frame.v1`.** JSON Schema + golden fixture in `contracts/`, and a small Python test
   (pyarrow) that reads the fixture Parquet and checks it against the schema.
