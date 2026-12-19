//! The HAI ingest pipeline: **read → validate → write**.
//!
//! Each stage works on Arrow `RecordBatch`es (columnar, ~64k rows at a
//! time), so memory stays bounded no matter how big the input file is:
//!
//! 1. [`read`] parses CSV bytes into a batch. Bad cells become nulls and are
//!    counted; rows with the wrong number of fields are dropped and counted.
//! 2. [`validate`] looks at the time axis across batches: bad, duplicate and
//!    out-of-order timestamps, gaps, and constant columns.
//! 3. [`write`] splits features from labels and writes deterministic Parquet.
//!
//! [`pipeline::ingest_file`] composes the three and returns the
//! [`manifest::Manifest`] for one input file.

pub mod error;
pub mod manifest;
pub mod number;
pub mod parallel;
pub mod pipeline;
pub mod read;
pub mod report;
pub mod validate;
pub mod write;

pub use error::IngestError;
pub use manifest::Manifest;
pub use pipeline::{IngestOptions, ingest_file, ingest_with_labels};
