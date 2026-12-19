//! Stage 1: CSV bytes → Arrow `RecordBatch`.
//!
//! The output batch has the *raw* schema: a nullable `timestamp` (null means
//! "could not parse", decided later by `validate`), then every tag as
//! `Float64`, then every label as `Int8`. Tags and labels each keep their CSV
//! order, but the batch is regrouped as timestamp, tags, labels.

use std::fs::File;
use std::io::{BufReader, Read};
use std::path::Path;
use std::sync::Arc;

use arrow_array::builder::{Float64Builder, Int8Builder, TimestampMillisecondBuilder};
use arrow_array::{ArrayRef, RecordBatch};
use arrow_schema::{DataType, Field, Schema, SchemaRef, TimeUnit};
use flate2::read::MultiGzDecoder;
use hai_schema::{ColumnRole, IssueCounts, SourceTz, SplitSchema, parse_local_timestamp_ms};

use crate::IngestError;

/// Rows per batch. 64k rows × ~85 columns × 8 bytes ≈ 44 MB per batch.
pub const DEFAULT_BATCH_ROWS: usize = 65_536;

/// Streams a HAI CSV (plain or `.gz`) as Arrow batches.
pub struct CsvBatchReader {
    reader: csv::Reader<Box<dyn Read>>,
    schema: SplitSchema,
    raw_schema: SchemaRef,
    tz: SourceTz,
    batch_rows: usize,
    record: csv::ByteRecord,
    path: std::path::PathBuf,
    tag_names: Vec<String>,
    label_names: Vec<String>,
}

impl CsvBatchReader {
    /// Open a file. Files ending in `.gz` are decompressed on the fly.
    ///
    /// The delimiter is detected from the header: HAI 20.07 uses `;`, later
    /// versions use `,`.
    ///
    /// # Errors
    /// I/O failures and unusable headers.
    pub fn open(path: &Path, tz: SourceTz, batch_rows: usize) -> Result<Self, IngestError> {
        let file = File::open(path).map_err(IngestError::io(path))?;
        let inner: Box<dyn Read> = if path.extension().is_some_and(|e| e == "gz") {
            Box::new(MultiGzDecoder::new(BufReader::with_capacity(1 << 20, file)))
        } else {
            Box::new(file)
        };
        Self::from_reader(inner, path, tz, batch_rows)
    }

    /// Build a reader over any byte stream (used by tests and benches).
    ///
    /// # Errors
    /// I/O failures and unusable headers.
    pub fn from_reader(
        mut inner: Box<dyn Read>,
        path: &Path,
        tz: SourceTz,
        batch_rows: usize,
    ) -> Result<Self, IngestError> {
        let header_err = |reason: String| IngestError::Header {
            path: path.to_owned(),
            reason,
        };
        // Peek at the first line to pick the delimiter, then hand the bytes
        // we consumed back to the CSV reader by chaining them in front.
        let mut first_line = Vec::new();
        let mut byte = [0u8; 1];
        loop {
            let n = inner.read(&mut byte).map_err(IngestError::io(path))?;
            if n == 0 || byte[0] == b'\n' {
                break;
            }
            first_line.push(byte[0]);
            if first_line.len() > 1 << 20 {
                return Err(header_err("first line is longer than 1 MiB".into()));
            }
        }
        // Drop a UTF-8 byte-order mark so it does not stick to the first column name.
        if first_line.starts_with(b"\xEF\xBB\xBF") {
            first_line.drain(..3);
        }
        if first_line.is_empty() {
            return Err(header_err("file is empty".into()));
        }
        let delimiter = if first_line.contains(&b';') && !first_line.contains(&b',') {
            b';'
        } else {
            b','
        };
        first_line.push(b'\n');
        let chained: Box<dyn Read> = Box::new(std::io::Cursor::new(first_line).chain(inner));

        let mut reader = csv::ReaderBuilder::new()
            .delimiter(delimiter)
            .has_headers(true)
            .flexible(true) // we count wrong-length rows ourselves instead of failing
            .buffer_capacity(1 << 20)
            .from_reader(chained);
        let header: Vec<String> = reader
            .headers()
            .map_err(|e| header_err(e.to_string()))?
            .iter()
            .map(str::to_owned)
            .collect();
        let schema = SplitSchema::from_header(&header).map_err(|e| header_err(e.to_string()))?;
        let raw_schema = raw_schema(&schema, &header);
        let tag_names = schema.tag_names();
        let label_names = schema.label_names();
        Ok(Self {
            reader,
            schema,
            raw_schema,
            tz,
            batch_rows,
            record: csv::ByteRecord::new(),
            path: path.to_owned(),
            tag_names,
            label_names,
        })
    }

