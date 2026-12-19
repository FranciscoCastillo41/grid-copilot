//! HAI 23.05 keeps labels in a separate `label-<split>.csv`. These tests build that layout from scratch.

#![allow(clippy::unwrap_used)]

use std::fmt::Write;
use std::fs::File;
use std::path::{Path, PathBuf};

use arrow_array::cast::AsArray;
use arrow_array::types::Int8Type;
use hai_ingest::pipeline::{is_label_file, label_file_for};
use hai_ingest::{IngestError, IngestOptions, ingest_with_labels};
use parquet::arrow::arrow_reader::ParquetRecordBatchReaderBuilder;

fn scratch(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("hai-2305-{name}-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(dir.join("raw")).unwrap();
    dir
}

fn write_pair(dir: &Path, label_rows: usize, label_offset_s: usize) -> (PathBuf, PathBuf) {
    let mut features = String::from("timestamp,P1_A,P1_B\n");
    let mut labels = String::from("timestamp,label\n");
    for i in 0..10 {
        writeln!(features, "2022-08-12 16:00:{i:02},{i}.5,{}", 10 - i).unwrap();
    }
    for i in 0..label_rows {
        let s = i + label_offset_s;
        writeln!(
            labels,
            "2022-08-12 16:00:{s:02},{}",
            u8::from((3..6).contains(&i))
        )
        .unwrap();
    }
    let f = dir.join("raw/hai-test1.csv");
    let l = dir.join("raw/label-test1.csv");
    std::fs::write(&f, features).unwrap();
    std::fs::write(&l, labels).unwrap();
    (f, l)
}

#[test]
fn pairs_label_file_with_features() {
    let dir = scratch("ok");
    let (f, l) = write_pair(&dir, 10, 0);
    assert!(is_label_file(&l));
    assert_eq!(label_file_for(&f), Some(l.clone()));
    let opts = IngestOptions::new(dir.join("out"), "23.05".to_owned());
    let m = ingest_with_labels(&f, &l, &opts).unwrap();
    assert_eq!(m.split, "test1");
    assert_eq!(m.tags, vec!["P1_A", "P1_B"]);
    assert_eq!(m.labels, vec!["label"]);
    assert_eq!(m.outputs.len(), 2);
    let split = dir.join("out/23.05/test1");
    assert!(split.join("manifest.json").is_file());
    assert!(
        !dir.join("out/23.05/label-test1").exists(),
        "scratch split is removed"
    );
    let file = File::open(split.join("labels/part-00000.parquet")).unwrap();
    let batches: Vec<_> = ParquetRecordBatchReaderBuilder::try_new(file)
        .unwrap()
        .build()
        .unwrap()
        .map(Result::unwrap)
        .collect();
    let values: Vec<i8> = batches
        .iter()
        .flat_map(|b| b.column(1).as_primitive::<Int8Type>().values().to_vec())
        .collect();
    assert_eq!(values, vec![0, 0, 0, 1, 1, 1, 0, 0, 0, 0]);
    std::fs::remove_dir_all(&dir).unwrap();
}

#[test]
fn refuses_label_file_that_does_not_line_up() {
    for (name, rows, offset) in [("short", 9, 0), ("shifted", 10, 1)] {
        let dir = scratch(name);
        let (f, l) = write_pair(&dir, rows, offset);
        let opts = IngestOptions::new(dir.join("out"), "23.05".to_owned());
        let err = ingest_with_labels(&f, &l, &opts).unwrap_err();
        assert!(
            matches!(err, IngestError::LabelMismatch { .. }),
            "{name}: {err}"
        );
        assert!(
            !dir.join("out/23.05/test1/manifest.json").exists(),
            "{name}: no manifest for a split whose labels failed"
        );
        std::fs::remove_dir_all(&dir).unwrap();
    }
}
