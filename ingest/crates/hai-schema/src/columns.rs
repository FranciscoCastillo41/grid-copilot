//! Column roles and the Arrow schemas of `sensor_frame.v1`.
//!
//! A HAI CSV has one time column, one column per sensor tag, and (in test
//! files) one or more `attack*` label columns. The contract says labels go to
//! a *separate* file, so a model can never read them by accident. This module
//! decides which column is which, once, from the header.

use std::collections::HashMap;
use std::sync::Arc;

use arrow_schema::{DataType, Field, Schema, SchemaRef, TimeUnit};
use thiserror::Error;

/// Name and version of the contract the output follows.
pub const SCHEMA_VERSION: &str = "sensor_frame.v1";

/// Output column holding UTC timestamps in both feature and label files.
pub const TIMESTAMP_COLUMN: &str = "timestamp";

/// What a CSV column is used for.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ColumnRole {
    /// The local wall-clock time column (`time` or `timestamp`).
    Time,
    /// A sensor or actuator tag, stored as `Float64`.
    Tag,
    /// An attack label (`attack`, `attack_P1`, ... or `label` in HAI 23.05
    /// label files), stored as `Int8`.
    Label,
}

/// Why a header could not be turned into a schema.
#[derive(Debug, Error, PartialEq, Eq)]
pub enum SchemaError {
    /// No column called `time` or `timestamp`.
    #[error("header has no time column (expected `time` or `timestamp`)")]
    NoTimeColumn,
    /// The same name appears twice.
    #[error("header repeats column {0:?}")]
    DuplicateColumn(String),
    /// A column name is empty.
    #[error("header has an empty column name at position {0}")]
    EmptyColumn(usize),
}

/// The roles of every CSV column plus the two output schemas.
#[derive(Debug, Clone)]
pub struct SplitSchema {
    /// Role of each CSV column, in CSV order.
    pub roles: Vec<ColumnRole>,
    /// Index of the time column in the CSV.
    pub time_index: usize,
    /// CSV indices of tag columns, in CSV order.
    pub tag_indices: Vec<usize>,
    /// CSV indices of label columns, in CSV order.
    pub label_indices: Vec<usize>,
    /// Schema of the feature file: `timestamp` then every tag.
    pub features: SchemaRef,
    /// Schema of the label file: `timestamp` then every label. `None` when
    /// the split has no labels (HAI train files in some versions).
    pub labels: Option<SchemaRef>,
}

impl SplitSchema {
    /// Classify a CSV header.
    ///
    /// # Errors
    /// See [`SchemaError`].
    pub fn from_header<S: AsRef<str>>(header: &[S]) -> Result<Self, SchemaError> {
        let mut seen = HashMap::new();
        let mut roles = Vec::with_capacity(header.len());
        let mut time_index = None;
        for (i, name) in header.iter().map(AsRef::as_ref).map(str::trim).enumerate() {
            if name.is_empty() {
                return Err(SchemaError::EmptyColumn(i));
            }
            if seen.insert(name.to_owned(), i).is_some() {
                return Err(SchemaError::DuplicateColumn(name.to_owned()));
            }
            let role = classify(name);
            if role == ColumnRole::Time {
                if time_index.is_some() {
                    return Err(SchemaError::DuplicateColumn(name.to_owned()));
                }
                time_index = Some(i);
            }
            roles.push(role);
        }
        let time_index = time_index.ok_or(SchemaError::NoTimeColumn)?;
        let pick = |want: ColumnRole| -> Vec<usize> {
            roles
                .iter()
                .enumerate()
                .filter(|(_, r)| **r == want)
                .map(|(i, _)| i)
                .collect()
        };
        let tag_indices = pick(ColumnRole::Tag);
        let label_indices = pick(ColumnRole::Label);

        let name = |i: usize| header[i].as_ref().trim().to_owned();
        let features = build_schema(
            tag_indices
                .iter()
                .map(|&i| Field::new(name(i), DataType::Float64, true)),
        );
        let labels = (!label_indices.is_empty()).then(|| {
            build_schema(
                label_indices
                    .iter()
                    .map(|&i| Field::new(name(i), DataType::Int8, true)),
            )
        });

        Ok(Self {
            roles,
            time_index,
            tag_indices,
            label_indices,
            features,
            labels,
        })
    }

    /// Names of the tag columns, in output order.
    #[must_use]
    pub fn tag_names(&self) -> Vec<String> {
        self.features
            .fields()
            .iter()
            .skip(1)
            .map(|f| f.name().clone())
            .collect()
    }

    /// Names of the label columns, in output order.
    #[must_use]
    pub fn label_names(&self) -> Vec<String> {
        self.labels
            .as_ref()
            .map(|s| {
                s.fields()
                    .iter()
                    .skip(1)
                    .map(|f| f.name().clone())
                    .collect()
            })
            .unwrap_or_default()
    }
}

fn classify(name: &str) -> ColumnRole {
    let lower = name.to_ascii_lowercase();
    if lower == "time" || lower == "timestamp" {
        ColumnRole::Time
    } else if lower.starts_with("attack") || lower == "label" {
        ColumnRole::Label
    } else {
        ColumnRole::Tag
    }
}

fn timestamp_field() -> Field {
    Field::new(
        TIMESTAMP_COLUMN,
        DataType::Timestamp(TimeUnit::Millisecond, Some("UTC".into())),
        false,
    )
}

fn build_schema(rest: impl Iterator<Item = Field>) -> SchemaRef {
    let fields: Vec<Field> = std::iter::once(timestamp_field()).chain(rest).collect();
    let metadata = HashMap::from([("schema_version".to_owned(), SCHEMA_VERSION.to_owned())]);
    Arc::new(Schema::new_with_metadata(fields, metadata))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn splits_time_tags_and_labels() {
        let s = SplitSchema::from_header(&["time", "P1_B2004", "P1_FT01", "attack", "attack_P1"])
            .unwrap();
        assert_eq!(s.time_index, 0);
        assert_eq!(s.tag_names(), ["P1_B2004", "P1_FT01"]);
        assert_eq!(s.label_names(), ["attack", "attack_P1"]);
        assert_eq!(s.features.field(0).name(), TIMESTAMP_COLUMN);
        assert!(
            s.features
                .fields()
                .iter()
                .all(|f| !f.name().starts_with("attack"))
        );
    }

    #[test]
    fn train_files_without_labels_have_no_label_schema() {
        let s = SplitSchema::from_header(&["timestamp", "P1_B2004"]).unwrap();
        assert!(s.labels.is_none());
    }

    #[test]
    fn rejects_bad_headers() {
        assert_eq!(
            SplitSchema::from_header(&["P1"]).unwrap_err(),
            SchemaError::NoTimeColumn
        );
        assert!(matches!(
            SplitSchema::from_header(&["time", "a", "a"]),
            Err(SchemaError::DuplicateColumn(_))
        ));
        assert_eq!(
            SplitSchema::from_header(&["time", " "]).unwrap_err(),
            SchemaError::EmptyColumn(1)
        );
    }
}