    /// Column roles and output schemas for this file.
    #[must_use]
    pub fn split_schema(&self) -> &SplitSchema {
        &self.schema
    }

    /// Read the next batch, or `None` at end of file.
    ///
    /// LEARN: this is the hot loop of the whole pipeline. We keep one Arrow
    /// *builder* per column and push each cell straight into it, so there is
    /// no per-row struct and no per-row allocation: `ByteRecord` reuses its
    /// buffer, and builders grow geometrically.
    ///
    /// # Errors
    /// Only stream-level failures; bad rows and cells are counted in `issues`.
    pub fn next_batch(
        &mut self,
        issues: &mut IssueCounts,
    ) -> Result<Option<RecordBatch>, IngestError> {
        let n_cols = self.schema.roles.len();
        let mut ts =
            TimestampMillisecondBuilder::with_capacity(self.batch_rows).with_timezone("UTC");
        let mut tags: Vec<Float64Builder> = (0..self.schema.tag_indices.len())
            .map(|_| Float64Builder::with_capacity(self.batch_rows))
            .collect();
        let mut labels: Vec<Int8Builder> = (0..self.schema.label_indices.len())
            .map(|_| Int8Builder::with_capacity(self.batch_rows))
            .collect();

        let mut rows = 0usize;
        while rows < self.batch_rows {
            let more = self
                .reader
                .read_byte_record(&mut self.record)
                .map_err(|source| IngestError::Csv {
                    path: self.path.clone(),
                    source,
                })?;
            if !more {
                break;
            }
            issues.rows_read += 1;
            if self.record.len() != n_cols {
                issues.wrong_field_count_rows += 1;
                continue;
            }
            let (mut t, mut l) = (0, 0);
            for (cell, role) in self.record.iter().zip(&self.schema.roles) {
                match role {
                    ColumnRole::Time => {
                        ts.append_option(parse_local_timestamp_ms(cell, self.tz).ok());
                    }
                    ColumnRole::Tag => {
                        tags[t].append_option(parse_tag(cell, &self.tag_names[t], issues));
                        t += 1;
                    }
                    ColumnRole::Label => {
                        labels[l].append_option(parse_label(cell, &self.label_names[l], issues));
                        l += 1;
                    }
                }
            }
            rows += 1;
        }
        if rows == 0 {
            return Ok(None);
        }

        let mut columns: Vec<ArrayRef> = Vec::with_capacity(1 + tags.len() + labels.len());
        columns.push(Arc::new(ts.finish()));
        columns.extend(tags.iter_mut().map(|b| Arc::new(b.finish()) as ArrayRef));
        columns.extend(labels.iter_mut().map(|b| Arc::new(b.finish()) as ArrayRef));
        Ok(Some(RecordBatch::try_new(
            Arc::clone(&self.raw_schema),
            columns,
        )?))
    }
}

/// Parse one tag cell. Empty or non-numeric → `None` and counted as
/// unparseable; NaN/±inf → `None` and counted as non-finite.
fn parse_tag(cell: &[u8], name: &str, issues: &mut IssueCounts) -> Option<f64> {
    let parsed = std::str::from_utf8(cell.trim_ascii())
        .ok()
        .and_then(|s| s.parse::<f64>().ok());
    match parsed {
        Some(v) if v.is_finite() => Some(v),
        Some(_) => {
            *issues.non_finite_values.entry(name.to_owned()).or_default() += 1;
            None
        }
        None => {
            *issues
                .unparseable_values
                .entry(name.to_owned())
                .or_default() += 1;
            None
        }
    }
}

/// Labels are 0/1 in HAI. Anything else is counted as unparseable.
fn parse_label(cell: &[u8], name: &str, issues: &mut IssueCounts) -> Option<i8> {
    match cell.trim_ascii() {
        b"0" | b"0.0" => Some(0),
        b"1" | b"1.0" => Some(1),
        _ => {
            *issues
                .unparseable_values
                .entry(name.to_owned())
                .or_default() += 1;
            None
        }
    }
}

