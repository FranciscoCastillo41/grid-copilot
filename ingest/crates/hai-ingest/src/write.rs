//! Stage 3: deterministic Parquet output.
//!
//! Features and labels go to *different files* so a model cannot read a
//! label by accident. Both files share the `timestamp` column for joins.
//!
//! LEARN: "deterministic" means the same input gives byte-identical files.
//! Parquet makes that easy as long as we (a) write rows in a stable order,
//! (b) fix the row-group size, and (c) put nothing time-dependent in the
//! metadata. `created_by` is a fixed string for that reason.

use std::fs::File;
use std::path::Path;
use std::sync::Arc;

use arrow_array::{ArrayRef, RecordBatch};
use arrow_schema::SchemaRef;
use hai_schema::SplitSchema;
use parquet::arrow::ArrowWriter;
use parquet::basic::{Compression, ZstdLevel};
use parquet::file::properties::{EnabledStatistics, WriterProperties};

use crate::IngestError;

/// Rows per row group. With ~85 `Float64` columns that is about 128 MiB
/// uncompressed, the target in the Phase 1 standard.
pub const ROW_GROUP_ROWS: usize = 196_608;

/// Writer properties shared by feature and label files.
///
/// # Errors
/// Only if the ZSTD level is invalid, which would be a bug.
pub fn writer_properties() -> Result<WriterProperties, IngestError> {
    Ok(WriterProperties::builder()
        .set_compression(Compression::ZSTD(ZstdLevel::try_new(3)?))
        .set_max_row_group_row_count(Some(ROW_GROUP_ROWS))
        .set_max_row_group_bytes(None)
        .set_statistics_enabled(EnabledStatistics::Page)
        .set_dictionary_enabled(true)
        .set_created_by(format!("hai-ingest {}", env!("CARGO_PKG_VERSION")))
        .build())
}

/// Writes one split's feature file and, if it has labels, its label file.
pub struct SplitWriter {
    features: ArrowWriter<File>,
    labels: Option<ArrowWriter<File>>,
    feature_schema: SchemaRef,
    label_schema: Option<SchemaRef>,
    n_tags: usize,
}

impl SplitWriter {
    /// Create the output files. Parent directories must exist.
    ///
    /// # Errors
    /// I/O or Parquet errors.
    pub fn create(
        schema: &SplitSchema,
        features_path: &Path,
        labels_path: &Path,
    ) -> Result<Self, IngestError> {
        let props = writer_properties()?;
        let open = |p: &Path| File::create(p).map_err(IngestError::io(p));
        let features = ArrowWriter::try_new(
            open(features_path)?,
            Arc::clone(&schema.features),
            Some(props.clone()),
        )?;
        let labels = match &schema.labels {
            Some(s) => Some(ArrowWriter::try_new(
                open(labels_path)?,
                Arc::clone(s),
                Some(props),
            )?),
            None => None,
        };
        Ok(Self {
            features,
            labels,
            feature_schema: Arc::clone(&schema.features),
            label_schema: schema.labels.clone(),
            n_tags: schema.tag_indices.len(),
        })
    }

    /// Write a validated batch (layout: timestamp, tags..., labels...).
    ///
    /// # Errors
    /// Arrow or Parquet errors.
    pub fn write(&mut self, batch: &RecordBatch) -> Result<(), IngestError> {
        let cols = batch.columns();
        let features: Vec<ArrayRef> = cols[..=self.n_tags].to_vec();
        self.features.write(&RecordBatch::try_new(
            Arc::clone(&self.feature_schema),
            features,
        )?)?;
        if let (Some(w), Some(s)) = (&mut self.labels, &self.label_schema) {
            let labels: Vec<ArrayRef> = std::iter::once(Arc::clone(&cols[0]))
                .chain(cols[self.n_tags + 1..].iter().cloned())
                .collect();
            w.write(&RecordBatch::try_new(Arc::clone(s), labels)?)?;
        }
        Ok(())
    }

    /// Flush and close both files.
    ///
    /// # Errors
    /// Parquet errors.
    pub fn finish(self) -> Result<(), IngestError> {
        self.features.close()?;
        if let Some(w) = self.labels {
            w.close()?;
        }
        Ok(())
    }
}
