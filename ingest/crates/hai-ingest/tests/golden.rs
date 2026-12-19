//! Integration tests on 10-minute slices of HAI 21.03 (see
//! `ingest/tests/fixtures/hai-21.03/NOTICE.md`).
//!
//! Golden manifests live next to the fixtures. If a change to the output is
//! intended, regenerate them with
//! `UPDATE_GOLDEN=1 cargo nextest run -p hai-ingest --test golden`
//! and explain the diff in the PR.

// Test helpers outside #[test] fns: a panic here is a test failure, which is what we want.
#![allow(clippy::unwrap_used)]

use std::fs::File;
use std::path::{Path, PathBuf};

use arrow_array::cast::AsArray;
use arrow_array::types::{Int8Type, TimestampMillisecondType};
use arrow_array::{Array, RecordBatch};
use hai_ingest::{IngestOptions, Manifest, ingest_file};
use parquet::arrow::arrow_reader::ParquetRecordBatchReaderBuilder;

fn fixtures() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../../tests/fixtures/hai-21.03")
}

fn scratch(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("hai-golden-{name}-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).unwrap();
    dir
}

fn run(split: &str, out: &Path) -> Manifest {
    let opts = IngestOptions::new(out.to_owned(), "21.03".to_owned());
    ingest_file(&fixtures().join(format!("{split}.csv.gz")), &opts).unwrap()
}

fn read_parquet(path: &Path) -> Vec<RecordBatch> {
    let builder = ParquetRecordBatchReaderBuilder::try_new(File::open(path).unwrap()).unwrap();
    builder.build().unwrap().map(Result::unwrap).collect()
}

#[test]
fn manifests_match_golden() {
    let out = scratch("manifest");
    for split in ["train1", "test1"] {
        run(split, &out);
        let actual =
            std::fs::read_to_string(out.join("21.03").join(split).join("manifest.json")).unwrap();
        let golden = fixtures().join(format!("expected/{split}.manifest.json"));
        if std::env::var_os("UPDATE_GOLDEN").is_some() {
            std::fs::create_dir_all(golden.parent().unwrap()).unwrap();
            std::fs::write(&golden, &actual).unwrap();
        }
        let expected = std::fs::read_to_string(&golden).unwrap();
        assert_eq!(
            actual, expected,
            "{split} manifest changed; see the module docs to regenerate"
        );
    }
}

#[test]
fn two_runs_are_byte_identical() {
    let (a, b) = (scratch("run-a"), scratch("run-b"));
    for split in ["train1", "test1"] {
        run(split, &a);
        run(split, &b);
        for rel in ["features/part-00000.parquet", "manifest.json"] {
            let pa = a.join("21.03").join(split).join(rel);
            let pb = b.join("21.03").join(split).join(rel);
            assert_eq!(
                std::fs::read(pa).unwrap(),
                std::fs::read(pb).unwrap(),
                "{split}/{rel} differs"
            );
        }
    }
}

#[test]
fn output_does_not_depend_on_thread_count_or_batch_size() {
    let mut hashes = Vec::new();
    for (name, threads, batch_rows) in [
        ("t1", 1, 65_536),
        ("t1b7", 1, 7),
        ("t4b7", 4, 7),
        ("t3b64", 3, 64),
    ] {
        let out = scratch(name);
        let mut opts = IngestOptions::new(out.clone(), "21.03".to_owned());
        opts.threads = threads;
        opts.batch_rows = batch_rows;
        let m = ingest_file(&fixtures().join("test1.csv.gz"), &opts).unwrap();
        hashes.push((
            name,
            m.outputs
                .iter()
                .map(|o| o.sha256.clone())
                .collect::<Vec<_>>(),
            m.issues,
        ));
    }
    for (name, h, issues) in &hashes[1..] {
        assert_eq!(h, &hashes[0].1, "{name} output differs");
        assert_eq!(issues, &hashes[0].2, "{name} counts differ");
    }
}

#[test]
fn features_and_labels_are_separate_and_complete() {
    let out = scratch("labels");
    let m = run("test1", &out);
    assert_eq!(m.issues.rows_written, 600);
    let dir = out.join("21.03/test1");

    let features = read_parquet(&dir.join("features/part-00000.parquet"));
    let schema = features[0].schema();
    assert_eq!(schema.field(0).name(), "timestamp");
    assert!(
        schema
            .fields()
            .iter()
            .all(|f| !f.name().to_ascii_lowercase().starts_with("attack"))
    );
    assert_eq!(schema.fields().len(), 1 + m.tags.len());

    let labels = read_parquet(&dir.join("labels/part-00000.parquet"));
    let attack_rows: i64 = labels
        .iter()
        .map(|b| {
            let col = b
                .column_by_name("attack")
                .unwrap()
                .as_primitive::<Int8Type>();
            col.iter().flatten().map(i64::from).sum::<i64>()
        })
        .sum();
    assert_eq!(
        attack_rows, 192,
        "the fixture slice contains 192 labelled attack seconds"
    );

    // Timestamps line up row for row between the two files.
    let ts = |bs: &[RecordBatch]| -> Vec<i64> {
        bs.iter()
            .flat_map(|b| {
                b.column(0)
                    .as_primitive::<TimestampMillisecondType>()
                    .values()
                    .to_vec()
            })
            .collect()
    };
    assert_eq!(ts(&features), ts(&labels));
}

#[test]
fn train_split_labels_stay_out_of_features() {
    let out = scratch("train");
    let m = run("train1", &out);
    assert!(m.labels.iter().all(|l| l.starts_with("attack")));
    // HAI 21.03 train files carry all-zero attack columns; they still go to
    // the label file, never the feature file.
    assert!(out.join("21.03/train1/labels/part-00000.parquet").exists());
    let features = read_parquet(&out.join("21.03/train1/features/part-00000.parquet"));
    // KST 2020-07-11 00:00:00 is 2020-07-10 15:00:00 UTC.
    let first = features[0]
        .column(0)
        .as_primitive::<TimestampMillisecondType>()
        .value(0);
    assert_eq!(first, 1_594_393_200_000);
    assert_eq!(features[0].column(0).null_count(), 0);
}
