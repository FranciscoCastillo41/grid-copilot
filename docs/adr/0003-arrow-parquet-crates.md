# 0003 · Use the `arrow` and `parquet` crates (not `polars`) for ingest

**Status:** Accepted (2026-12-21, accepted as proposed under the project's standing rule)

**Context:** The Phase 1 standard asks for an Arrow-native pipeline that writes ZSTD Parquet, deterministically, with bounded memory, and lets us choose `polars` instead via an ADR. Each new dependency needs a reason the standard library or an existing dependency is not enough.

**Decision:** Use the Apache Arrow Rust crates directly (`arrow-array`, `arrow-schema`, `arrow-select`, `parquet` with only the `arrow` and `zstd` features). Other dependencies, and why:

| Crate | Why std is not enough |
|---|---|
| `csv` | Correct RFC 4180 parsing (quotes, CRLF) with a reusable `ByteRecord`, so no per-row allocation. |
| `flate2` | HAI ships `.csv.gz`; std has no gzip. |
| `sha2` | Content hashes for manifests; std has no SHA-256. |
| `serde`, `serde_json` | Manifest JSON. |
| `thiserror` / `anyhow` | Error types in libraries / context in the binary (Rust rule). |
| `tracing`, `tracing-subscriber` | Structured logs (Rust rule). |
| `proptest` (dev) | Property tests for parsers (standard). |
| `criterion` (dev) | Per-stage micro-benchmarks (standard). |

Timestamps are parsed by hand (`hai-schema::time`) instead of with `chrono`; CLI flags are parsed by hand instead of with `clap`. Both are small, fixed formats.

**Alternatives considered:**
- *`polars`*: fast and multi-threaded out of the box (see `ingest/BENCHMARKS.md`), but a very large dependency tree, whole-frame memory use, and it hides the columnar mechanics this project is meant to teach. Less control over byte-identical output.
- *`arrow` umbrella crate*: simpler imports, but pulls in compute kernels and IO formats we do not use.
- *Hand-written CSV splitting*: faster in a micro-bench, but wrong on quoted fields; not worth the risk for one dependency.

**Consequences:** We write our own batching, filtering and writer setup (more code, more to understand). Arrow crates release often; bump them together.

**Verification:** `cargo deny check` passes (licences, advisories). Two runs give byte-identical Parquet (`two_runs_are_byte_identical` test). Throughput tracked in `ingest/BENCHMARKS.md`.
