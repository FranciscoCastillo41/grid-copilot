//! `manifest.json`: what was produced, from what, and how.
//!
//! Consumers refuse data without a manifest. It holds no wall-clock time
//! and no absolute paths, so two runs on the same input write the same bytes.

use std::fmt::Write;
use std::fs::File;
use std::io::Read;
use std::path::Path;

use hai_schema::{IssueCounts, Policy};
use serde::Serialize;
use sha2::{Digest, Sha256};

use crate::IngestError;

/// Everything a consumer needs to trust one split's output.
#[derive(Debug, Clone, Serialize)]
pub struct Manifest {
    /// Contract the output follows (`sensor_frame.v1`).
    pub schema_version: String,
    /// HAI release, e.g. `21.03`.
    pub dataset_version: String,
    /// Split name, taken from the input file name (`train1`, `test2`, ...).
    pub split: String,
    /// The input file.
    pub source: FileEntry,
    /// Offset the local timestamps were converted from, e.g. `+09:00`.
    pub source_tz: String,
    /// First and last kept timestamp, RFC 3339 UTC.
    pub time_range: Option<[String; 2]>,
    /// Sensor tag columns in the feature file, in order.
    pub tags: Vec<String>,
    /// Label columns in the label file, in order.
    pub labels: Vec<String>,
    /// Output files, paths relative to the split directory.
    pub outputs: Vec<FileEntry>,
    /// The policy that was applied.
    pub policy: Policy,
    /// Issue counts.
    pub issues: IssueCounts,
    /// Program that wrote this.
    pub producer: String,
}

/// A file and its content hash.
#[derive(Debug, Clone, Serialize)]
pub struct FileEntry {
    /// File name (source) or path relative to the split directory (outputs).
    pub path: String,
    /// Lower-case hex SHA-256 of the bytes.
    pub sha256: String,
    /// Size in bytes.
    pub bytes: u64,
}

impl FileEntry {
    /// Hash a file on disk, recording it under `label`.
    ///
    /// # Errors
    /// I/O errors.
    pub fn hash(path: &Path, label: String) -> Result<Self, IngestError> {
        let mut file = File::open(path).map_err(IngestError::io(path))?;
        let mut hasher = Sha256::new();
        let mut buf = vec![0u8; 1 << 20];
        let mut bytes = 0u64;
        loop {
            let n = file.read(&mut buf).map_err(IngestError::io(path))?;
            if n == 0 {
                break;
            }
            hasher.update(&buf[..n]);
            bytes += n as u64;
        }
        let sha256 = hasher
            .finalize()
            .iter()
            .fold(String::with_capacity(64), |mut hex, b| {
                let _ = write!(hex, "{b:02x}");
                hex
            });
        Ok(Self {
            path: label,
            sha256,
            bytes,
        })
    }
}

impl Manifest {
    /// Write as pretty JSON with a trailing newline.
    ///
    /// # Errors
    /// I/O or JSON errors.
    pub fn write(&self, path: &Path) -> Result<(), IngestError> {
        let mut text = serde_json::to_string_pretty(self)?;
        text.push('\n');
        std::fs::write(path, text).map_err(IngestError::io(path))
    }
}