/// Raw schema: nullable timestamp, tags, labels, in output order.
fn raw_schema(schema: &SplitSchema, header: &[String]) -> SchemaRef {
    let ts = Field::new(
        hai_schema::TIMESTAMP_COLUMN,
        DataType::Timestamp(TimeUnit::Millisecond, Some("UTC".into())),
        true,
    );
    let tags = schema
        .tag_indices
        .iter()
        .map(|&i| Field::new(header[i].trim(), DataType::Float64, true));
    let labels = schema
        .label_indices
        .iter()
        .map(|&i| Field::new(header[i].trim(), DataType::Int8, true));
    Arc::new(Schema::new(
        std::iter::once(ts)
            .chain(tags)
            .chain(labels)
            .collect::<Vec<_>>(),
    ))
}

#[cfg(test)]
mod tests {
    use super::*;
    use arrow_array::Array;
    use arrow_array::cast::AsArray;
    use arrow_array::types::Float64Type;
    use proptest::prelude::*;
    use std::fmt::Write;

    fn reader(text: &str, batch_rows: usize) -> Result<CsvBatchReader, IngestError> {
        CsvBatchReader::from_reader(
            Box::new(std::io::Cursor::new(text.as_bytes().to_vec())),
            Path::new("test.csv"),
            SourceTz::UTC,
            batch_rows,
        )
    }

    #[test]
    fn reads_values_and_counts_bad_cells() {
        let csv = "time,a,b,attack\n\
                   1970-01-01 00:00:00,1.5,2,0\n\
                   1970-01-01 00:00:01,x,NaN,1\n\
                   1970-01-01 00:00:02,3\n\
                   garbage,4,5,7\n";
        let mut r = reader(csv, 1024).unwrap();
        let mut issues = IssueCounts::default();
        let batch = r.next_batch(&mut issues).unwrap().unwrap();
        assert!(r.next_batch(&mut issues).unwrap().is_none());

        assert_eq!(issues.rows_read, 4);
        assert_eq!(issues.wrong_field_count_rows, 1);
        assert_eq!(batch.num_rows(), 3);
        assert_eq!(issues.unparseable_values.get("a"), Some(&1));
        assert_eq!(issues.non_finite_values.get("b"), Some(&1));
        assert_eq!(issues.unparseable_values.get("attack"), Some(&1));
        // The garbage timestamp stays as a null for `validate` to handle.
        assert_eq!(batch.column(0).null_count(), 1);
        let a = batch.column(1).as_primitive::<Float64Type>();
        assert!((a.value(0) - 1.5).abs() < f64::EPSILON);
        assert!(a.is_null(1));
    }

    #[test]
    fn utf8_bom_is_ignored() {
        let mut r = reader("\u{feff}time,a\n1970-01-01 00:00:00,1\n", 8).unwrap();
        let batch = r.next_batch(&mut IssueCounts::default()).unwrap().unwrap();
        assert_eq!(batch.num_rows(), 1);
    }

    #[test]
    fn semicolon_delimiter_is_detected() {
        let mut r = reader("time;a\n1970-01-01 00:00:00;1\n", 8).unwrap();
        let batch = r.next_batch(&mut IssueCounts::default()).unwrap().unwrap();
        assert_eq!(batch.num_columns(), 2);
    }

    #[test]
    fn splits_into_batches() {
        let mut csv = String::from("time,a\n");
        for s in 0..10 {
            writeln!(csv, "1970-01-01 00:00:{s:02},{s}").unwrap();
        }
        let mut r = reader(&csv, 4).unwrap();
        let mut issues = IssueCounts::default();
        let sizes: Vec<usize> = std::iter::from_fn(|| r.next_batch(&mut issues).unwrap())
            .map(|b| b.num_rows())
            .collect();
        assert_eq!(sizes, [4, 4, 2]);
    }

    #[test]
    fn empty_file_is_a_header_error() {
        assert!(matches!(reader("", 8), Err(IngestError::Header { .. })));
    }

    proptest! {
        /// Parsing never panics, whatever bytes follow a valid header.
        #[test]
        fn never_panics_on_arbitrary_body(body in proptest::collection::vec(any::<u8>(), 0..2000)) {
            let mut text = b"time,a,attack\n".to_vec();
            text.extend(body);
            let mut r = CsvBatchReader::from_reader(
                Box::new(std::io::Cursor::new(text)), Path::new("p.csv"), SourceTz::UTC, 7,
            ).unwrap();
            let mut issues = IssueCounts::default();
            while let Ok(Some(_)) = r.next_batch(&mut issues) {}
        }
    }
}
