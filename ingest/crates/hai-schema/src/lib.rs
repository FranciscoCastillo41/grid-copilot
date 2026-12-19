//! Types shared by every stage of the HAI ingest pipeline.
//!
//! This crate owns the *shape* of the data (`sensor_frame.v1`), not the
//! code that moves it. Keeping it free of I/O means the schema rules can be
//! tested in isolation and reused by `hai-replay` later.

pub mod columns;
pub mod issues;
pub mod time;

pub use columns::{ColumnRole, SCHEMA_VERSION, SchemaError, SplitSchema, TIMESTAMP_COLUMN};
pub use issues::{Action, IssueCounts, Policy};
pub use time::{SourceTz, TimeParseError, format_utc_ms, parse_local_timestamp_ms};
