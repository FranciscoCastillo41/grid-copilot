//! Errors that stop a whole file. Bad *rows* are never errors: they are
//! counted in [`hai_schema::IssueCounts`].

use std::path::PathBuf;

use thiserror::Error;

/// A failure that makes a file impossible to ingest.
#[derive(Debug, Error)]
pub enum IngestError {
    /// Could not open, read or write a file.
    #[error("I/O error on {path}: {source}")]
    Io {
        /// File involved.
        path: PathBuf,
        /// Underlying error.
        source: std::io::Error,
    },
    /// The CSV header is missing or unusable.
    #[error("bad header in {path}: {reason}")]
    Header {
        /// File involved.
        path: PathBuf,
        /// What was wrong.
        reason: String,
    },
    /// The CSV reader failed in a way that is not a single bad row
    /// (for example a truncated gzip stream).
    #[error("CSV error in {path}: {source}")]
    Csv {
        /// File involved.
        path: PathBuf,
        /// Underlying error.
        source: csv::Error,
    },
    /// No line end was found within the chunk size limit (an unterminated
    /// quote, or a file whose lines end in a lone `\r`).
    #[error(
        "{path}: no line end within {limit_mib} MiB; unterminated quote or unsupported line endings?"
    )]
    ChunkTooLarge {
        /// File involved.
        path: PathBuf,
        /// The limit that was hit.
        limit_mib: usize,
    },
    /// A worker thread stopped without delivering its batch.
    #[error("a parser thread stopped before finishing chunk {0}")]
    WorkerLost(u64),
    /// The file has data rows, but the row policy dropped every one (for example a time format it cannot read).
    #[error(
        "{path}: all {rows_read} rows were dropped ({bad_timestamp} bad timestamp, {wrong_field_count} wrong field count)"
    )]
    NoRowsKept {
        /// The input file.
        path: PathBuf,
        /// Data rows in the file.
        rows_read: u64,
        /// Rows whose timestamp could not be parsed.
        bad_timestamp: u64,
        /// Rows with the wrong number of fields.
        wrong_field_count: u64,
    },
    /// The time axis is broken beyond what the row policy can absorb.
    #[error("time axis error: {0}")]
    TimeAxis(String),
    /// An output path would escape the output root (bad dataset version or split name).
    #[error("unsafe output name {0:?}: use letters, digits, '.', '-' or '_' only")]
    UnsafeName(String),
    /// Another run holds the lock on this split.
    #[error("another run is writing {path}; try again when it has finished")]
    SplitBusy {
        /// The split's output directory.
        path: PathBuf,
    },
    /// Building an Arrow array or batch failed (a bug, not bad data).
    #[error("Arrow error: {0}")]
    Arrow(#[from] arrow_schema::ArrowError),
    /// Writing Parquet failed.
    #[error("Parquet error: {0}")]
    Parquet(#[from] parquet::errors::ParquetError),
    /// A separate label file does not line up with its feature file (HAI 23.05 layout).
    #[error("label file {path} does not match its features: {reason}")]
    LabelMismatch {
        /// The label file.
        path: PathBuf,
        /// What differs.
        reason: String,
    },
    /// Serialising the manifest failed.
    #[error("JSON error: {0}")]
    Json(#[from] serde_json::Error),
}

impl IngestError {
    pub(crate) fn io(path: impl Into<PathBuf>) -> impl FnOnce(std::io::Error) -> Self {
        let path = path.into();
        move |source| Self::Io { path, source }
    }
}
