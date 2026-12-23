//! Stage 1: CSV bytes → Arrow `RecordBatch`.
//!
//! Split in two so the expensive part can run on several cores:
//!
//! - [`CsvBatchReader`] owns the byte stream. It reads the header, then cuts
//!   the rest into *chunks* of whole lines (`batch_rows` lines each). Cutting
//!   is cheap: one pass looking for newlines, skipping any inside quotes.
//! - [`ChunkParser`] turns one chunk into a batch. It holds no stream state,
//!   so any number of threads can share it (see `pipeline.rs`).
//!
//! A batch has the *raw* schema: a nullable `timestamp` (null means "could
//! not parse", decided later by `validate`), then every tag as `Float64`,
//! then every label as `Int8`. Tags and labels each keep their CSV order.

use std::fs::File;
use std::io::{BufReader, Read};
use std::path::{Path, PathBuf};
use std::sync::Arc;

use arrow_array::builder::{Float64Builder, Int8Builder, TimestampMillisecondBuilder};
use arrow_array::{ArrayRef, RecordBatch};
use arrow_schema::{DataType, Field, Schema, SchemaRef, TimeUnit};
use flate2::read::MultiGzDecoder;
use hai_schema::{ColumnRole, IssueCounts, SourceTz, SplitSchema, parse_local_timestamp_ms};

use crate::IngestError;

/// Rows per batch. 64k rows × ~85 columns × 8 bytes ≈ 44 MB per batch.
pub const DEFAULT_BATCH_ROWS: usize = 65_536;

/// Bytes pulled from the source per read call.
const READ_BLOCK: usize = 1 << 20;

/// Largest chunk we will buffer while looking for line ends (~4× a normal
/// 64k-row HAI chunk).
const MAX_CHUNK_BYTES: usize = 256 << 20;

/// Where the chunk scanner is within a CSV record. Mirrors the csv crate's
/// rules: a quote opens a quoted field only as the first byte of a field,
/// and `""` inside a quoted field is an escaped quote.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Scan {
    FieldStart,
    Unquoted,
    Quoted,
    /// Just saw `"` inside a quoted field: `"` next means an escaped quote.
    QuoteInQuoted,
}

/// Streams a HAI CSV (plain or `.gz`) as line-aligned chunks or batches.
pub struct CsvBatchReader {
    inner: Box<dyn Read + Send>,
    parser: Arc<ChunkParser>,
    batch_rows: usize,
    path: PathBuf,
    /// Bytes read but not yet handed out.
    carry: Vec<u8>,

    /// How far into `carry` we have scanned for line ends.
    scanned: usize,
    /// Complete lines found in `carry[..scanned]`.
    lines: usize,
    /// Scanner state at `carry[scanned]`.
    state: Scan,
    delimiter: u8,
    eof: bool,
}

impl CsvBatchReader {
    /// Open a file. Files ending in `.gz` are decompressed on the fly.
    ///
    /// # Errors
    /// I/O failures and unusable headers.
    pub fn open(path: &Path, tz: SourceTz, batch_rows: usize) -> Result<Self, IngestError> {
        let file = File::open(path).map_err(IngestError::io(path))?;
        let inner: Box<dyn Read + Send> = if path.extension().is_some_and(|e| e == "gz") {
            Box::new(MultiGzDecoder::new(BufReader::with_capacity(
                READ_BLOCK, file,
            )))
        } else {
            Box::new(file)
        };
        Self::from_reader(inner, path, tz, batch_rows)
    }

