//! Stage 3: deterministic Parquet output.
//!
//! Features and labels go to *different files* so a model cannot read a
//! label by accident. Both files share the `timestamp` column for joins.
//!
//! "Deterministic" means the same input gives byte-identical files.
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
use parquet::arrow::arrow_writer::{
    ArrowColumnChunk, ArrowColumnWriter, ArrowRowGroupWriterFactory, compute_leaves,
};
use parquet::basic::{Compression, ZstdLevel};
use parquet::file::properties::{EnabledStatistics, WriterProperties};
use parquet::file::writer::SerializedFileWriter;

use crate::IngestError;

/// Rows per row group. With ~85 `Float64` columns that is about 128 MiB
/// uncompressed, the target in the Phase 1 standard.
pub const ROW_GROUP_ROWS: usize = 196_608;

/// Row groups smaller than this are encoded on the calling thread.
const PARALLEL_MIN_ROWS: usize = 16_384;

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

/// A Parquet file writer that encodes the columns of each row group on
/// several threads.
///
/// Encoding and ZSTD compression are per column, so they parallelise
/// cleanly. Batches are buffered until a row group is full, then each thread
/// encodes a slice of the columns and the chunks are appended in schema
/// order. The calls each column writer sees are the same as with
/// `ArrowWriter`, so the bytes are identical to a single-threaded write.
pub struct ParallelFileWriter {
    file: SerializedFileWriter<File>,
    factory: ArrowRowGroupWriterFactory,
    schema: SchemaRef,
    pending: Vec<RecordBatch>,
    pending_rows: usize,
    row_groups: usize,
    threads: usize,
}

impl ParallelFileWriter {
    /// Create a writer over `file`.
    ///
    /// # Errors
    /// Parquet errors.
    pub fn try_new(
        file: File,
        schema: SchemaRef,
        props: WriterProperties,
        threads: usize,
    ) -> Result<Self, IngestError> {
        // Going through ArrowWriter puts the same Arrow schema metadata in
        // the file as a plain ArrowWriter would.
        let (file, factory) = ArrowWriter::try_new(file, Arc::clone(&schema), Some(props))?
            .into_serialized_writer()?;
        Ok(Self {
            file,
            factory,
            schema,
            pending: Vec::new(),
            pending_rows: 0,
            row_groups: 0,
            threads: threads.max(1),
        })
    }

    /// Buffer a batch, encoding a row group each time one fills up.
    ///
    /// # Errors
    /// Parquet or Arrow errors.
    pub fn write(&mut self, batch: &RecordBatch) -> Result<(), IngestError> {
        let mut offset = 0;
        while offset < batch.num_rows() {
            let take = (ROW_GROUP_ROWS - self.pending_rows).min(batch.num_rows() - offset);
            self.pending.push(batch.slice(offset, take));
            self.pending_rows += take;
            offset += take;
            if self.pending_rows == ROW_GROUP_ROWS {
                self.flush_row_group()?;
            }
        }
        Ok(())
    }

    fn flush_row_group(&mut self) -> Result<(), IngestError> {
        if self.pending_rows == 0 {
            return Ok(());
        }
        let writers = self.factory.create_column_writers(self.row_groups)?;
        // A small row group encodes faster on this thread than it takes to
        // start others.
        let threads = if self.pending_rows < PARALLEL_MIN_ROWS {
            1
        } else {
            self.threads
        };
        let per_thread = writers.len().div_ceil(threads);
        let mut groups: Vec<Vec<(usize, ArrowColumnWriter)>> = Vec::new();
        let mut current = Vec::with_capacity(per_thread);
        for (i, w) in writers.into_iter().enumerate() {
            current.push((i, w));
            if current.len() == per_thread {
                groups.push(std::mem::take(&mut current));
            }
        }
        if !current.is_empty() {
            groups.push(current);
        }

        let (schema, pending) = (&self.schema, &self.pending);
        let mut chunks: Vec<(usize, ArrowColumnChunk)> = if groups.len() == 1 {
            groups
                .pop()
                .map_or_else(|| Ok(Vec::new()), |g| encode_columns(g, schema, pending))?
        } else {
            std::thread::scope(|scope| {
                let handles: Vec<_> = groups
                    .into_iter()
                    .map(|group| scope.spawn(move || encode_columns(group, schema, pending)))
                    .collect();
                let mut all = Vec::new();
                for h in handles {
                    all.extend(
                        h.join()
                            .unwrap_or_else(|panic| std::panic::resume_unwind(panic))?,
                    );
                }
                Ok::<_, IngestError>(all)
            })?
        };
        chunks.sort_by_key(|(i, _)| *i);

        let mut row_group = self.file.next_row_group()?;
        for (_, chunk) in chunks {
            chunk.append_to_row_group(&mut row_group)?;
        }
        row_group.close()?;
        self.row_groups += 1;
        self.pending.clear();
        self.pending_rows = 0;
        Ok(())
    }

