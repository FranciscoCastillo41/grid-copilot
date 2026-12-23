# 0005 · Parallel ingest with std threads, ordered output, fast float path

**Status:** Accepted (2026-12-21, accepted as proposed under the project's standing rule)

**Context:** Ingest v1 ran on one thread at ~170k rows/s on HAI train3 (2.8 s), slower than polars on 4 cores (1.7 s). Profiling train3: gzip 0.7 s, CSV + float parsing 1.3 s, Parquet encoding 0.7 s, validation 0.01 s. Two constraints: output must stay byte-identical (idempotence is in the standard) and validation needs rows in file order (it compares each timestamp with the previous one).

**Decision:**
- **Pipeline parallelism with ordered reassembly.** One thread decompresses and cuts the text into line-aligned chunks (quote-aware). N threads parse chunks into Arrow batches. Each chunk carries a sequence number; the caller validates and writes batches strictly in order. A fixed pool of permits (4 per thread) caps chunks in flight, reorder buffer included, so memory is bounded even when one chunk is slow. The chunker follows the csv crate's quoting rules (a quote opens a field only as its first byte) and is property-tested to give identical results for any chunk size.
- **Column-parallel Parquet encoding.** Batches are buffered to one row group (196,608 rows); each thread encodes a slice of the columns with parquet's `ArrowColumnWriter`, and chunks are appended in schema order. Same writer calls per column as `ArrowWriter`, so same bytes.
- **Clinger fast path for floats.** Plain decimals with a mantissa < 2^53 and ≤ 22 fraction digits are parsed as one exact integer divided by an exact power of ten, which IEEE rounds correctly; everything else falls back to `str::parse`.
- **std only.** `std::thread::scope` and `std::sync::mpsc`; no new dependency.
- Small inputs (one chunk, row groups < 16k rows) stay on the calling thread.

**Alternatives considered:**
- *`rayon`*: nicer API, but a new dependency, and its work-stealing does not give ordering for free; we would still need the sequence-number reassembly.
- *Parallel across files only*: trivially correct and helps `just ingest`, but does nothing for one large file or for `hai-replay`.
- *`fast-float2` / `lexical-core`*: faster on every input shape, but a new dependency for a gain we mostly get from 40 lines covered by property tests against `str::parse`.
- *Sort after parallel parse*: needs the whole file in memory.

**Consequences:** train3 2.79 s → 1.28 s (2.2× faster, faster than polars at 1.74 s), all of 21.03 9.2 s → 4.35 s, peak RSS 152 → 291 MiB. More moving parts: thread shutdown on error must not deadlock (every blocked send unblocks when its receiver drops). Gzip on one thread is now the floor.

**Verification:** tests that output hashes and issue counts are identical for 1, 3 and 4 threads and batch sizes 7, 64 and 65,536; a test that the parallel writer matches `ArrowWriter` byte for byte across several row groups; property tests that `parse_f64` returns the same bits as `str::parse`; golden manifests unchanged; numbers in `ingest/BENCHMARKS.md`.

**Amendment (2026-12-22): not faster than polars.** The comparison above used a polars baseline that read every column
as strings and then cast it. With column types given to its CSV reader, polars ties with this pipeline on train3:
medians over three runs of `just bench-compare` were 3.55, 3.72 and 4.10 s for Rust and 3.06, 4.15 and 3.32 s for polars,
on a shared 4-CPU cloud VM (Intel Xeon @ 2.80 GHz, load 1.1 to 2.0 at the start). Peak memory was 359 MiB against
740 MiB. The decision stands: the gain over the single-threaded version was measured Rust against Rust, and ADR 0003 chose
these crates for bounded memory and byte-identical output, not for speed. Machine details are in `ingest/BENCHMARKS.md`.
