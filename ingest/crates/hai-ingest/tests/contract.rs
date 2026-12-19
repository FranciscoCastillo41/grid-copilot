//! Producer side of the `sensor_frame.v1` contract (`contracts/sensor_frame/`).
//!
//! 1. Ingesting the 10-minute HAI 21.03 slices reproduces the golden fixture in
//!    `contracts/fixtures/sensor_frame/21.03/` byte for byte. The Python
//!    consumer test (`contracts/python`) reads that same fixture, so producer
//!    and consumer are tested against identical bytes.
//! 2. The Arrow schema of every output matches `contracts/sensor_frame/columns.json`.
//!
//! If a change to the output is intended, it is a contract change: write an
//! ADR, bump the version in `contracts/sensor_frame/*.json`, then regenerate with
//! `UPDATE_GOLDEN=1 cargo nextest run -p hai-ingest --test contract`.

// Test helpers outside #[test] fns: a panic here is a test failure, which is what we want.
#![allow(clippy::unwrap_used)]

use std::collections::BTreeSet;
use std::fs::File;
use std::path::{Path, PathBuf};

use arrow_schema::{DataType, Schema, TimeUnit};
use hai_ingest::{IngestOptions, ingest_file};
use hai_schema::SCHEMA_VERSION;
use parquet::arrow::arrow_reader::ParquetRecordBatchReaderBuilder;
use serde_json::Value;

const SPLITS: [&str; 2] = ["train1", "test1"];

fn contracts() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../contracts")
}

fn golden_root() -> PathBuf {
    contracts().join("fixtures/sensor_frame/21.03")
}

fn spec() -> Value {
    let text = std::fs::read_to_string(contracts().join("sensor_frame/columns.json")).unwrap();
    serde_json::from_str(&text).unwrap()
}

fn ingest_fixtures(name: &str) -> PathBuf {
    let out = std::env::temp_dir().join(format!("hai-contract-{name}-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&out);
    let inputs = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../tests/fixtures/hai-21.03");
    let opts = IngestOptions::new(out.clone(), "21.03".to_owned());
    for split in SPLITS {
        ingest_file(&inputs.join(format!("{split}.csv.gz")), &opts).unwrap();
    }
    out.join("21.03")
}

/// Every file under `dir`, as paths relative to it.
fn files(dir: &Path) -> BTreeSet<PathBuf> {
    let mut out = BTreeSet::new();
    let mut stack = vec![dir.to_owned()];
    while let Some(d) = stack.pop() {
        for entry in std::fs::read_dir(&d).unwrap() {
            let path = entry.unwrap().path();
            if path.is_dir() {
                stack.push(path);
            } else {
                out.insert(path.strip_prefix(dir).unwrap().to_owned());
            }
        }
    }
    out
}

fn parquet_schema(path: &Path) -> Schema {
    let builder = ParquetRecordBatchReaderBuilder::try_new(File::open(path).unwrap()).unwrap();
    builder.schema().as_ref().clone()
}

/// The Arrow type a `columns.json` type string names. Only the types v1 uses; anything else fails the test.
fn arrow_type(spec_value: &Value) -> DataType {
    match spec_value.as_str().unwrap() {
        "Float64" => DataType::Float64,
        "Int8" => DataType::Int8,
        "Timestamp(Millisecond, \"UTC\")" => {
            DataType::Timestamp(TimeUnit::Millisecond, Some("UTC".into()))
        }
        other => panic!("columns.json names an Arrow type this test does not know: {other}"),
    }
}

fn is_forbidden_feature_name(spec: &Value, name: &str) -> bool {
    let rules = &spec["forbidden_feature_names"];
    assert_eq!(rules["case_insensitive"], Value::Bool(true));
    let lower = name.to_ascii_lowercase();
    let exact = rules["exact"].as_array().unwrap();
    let prefixes = rules["prefixes"].as_array().unwrap();
    exact.iter().any(|e| e.as_str().unwrap() == lower)
        || prefixes
            .iter()
            .any(|p| lower.starts_with(p.as_str().unwrap()))
}

#[test]
fn output_reproduces_the_golden_fixture_byte_for_byte() {
    let actual = ingest_fixtures("golden");
    for split in SPLITS {
        let (out, golden) = (actual.join(split), golden_root().join(split));
        if std::env::var_os("UPDATE_GOLDEN").is_some() {
            let _ = std::fs::remove_dir_all(&golden);
            for rel in files(&out) {
                std::fs::create_dir_all(golden.join(&rel).parent().unwrap()).unwrap();
                std::fs::copy(out.join(&rel), golden.join(&rel)).unwrap();
            }
        }
        assert_eq!(
            files(&out),
            files(&golden),
            "{split}: set of files differs from the golden fixture"
        );
        for rel in files(&out) {
            assert!(
                std::fs::read(out.join(&rel)).unwrap() == std::fs::read(golden.join(&rel)).unwrap(),
                "{split}/{} differs from the golden fixture; this is a contract change (see module docs)",
                rel.display()
            );
        }
    }
}

#[test]
fn spec_names_the_version_the_producer_writes() {
    let spec = spec();
    assert_eq!(spec["schema_metadata"]["schema_version"], SCHEMA_VERSION);
    assert_eq!(
        spec["version"].as_str().unwrap().split('.').next(),
        Some("1")
    );
}

#[test]
fn output_schemas_follow_the_columns_spec() {
    let spec = spec();
    let ts = &spec["timestamp"];
    let expected_ts = arrow_type(&ts["arrow_type"]);
    let root = ingest_fixtures("schema");
    for split in SPLITS {
        for (kind, value_type, nullable_key) in [
            (
                "features",
                arrow_type(&spec["features"]["tag_arrow_type"]),
                &spec["features"]["tag_nullable"],
            ),
            (
                "labels",
                arrow_type(&spec["labels"]["label_arrow_type"]),
                &spec["labels"]["label_nullable"],
            ),
        ] {
            let schema = parquet_schema(&root.join(split).join(kind).join("part-00000.parquet"));
            assert_eq!(
                schema.metadata().get("schema_version").map(String::as_str),
                spec["schema_metadata"]["schema_version"].as_str(),
                "{split}/{kind}: schema_version metadata"
            );
            let first = schema.field(0);
            assert_eq!(first.name(), ts["name"].as_str().unwrap());
            assert_eq!(first.data_type(), &expected_ts);
            assert_eq!(first.is_nullable(), ts["nullable"].as_bool().unwrap());
            for field in schema.fields().iter().skip(1) {
                assert_eq!(
                    field.data_type(),
                    &value_type,
                    "{split}/{kind}/{}",
                    field.name()
                );
                assert_eq!(field.is_nullable(), nullable_key.as_bool().unwrap());
                let forbidden = is_forbidden_feature_name(&spec, field.name());
                if kind == "features" {
                    assert!(
                        !forbidden,
                        "{split}: {} leaked into the features",
                        field.name()
                    );
                } else {
                    let lower = field.name().to_ascii_lowercase();
                    assert!(
                        lower.starts_with("attack") || lower == "label",
                        "{split}: {} is not a label",
                        field.name()
                    );
                }
            }
        }
    }
}