    /// Encode the last partial row group and write the footer.
    ///
    /// # Errors
    /// Parquet errors.
    pub fn close(mut self) -> Result<(), IngestError> {
        self.flush_row_group()?;
        self.file.close()?;
        Ok(())
    }
}

/// Encode some columns of the buffered batches. Every field in our schemas is
/// a flat primitive, so field `i` is leaf column `i`.
fn encode_columns(
    group: Vec<(usize, ArrowColumnWriter)>,
    schema: &SchemaRef,
    batches: &[RecordBatch],
) -> Result<Vec<(usize, ArrowColumnChunk)>, IngestError> {
    let mut out = Vec::with_capacity(group.len());
    for (i, mut writer) in group {
        let field = schema.field(i);
        for batch in batches {
            for leaf in compute_leaves(field, batch.column(i))? {
                writer.write(&leaf)?;
            }
        }
        out.push((i, writer.close()?));
    }
    Ok(out)
}

/// Writes one split's feature file and, if it has labels, its label file.
pub struct SplitWriter {
    features: ParallelFileWriter,
    labels: Option<ParallelFileWriter>,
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
        threads: usize,
    ) -> Result<Self, IngestError> {
        let props = writer_properties()?;
        let open = |p: &Path| File::create(p).map_err(IngestError::io(p));
        let features = ParallelFileWriter::try_new(
            open(features_path)?,
            Arc::clone(&schema.features),
            props.clone(),
            threads,
        )?;
        let labels = match &schema.labels {
            Some(s) => Some(ParallelFileWriter::try_new(
                open(labels_path)?,
                Arc::clone(s),
                props,
                threads,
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

#[cfg(test)]
mod tests {
    use super::*;
    use arrow_array::{Float64Array, TimestampMillisecondArray};
    use arrow_schema::{DataType, Field, Schema, TimeUnit};

    /// Several row groups, odd batch sizes: the parallel writer must produce
    /// the same bytes as the reference `ArrowWriter`.
    #[test]
    fn parallel_writer_matches_arrow_writer_byte_for_byte() {
        let schema: SchemaRef = Arc::new(Schema::new(vec![
            Field::new(
                "timestamp",
                DataType::Timestamp(TimeUnit::Millisecond, Some("UTC".into())),
                false,
            ),
            Field::new("a", DataType::Float64, true),
            Field::new("b", DataType::Float64, true),
        ]));
        let rows = ROW_GROUP_ROWS * 2 + 12_345;
        let batches: Vec<RecordBatch> = (0..rows)
            .step_by(70_001)
            .map(|start| {
                let end = (start + 70_001).min(rows);
                let ts: Vec<i64> = (start..end)
                    .map(|i| i64::try_from(i).unwrap() * 1000)
                    .collect();
                let a: Vec<Option<f64>> = (start..end)
                    .map(|i| (i % 7 != 0).then_some(i as f64 * 0.5))
                    .collect();
                let b: Vec<f64> = (start..end).map(|i| (i % 13) as f64).collect();
                RecordBatch::try_new(
                    Arc::clone(&schema),
                    vec![
                        Arc::new(TimestampMillisecondArray::from(ts).with_timezone("UTC")),
                        Arc::new(Float64Array::from(a)),
                        Arc::new(Float64Array::from(b)),
                    ],
                )
                .unwrap()
            })
            .collect();

        let dir = std::env::temp_dir().join(format!("hai-write-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let (reference, parallel) = (dir.join("ref.parquet"), dir.join("par.parquet"));

        let mut w = ArrowWriter::try_new(
            File::create(&reference).unwrap(),
            Arc::clone(&schema),
            Some(writer_properties().unwrap()),
        )
        .unwrap();
        for b in &batches {
            w.write(b).unwrap();
        }
        w.close().unwrap();

        let mut p = ParallelFileWriter::try_new(
            File::create(&parallel).unwrap(),
            Arc::clone(&schema),
            writer_properties().unwrap(),
            3,
        )
        .unwrap();
        for b in &batches {
            p.write(b).unwrap();
        }
        p.close().unwrap();

        let (r, q) = (
            std::fs::read(&reference).unwrap(),
            std::fs::read(&parallel).unwrap(),
        );
        std::fs::remove_dir_all(&dir).unwrap();
        assert_eq!(r, q);
    }
}
