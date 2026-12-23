//! `ingest_file` end to end on small hand-written CSVs: dirty rows, damaged gzip, and re-runs over old output.

#![allow(clippy::unwrap_used)]

use std::collections::BTreeMap;
use std::fs::File;
use std::io::Write;
use std::path::{Path, PathBuf};

use arrow_array::RecordBatch;
use arrow_array::cast::AsArray;
use arrow_array::types::{Float64Type, Int8Type, TimestampMillisecondType};
use flate2::Compression;
use flate2::write::GzEncoder;
use hai_ingest::{IngestError, IngestOptions, Manifest, ingest_file};
use hai_schema::SourceTz;
use parquet::arrow::arrow_reader::ParquetRecordBatchReaderBuilder;

const CLEAN: &str = "time,a,attack\n\
                     1970-01-01 00:00:00,1,0\n\
                     1970-01-01 00:00:01,2,1\n";

fn scratch(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("hai-file-{name}-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(dir.join("raw")).unwrap();
    dir
}

/// Ingest `bytes` as `raw/<name>` into `<dir>/out/t/`, two rows per chunk so the parallel path runs.
fn ingest(dir: &Path, name: &str, bytes: &[u8]) -> Result<Manifest, IngestError> {
    let input = dir.join("raw").join(name);
    std::fs::write(&input, bytes).unwrap();
    let mut opts = IngestOptions::new(dir.join("out"), "t".to_owned());
    opts.source_tz = SourceTz::UTC;
    opts.batch_rows = 2;
    opts.threads = 3;
    ingest_file(&input, &opts)
}

fn gzip(bytes: &[u8]) -> Vec<u8> {
    let mut w = GzEncoder::new(Vec::new(), Compression::default());
    w.write_all(bytes).unwrap();
    w.finish().unwrap()
}

/// The one batch of a small Parquet file.
fn read_parquet(path: &Path) -> RecordBatch {
    let builder = ParquetRecordBatchReaderBuilder::try_new(File::open(path).unwrap()).unwrap();
    builder.build().unwrap().next().unwrap().unwrap()
}

/// Every file and directory under `dir`, with file contents.
fn tree(dir: &Path) -> BTreeMap<PathBuf, Option<Vec<u8>>> {
    let mut out = BTreeMap::new();
    for entry in std::fs::read_dir(dir).unwrap() {
        let path = entry.unwrap().path();
        if path.is_dir() {
            out.extend(tree(&path));
            out.insert(path, None);
        } else {
            let bytes = std::fs::read(&path).unwrap();
            out.insert(path, Some(bytes));
        }
    }
    out
}

#[test]
fn dirty_rows_are_counted_in_the_manifest_and_nulls_survive_the_round_trip() {
    let dir = scratch("dirty");
    let csv = "time,a,b,attack\n\
               1970-01-01 00:00:00,1,10,0\n\
               1970-01-01 00:00:01,x,11,1\n\
               1970-01-01 00:00:01,2,12,0\n\
               1970-01-01 00:00:02,3\n\
               garbage,4,14,0\n\
               1970-01-01 00:00:03,5,NaN,2\n\
               1970-01-01 00:00:02,6,16,0\n\
               1970-01-01 00:00:04,,inf,0\n";
    let m = ingest(&dir, "test1.csv", csv.as_bytes()).unwrap();

    let i = &m.issues;
    assert_eq!((i.rows_read, i.rows_written), (8, 4));
    assert_eq!(i.duplicate_timestamp_rows, 1);
    assert_eq!(i.wrong_field_count_rows, 1);
    assert_eq!(i.bad_timestamp_rows, 1);
    assert_eq!(i.out_of_order_rows, 1);
    assert_eq!((i.gaps, i.gap_seconds_missing), (1, 1));
    let counts = |pairs: &[(&str, u64)]| -> BTreeMap<String, u64> {
        pairs.iter().map(|(k, v)| ((*k).to_owned(), *v)).collect()
    };
    assert_eq!(i.unparseable_values, counts(&[("a", 2), ("attack", 1)]));
    assert_eq!(i.non_finite_values, counts(&[("b", 2)]));

    let split = dir.join("out/t/test1");
    let written: serde_json::Value =
        serde_json::from_slice(&std::fs::read(split.join("manifest.json")).unwrap()).unwrap();
    assert_eq!(written["issues"], serde_json::to_value(i).unwrap());

    let features = read_parquet(&split.join("features/part-00000.parquet"));
    let ts = features
        .column(0)
        .as_primitive::<TimestampMillisecondType>();
    assert_eq!(ts.values().to_vec(), [0, 1000, 3000, 4000]);
    let tag = |c: usize| -> Vec<Option<f64>> {
        let col = features.column(c).as_primitive::<Float64Type>();
        col.iter().collect()
    };
    assert_eq!(tag(1), [Some(1.0), None, Some(5.0), None]);
    assert_eq!(tag(2), [Some(10.0), Some(11.0), None, None]);
    let labels = read_parquet(&split.join("labels/part-00000.parquet"));
    let attack = labels.column(1).as_primitive::<Int8Type>();
    assert_eq!(
        attack.iter().collect::<Vec<_>>(),
        [Some(0), Some(1), None, Some(0)]
    );
    std::fs::remove_dir_all(&dir).unwrap();
}

#[test]
fn a_file_whose_every_row_is_dropped_is_an_error() {
    let dir = scratch("empty");
    let err = ingest(&dir, "test1.csv", b"time,a\n01/02/1970,1\n01/03/1970,2\n").unwrap_err();
    assert!(
        matches!(err, IngestError::NoRowsKept { rows_read: 2, .. }),
        "{err}"
    );
    assert!(!dir.join("out/t/test1").exists());
    std::fs::remove_dir_all(&dir).unwrap();
}

#[test]
fn truncated_gzip_is_an_error() {
    let dir = scratch("cut");
    let whole = gzip(CLEAN.as_bytes());
    for cut in [1, 8, whole.len() / 2] {
        let err = ingest(&dir, "test1.csv.gz", &whole[..whole.len() - cut]).unwrap_err();
        assert!(matches!(err, IngestError::Io { .. }), "cut {cut}: {err}");
        assert!(!dir.join("out/t/test1").exists(), "cut {cut}");
    }
    std::fs::remove_dir_all(&dir).unwrap();
}

#[test]
fn every_member_of_a_multi_member_gzip_is_read() {
    let dir = scratch("members");
    let (head, tail) = CLEAN.split_at(CLEAN.len() / 2);
    let bytes = [gzip(head.as_bytes()), gzip(tail.as_bytes())].concat();
    let m = ingest(&dir, "test1.csv.gz", &bytes).unwrap();
    assert_eq!(m.issues.rows_written, 2);
    std::fs::remove_dir_all(&dir).unwrap();
}

#[test]
fn a_failed_rerun_keeps_the_previous_output_and_leaves_no_other_files() {
    let dir = scratch("rerun");
    ingest(&dir, "test1.csv", CLEAN.as_bytes()).unwrap();
    let before = tree(&dir.join("out"));
    // One fails before any output is opened, the other after rows were written.
    let late = format!("{CLEAN}bad\nbad\nbad\n1970-01-01 00:00:09,1,\"open");
    let late = gzip(late.as_bytes());
    for (name, bytes) in [
        ("test1.csv", &b""[..]),
        ("test1.csv.gz", &late[..late.len() - 8]),
    ] {
        ingest(&dir, name, bytes).unwrap_err();
        assert!(
            tree(&dir.join("out")) == before,
            "{name} changed the output"
        );
    }
    std::fs::remove_dir_all(&dir).unwrap();
}

#[test]
fn a_rerun_replaces_the_whole_split_and_clears_what_a_crash_left() {
    let dir = scratch("replace");
    ingest(&dir, "test1.csv", CLEAN.as_bytes()).unwrap();
    // A killed run leaves its half-written directory behind.
    std::fs::create_dir_all(dir.join("out/t/.test1.tmp/labels")).unwrap();
    std::fs::write(dir.join("out/t/.test1.tmp/labels/x"), "half").unwrap();
    // The new version of the file has no label column.
    ingest(&dir, "test1.csv", b"time,a\n1970-01-01 00:00:00,1\n").unwrap();
    let names: Vec<_> = tree(&dir.join("out/t"))
        .into_keys()
        .map(|p| p.strip_prefix(dir.join("out/t")).unwrap().to_owned())
        .collect();
    assert_eq!(
        names,
        [
            "test1",
            "test1/features",
            "test1/features/part-00000.parquet",
            "test1/manifest.json"
        ]
        .map(PathBuf::from)
    );
    std::fs::remove_dir_all(&dir).unwrap();
}

#[test]
fn a_split_another_run_is_writing_is_refused_and_left_alone() {
    let dir = scratch("busy");
    ingest(&dir, "test1.csv", CLEAN.as_bytes()).unwrap();
    // The other run: it holds the lock and has written part of its output.
    let lock = File::create(dir.join("out/t/.test1.lock")).unwrap();
    lock.lock().unwrap();
    std::fs::create_dir_all(dir.join("out/t/.test1.tmp")).unwrap();
    std::fs::write(dir.join("out/t/.test1.tmp/x"), "half").unwrap();
    let before = tree(&dir.join("out"));

    let err = ingest(&dir, "test1.csv", CLEAN.as_bytes()).unwrap_err();
    assert!(matches!(err, IngestError::SplitBusy { .. }), "{err}");
    assert!(tree(&dir.join("out")) == before, "the output changed");
    ingest(&dir, "test2.csv", CLEAN.as_bytes()).unwrap();

    // A killed run leaves its lock file, but the lock goes with the process.
    drop(lock);
    ingest(&dir, "test1.csv", CLEAN.as_bytes()).unwrap();
    assert!(!dir.join("out/t/.test1.lock").exists());
    std::fs::remove_dir_all(&dir).unwrap();
}

#[test]
fn a_split_set_aside_by_a_killed_run_comes_back_even_if_the_next_run_fails() {
    let dir = scratch("aside");
    ingest(&dir, "test1.csv", CLEAN.as_bytes()).unwrap();
    let before = tree(&dir.join("out"));
    std::fs::rename(dir.join("out/t/test1"), dir.join("out/t/.test1.old")).unwrap();
    ingest(&dir, "test1.csv", b"").unwrap_err();
    assert!(tree(&dir.join("out")) == before, "the output changed");
    std::fs::remove_dir_all(&dir).unwrap();
}