    /// Build a reader over any byte stream (used by tests and benches).
    ///
    /// The delimiter is detected from the header: HAI 20.07 uses `;`, later
    /// versions use `,`.
    ///
    /// # Errors
    /// I/O failures and unusable headers.
    pub fn from_reader(
        mut inner: Box<dyn Read + Send>,
        path: &Path,
        tz: SourceTz,
        batch_rows: usize,
    ) -> Result<Self, IngestError> {
        let header_err = |reason: String| IngestError::Header {
            path: path.to_owned(),
            reason,
        };
        let mut first_line = Vec::new();
        let mut byte = [0u8; 1];
        loop {
            let n = inner.read(&mut byte).map_err(IngestError::io(path))?;
            if n == 0 || byte[0] == b'\n' {
                break;
            }
            first_line.push(byte[0]);
            if first_line.len() > READ_BLOCK {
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
        let mut header_reader = csv::ReaderBuilder::new()
            .delimiter(delimiter)
            .has_headers(false)
            .from_reader(first_line.as_slice());
        let mut record = csv::StringRecord::new();
        header_reader
            .read_record(&mut record)
            .map_err(|e| header_err(e.to_string()))?;
        let header: Vec<String> = record.iter().map(str::to_owned).collect();
        let schema = SplitSchema::from_header(&header).map_err(|e| header_err(e.to_string()))?;
        let parser = ChunkParser {
            raw_schema: raw_schema(&schema, &header),
            tag_names: schema.tag_names(),
            label_names: schema.label_names(),
            schema,
            tz,
            delimiter,
            path: path.to_owned(),
        };
        Ok(Self {
            inner,
            parser: Arc::new(parser),
            batch_rows: batch_rows.max(1),
            path: path.to_owned(),
            carry: Vec::new(),
            scanned: 0,
            lines: 0,
            state: Scan::FieldStart,
            delimiter,
            eof: false,
        })
    }

    /// Column roles and output schemas for this file.
    #[must_use]
    pub fn split_schema(&self) -> &SplitSchema {
        &self.parser.schema
    }

    /// The parser for this file's chunks, shareable across threads.
    #[must_use]
    pub fn parser(&self) -> Arc<ChunkParser> {
        Arc::clone(&self.parser)
    }

    /// The next `batch_rows` complete lines as raw bytes, or `None` at end of
    /// input. The last chunk may be shorter and may lack a final newline.
    ///
    /// # Errors
    /// I/O failures (including a corrupt gzip stream).
    pub fn next_chunk(&mut self) -> Result<Option<Vec<u8>>, IngestError> {
        loop {
            if let Some(end) = self.scan_for_split() {
                let rest = self.carry.split_off(end);
                let chunk = std::mem::replace(&mut self.carry, rest);
                self.scanned = 0;
                self.lines = 0;
                self.state = Scan::FieldStart;
                return Ok(Some(chunk));
            }
            if self.carry.len() > MAX_CHUNK_BYTES {
                return Err(IngestError::ChunkTooLarge {
                    path: self.path.clone(),
                    limit_mib: MAX_CHUNK_BYTES >> 20,
                });
            }
            if self.eof {
                self.scanned = 0;
                self.lines = 0;
                return Ok((!self.carry.is_empty()).then(|| std::mem::take(&mut self.carry)));
            }
            // `take` + `read_to_end` appends without zero-filling a buffer first.
            let n = (&mut self.inner)
                .take(READ_BLOCK as u64)
                .read_to_end(&mut self.carry)
                .map_err(IngestError::io(&self.path))?;
            self.eof = n == 0;
        }
    }

    /// Scan new bytes for line ends outside quotes; return the split point
    /// once `batch_rows` lines are complete.
    fn scan_for_split(&mut self) -> Option<usize> {
        let region = &self.carry[self.scanned..];
        // Fast path for the common case (HAI has no quotes at all): outside a
        // quoted field and no quote ahead, only newlines matter.
        if matches!(self.state, Scan::FieldStart | Scan::Unquoted) && !region.contains(&b'"') {
            let mut from = 0;
            while let Some(pos) = region[from..].iter().position(|&b| b == b'\n') {
                from += pos + 1;
                self.lines += 1;
                if self.lines == self.batch_rows {
                    self.state = Scan::FieldStart;
                    return Some(self.scanned + from);
                }
            }
            self.state = match region.last() {
                Some(b'\n' | b'\r') => Scan::FieldStart,
                Some(&d) if d == self.delimiter => Scan::FieldStart,
                Some(_) => Scan::Unquoted,
                None => self.state,
            };
            self.scanned = self.carry.len();
            return None;
        }
        for (offset, &b) in self.carry[self.scanned..].iter().enumerate() {
            self.state = match (self.state, b) {
                (Scan::Quoted, b'"') => Scan::QuoteInQuoted,
                (Scan::FieldStart | Scan::QuoteInQuoted, b'"') | (Scan::Quoted, _) => Scan::Quoted,
                (_, b'\n') => {
                    self.lines += 1;
                    if self.lines == self.batch_rows {
                        self.state = Scan::FieldStart;
                        return Some(self.scanned + offset + 1);
                    }
                    Scan::FieldStart
                }
                (_, b'\r') => Scan::FieldStart,
                (_, d) if d == self.delimiter => Scan::FieldStart,
                _ => Scan::Unquoted,
            };
        }
        self.scanned = self.carry.len();
        None
    }

    /// Read and parse the next batch on this thread, or `None` at end of file.
    ///
    /// # Errors
    /// Only stream-level failures; bad rows and cells are counted in `issues`.
    pub fn next_batch(
        &mut self,
        issues: &mut IssueCounts,
    ) -> Result<Option<RecordBatch>, IngestError> {
        while let Some(chunk) = self.next_chunk()? {
            if let Some(batch) = self.parser.parse(&chunk, issues)? {
                return Ok(Some(batch));
            }
        }
        Ok(None)
    }
}

/// Parses line-aligned CSV chunks (no header) into raw batches.
#[derive(Debug)]
pub struct ChunkParser {
    schema: SplitSchema,
    raw_schema: SchemaRef,
    tag_names: Vec<String>,
    label_names: Vec<String>,
    tz: SourceTz,
    delimiter: u8,
    path: PathBuf,
}

impl ChunkParser {
    /// Parse one chunk. Returns `None` if it holds no data rows.
    ///
    /// One Arrow builder per column, filled cell by cell: no per-row struct
    /// and no per-row allocation (`ByteRecord` reuses its buffer).
    ///
    /// # Errors
    /// Only if the CSV reader or Arrow fails on the chunk as a whole; bad rows
    /// and cells are counted in `issues`.
    pub fn parse(
        &self,
        chunk: &[u8],
        issues: &mut IssueCounts,
    ) -> Result<Option<RecordBatch>, IngestError> {
        let mut reader = csv::ReaderBuilder::new()
            .delimiter(self.delimiter)
            .has_headers(false)
            .flexible(true) // we count wrong-length rows ourselves instead of failing
            .from_reader(chunk);
        let n_cols = self.schema.roles.len();
        let capacity = newline_count(chunk) + 1;
        let mut ts = TimestampMillisecondBuilder::with_capacity(capacity).with_timezone("UTC");
        let mut tags: Vec<Float64Builder> = (0..self.tag_names.len())
            .map(|_| Float64Builder::with_capacity(capacity))
            .collect();
        let mut labels: Vec<Int8Builder> = (0..self.label_names.len())
            .map(|_| Int8Builder::with_capacity(capacity))
            .collect();

        let mut record = csv::ByteRecord::new();
        let mut rows = 0usize;
        while reader
            .read_byte_record(&mut record)
            .map_err(|source| IngestError::Csv {
                path: self.path.clone(),
                source,
            })?
        {
            issues.rows_read += 1;
            if record.len() != n_cols {
                issues.wrong_field_count_rows += 1;
                continue;
            }
            let (mut t, mut l) = (0, 0);
            for (cell, role) in record.iter().zip(&self.schema.roles) {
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

/// Number of newlines in a chunk, to size the builders once.
// Runs once per 64k-row chunk; not worth the `bytecount` dependency.
#[allow(clippy::naive_bytecount)]
fn newline_count(bytes: &[u8]) -> usize {
    bytes.iter().filter(|&&b| b == b'\n').count()
}

/// Parse one tag cell. Empty or non-numeric → `None` and counted as
/// unparseable; NaN/±inf → `None` and counted as non-finite.
fn parse_tag(cell: &[u8], name: &str, issues: &mut IssueCounts) -> Option<f64> {
    let parsed = crate::number::parse_f64(cell.trim_ascii());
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
    use arrow_array::types::{Float64Type, Int8Type};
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
        // A bad label is unknown, not "normal".
        let attack = batch.column(3).as_primitive::<Int8Type>();
        assert_eq!(attack.iter().collect::<Vec<_>>(), [Some(0), Some(1), None]);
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
    fn chunks_never_split_a_quoted_newline() {
        let csv = "time,a\n1970-01-01 00:00:00,\"1\n2\"\n1970-01-01 00:00:01,3\n";
        let mut r = reader(csv, 1).unwrap();
        let first = r.next_chunk().unwrap().unwrap();
        assert_eq!(first, b"1970-01-01 00:00:00,\"1\n2\"\n");
        assert_eq!(r.next_chunk().unwrap().unwrap(), b"1970-01-01 00:00:01,3\n");
        assert!(r.next_chunk().unwrap().is_none());
    }

    #[test]
    fn stray_mid_field_quote_does_not_open_a_quoted_field() {
        // `1a"b` is not quoted (the quote is not the first byte), so the
        // newline after it ends the record.
        let csv = "time,a\n1970-01-01 00:00:00,1a\"b\n1970-01-01 00:00:01,\"x\ny\"\n";
        let mut r = reader(csv, 1).unwrap();
        assert_eq!(
            r.next_chunk().unwrap().unwrap(),
            b"1970-01-01 00:00:00,1a\"b\n"
        );
        assert_eq!(
            r.next_chunk().unwrap().unwrap(),
            b"1970-01-01 00:00:01,\"x\ny\"\n"
        );
    }

    #[test]
    fn last_line_without_newline_is_kept() {
        let mut r = reader("time,a\n1970-01-01 00:00:00,1", 8).unwrap();
        let batch = r.next_batch(&mut IssueCounts::default()).unwrap().unwrap();
        assert_eq!(batch.num_rows(), 1);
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

        /// Cutting into chunks never changes what the csv crate sees: rows,
        /// counts and values are the same for any batch size.
        #[test]
        fn chunking_does_not_change_the_result(
            body in "([0-9a-z\",;.\n\r]|1970-01-01 00:00:0[0-9]){0,400}",
            batch_rows in 1usize..9,
        ) {
            let text = format!("time,a,attack\n{body}");
            let run = |rows: usize| {
                let mut r = CsvBatchReader::from_reader(
                    Box::new(std::io::Cursor::new(text.clone().into_bytes())), Path::new("p.csv"), SourceTz::UTC, rows,
                ).unwrap();
                let mut issues = IssueCounts::default();
                let mut batches = Vec::new();
                while let Some(b) = r.next_batch(&mut issues).unwrap() {
                    batches.push(b);
                }
                let all = if batches.is_empty() {
                    None
                } else {
                    Some(arrow_select::concat::concat_batches(&batches[0].schema(), &batches).unwrap())
                };
                (issues, all)
            };
            let (whole_issues, whole) = run(usize::MAX);
            let (cut_issues, cut) = run(batch_rows);
            prop_assert_eq!(whole_issues, cut_issues);
            prop_assert_eq!(whole, cut);
        }
    }
}
