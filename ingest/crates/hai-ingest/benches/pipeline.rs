//! Criterion benches per stage, on the committed 10-minute train fixture.
//!
//! Run with `cargo bench -p hai-ingest`. These measure each stage in
//! isolation; `ingest/bench/compare.py` measures the full CLI against the
//! Python baselines on real files.

#![allow(missing_docs)]

use std::hint::black_box;
use std::io::Read;
use std::path::Path;

use criterion::{Criterion, Throughput, criterion_group, criterion_main};
use flate2::read::MultiGzDecoder;
use hai_ingest::read::CsvBatchReader;
use hai_ingest::validate::Validator;
use hai_ingest::{IngestOptions, ingest_file};
use hai_schema::{IssueCounts, SourceTz};

fn fixture_path() -> std::path::PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../../tests/fixtures/hai-21.03/train1.csv.gz")
}

fn fixture_csv() -> Vec<u8> {
    let mut out = Vec::new();
    MultiGzDecoder::new(std::fs::File::open(fixture_path()).expect("fixture exists"))
        .read_to_end(&mut out)
        .expect("fixture is valid gzip");
    out
}

fn reader(csv: &[u8]) -> CsvBatchReader {
    CsvBatchReader::from_reader(
        Box::new(std::io::Cursor::new(csv.to_vec())),
        Path::new("bench.csv"),
        SourceTz::KST,
        65_536,
    )
    .expect("fixture header is valid")
}

fn benches(c: &mut Criterion) {
    let csv = fixture_csv();
    let rows = 600;
    let mut g = c.benchmark_group("stages");
    g.throughput(Throughput::Elements(rows));

    g.bench_function("read", |b| {
        b.iter(|| {
            let mut r = reader(&csv);
            let mut issues = IssueCounts::default();
            black_box(r.next_batch(&mut issues).expect("reads"))
        });
    });

    let mut issues = IssueCounts::default();
    let mut r = reader(&csv);
    let n_tags = r.split_schema().tag_indices.len();
    let raw = r.next_batch(&mut issues).expect("reads").expect("has rows");
    g.bench_function("validate", |b| {
        b.iter(|| {
            let mut v = Validator::new(n_tags);
            black_box(
                v.check_batch(&raw, &mut IssueCounts::default())
                    .expect("validates"),
            )
        });
    });

    let out = std::env::temp_dir().join("hai-bench");
    let opts = IngestOptions::new(out, "bench".to_owned());
    g.bench_function("end_to_end_gz", |b| {
        b.iter(|| black_box(ingest_file(&fixture_path(), &opts).expect("ingests")));
    });
    g.finish();
}

criterion_group!(pipeline, benches);
criterion_main!(pipeline);
