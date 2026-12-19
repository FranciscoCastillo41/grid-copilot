//! Composes read → validate → write for one input file.

use std::fs::File;
use std::io::{BufReader, BufWriter, Read, Write};
use std::path::{Path, PathBuf};

use flate2::read::MultiGzDecoder;

use hai_schema::{IssueCounts, Policy, SCHEMA_VERSION, SourceTz, format_utc_ms};
use tracing::{info, warn};

use crate::IngestError;
use crate::manifest::{FileEntry, Manifest};
use crate::parallel::for_each_batch;
use crate::read::{CsvBatchReader, DEFAULT_BATCH_ROWS};
use crate::validate::Validator;
use crate::write::SplitWriter;

/// Settings for one ingest run.
#[derive(Debug, Clone)]
pub struct IngestOptions {
    /// Root of the processed data, e.g. `data/processed/hai`.
    pub out_root: PathBuf,
    /// HAI release, e.g. `21.03`. Becomes a directory level.
    pub dataset_version: String,
    /// Timezone the CSV timestamps are written in.
    pub source_tz: SourceTz,
    /// Rows per Arrow batch.
    pub batch_rows: usize,
    /// Threads for parsing and for Parquet encoding. Output bytes do not
    /// depend on this.
    pub threads: usize,
}

impl IngestOptions {
    /// Defaults for HAI: KST source time, 64k-row batches.
    #[must_use]
    pub fn new(out_root: PathBuf, dataset_version: String) -> Self {
        Self {
            out_root,
            dataset_version,
            source_tz: SourceTz::KST,
            batch_rows: DEFAULT_BATCH_ROWS,
            threads: std::thread::available_parallelism().map_or(1, std::num::NonZero::get),
        }
    }
}

/// Split name from a file name: `train1.csv.gz` → `train1`,
/// `hai-train1.csv` → `train1`.
#[must_use]
pub fn split_name(path: &Path) -> String {
    let name = path
        .file_name()
        .map(|n| n.to_string_lossy().into_owned())
        .unwrap_or_default();
    let stem = name.split('.').next().unwrap_or_default();
    stem.strip_prefix("hai-").unwrap_or(stem).to_owned()
}

/// A dataset version or split name becomes a directory under the output
/// root, so it must be a plain name: no separators, no `..`, not empty.
///
/// # Errors
/// [`IngestError::UnsafeName`].
pub fn check_safe_name(name: &str) -> Result<(), IngestError> {
    let ok = !name.is_empty()
        && name != "."
        && name != ".."
        && name
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'-' | b'_'));
    if ok {
        Ok(())
    } else {
        Err(IngestError::UnsafeName(name.to_owned()))
    }
}

/// Ingest one CSV into `<out_root>/<version>/<split>/` and return its manifest.
///
/// # Errors
/// File-level failures only. Bad rows are counted in the manifest.
pub fn ingest_file(input: &Path, opts: &IngestOptions) -> Result<Manifest, IngestError> {
    let split = split_name(input);
    check_safe_name(&opts.dataset_version)?;
    check_safe_name(&split)?;
    let split_dir = opts.out_root.join(&opts.dataset_version).join(&split);
    // Start clean: no stale manifest or label file from an earlier run can sit
    // next to new output. The manifest is written last, so a run that fails
    // part-way leaves no manifest, and consumers refuse data without one.
    if split_dir.exists() {
        std::fs::remove_dir_all(&split_dir).map_err(IngestError::io(&split_dir))?;
    }
    for sub in ["features", "labels"] {
        let dir = split_dir.join(sub);
        std::fs::create_dir_all(&dir).map_err(IngestError::io(&dir))?;
    }
    let features_rel = "features/part-00000.parquet";
    let labels_rel = "labels/part-00000.parquet";

    let reader = CsvBatchReader::open(input, opts.source_tz, opts.batch_rows)?;
    let schema = reader.split_schema().clone();
    let tag_names = schema.tag_names();
    let mut writer = SplitWriter::create(
        &schema,
        &split_dir.join(features_rel),
        &split_dir.join(labels_rel),
        opts.threads,
    )?;
    let mut validator = Validator::new(schema.tag_indices.len());
    let mut issues = IssueCounts::default();

    for_each_batch(reader, opts.threads, |raw, read_counts| {
        issues.add_read_counts(read_counts);
        if let Some(raw) = raw {
            let clean = validator.check_batch(&raw, &mut issues)?;
            writer.write(&clean)?;
        }
        Ok(())
    })?;
    writer.finish()?;
    let range = validator.finish(&tag_names, &mut issues);

    let mut outputs = vec![FileEntry::hash(
        &split_dir.join(features_rel),
        features_rel.to_owned(),
    )?];
    if schema.labels.is_some() {
        outputs.push(FileEntry::hash(
            &split_dir.join(labels_rel),
            labels_rel.to_owned(),
        )?);
    } else {
        // No labels in this file: remove the empty directory we made.
        let _ = std::fs::remove_dir(split_dir.join("labels"));
    }
    let source_name = input
        .file_name()
        .map(|n| n.to_string_lossy().into_owned())
        .unwrap_or_default();

    let manifest = Manifest {
        schema_version: SCHEMA_VERSION.to_owned(),
        dataset_version: opts.dataset_version.clone(),
        split: split.clone(),
        source: FileEntry::hash(input, source_name)?,
        source_tz: opts.source_tz.to_rfc3339_offset(),
        time_range: range.map(|(a, b)| [format_utc_ms(a), format_utc_ms(b)]),
        tags: tag_names,
        labels: schema.label_names(),
        outputs,
        policy: Policy::default(),
        issues,
        producer: format!("hai-ingest {}", env!("CARGO_PKG_VERSION")),
    };
    manifest.write(&split_dir.join("manifest.json"))?;
    info!(
        split,
        rows_written = manifest.issues.rows_written,
        rows_dropped = manifest.issues.rows_dropped(),
        gaps = manifest.issues.gaps,
        "ingested"
    );
    Ok(manifest)
}

/// Prefix of HAI 23.05 label files: `label-test1.csv` holds the labels of `hai-test1.csv`.
pub const LABEL_FILE_PREFIX: &str = "label-";

/// True for a separate label file (`label-<split>.csv[.gz]`), which is never ingested on its own.
#[must_use]
pub fn is_label_file(path: &Path) -> bool {
    path.file_name()
        .is_some_and(|n| n.to_string_lossy().starts_with(LABEL_FILE_PREFIX))
}

/// The separate label file for a feature file, if one sits next to it: for `hai-test1.csv` (or
/// `test1.csv`), `label-test1.csv` or `label-test1.csv.gz`.
#[must_use]
pub fn label_file_for(features: &Path) -> Option<PathBuf> {
    let dir = features.parent()?;
    let split = split_name(features);
    [".csv", ".csv.gz"]
        .iter()
        .map(|ext| dir.join(format!("{LABEL_FILE_PREFIX}{split}{ext}")))
        .find(|p| p.is_file())
}

/// Ingest a feature file whose labels live in a separate CSV (HAI 23.05).
///
/// The label CSV goes through the same reader and row policy (time column + `label`/`attack*` columns), into
/// a scratch split; its label Parquet then moves next to the features and the manifest lists it. The two
/// files must keep the same number of rows over the same time range; the consumer then checks the
/// timestamps row for row when it reads them.
///
/// A label file whose times stop at the minute (HAI 23.05's `label-test2.csv`) is first restamped from its
/// features by row; see [`restamp_minute_labels`].
///
/// # Errors
/// File-level failures, or [`IngestError::LabelMismatch`].
pub fn ingest_with_labels(
    features: &Path,
    labels: &Path,
    opts: &IngestOptions,
) -> Result<Manifest, IngestError> {
    let mismatch = |reason: String| IngestError::LabelMismatch {
        path: labels.to_owned(),
        reason,
    };
    let mut manifest = ingest_file(features, opts)?;
    let split_dir = opts
        .out_root
        .join(&opts.dataset_version)
        .join(&manifest.split);
    // No manifest while the split is incomplete: consumers refuse data without one.
    let manifest_path = split_dir.join("manifest.json");
    std::fs::remove_file(&manifest_path).map_err(IngestError::io(&manifest_path))?;
    if !manifest.labels.is_empty() {
        return Err(mismatch(format!(
            "{} already has label columns {:?}",
            manifest.split, manifest.labels
        )));
    }

    // The scratch split the label file is ingested into: `label-<split>`, removed whatever happens.
    let scratch = opts
        .out_root
        .join(&opts.dataset_version)
        .join(split_name(labels));
    let restamp_dir = opts
        .out_root
        .join(&opts.dataset_version)
        .join(format!(".restamp-{}", manifest.split));
    let result = (|| {
        let restamped = restamp_minute_labels(features, labels, &restamp_dir)?;
        let label_manifest = ingest_file(restamped.as_deref().unwrap_or(labels), opts)?;
        if !label_manifest.tags.is_empty() {
            return Err(mismatch(format!(
                "has non-label columns {:?}",
                label_manifest.tags
            )));
        }
        if label_manifest.labels.is_empty() {
            return Err(mismatch("has no label column".to_owned()));
        }
        if label_manifest.issues.rows_written != manifest.issues.rows_written
            || label_manifest.time_range != manifest.time_range
        {
            return Err(mismatch(format!(
                "{} rows over {:?}, features have {} rows over {:?}",
                label_manifest.issues.rows_written,
                label_manifest.time_range,
                manifest.issues.rows_written,
                manifest.time_range
            )));
        }
        let rel = "labels/part-00000.parquet";
        let to = split_dir.join(rel);
        std::fs::create_dir_all(split_dir.join("labels")).map_err(IngestError::io(&to))?;
        std::fs::rename(scratch.join(rel), &to).map_err(IngestError::io(&to))?;
        manifest.labels.clone_from(&label_manifest.labels);
        manifest.outputs.push(FileEntry::hash(&to, rel.to_owned())?);
        Ok(())
    })();
    for dir in [&scratch, &restamp_dir] {
        if dir.exists()
            && let Err(e) = std::fs::remove_dir_all(dir)
        {
            warn!(path = %dir.display(), error = %e, "could not remove a scratch directory");
        }
    }
    result?;
    manifest.write(&manifest_path)?;
    info!(split = manifest.split, labels = ?manifest.labels, "paired separate label file");
    Ok(manifest)
}

fn open_text(path: &Path) -> Result<Box<dyn Read>, IngestError> {
    let file = File::open(path).map_err(IngestError::io(path))?;
    Ok(if path.extension().is_some_and(|e| e == "gz") {
        Box::new(MultiGzDecoder::new(BufReader::new(file)))
    } else {
        Box::new(BufReader::new(file))
    })
}

/// `2022-08-17 0:00` → `2022-08-17 00:00`; `None` for any other shape (a time with seconds included).
fn minute_key(ts: &str) -> Option<String> {
    let (date, time) = ts.trim().split_once(' ')?;
    let (h, m) = time.split_once(':')?;
    let (h, m): (u8, u8) = (h.parse().ok()?, m.parse().ok()?);
    (date.len() == 10 && h < 24 && m < 60).then(|| format!("{date} {h:02}:{m:02}"))
}

/// HAI 23.05's `label-test2.csv` writes its times to the minute with the hour unpadded (`2022-08-17 0:00`),
/// while its features are per second. When a label file has that shape, write a copy into `dir` whose
/// times are the feature file's, row by row, and return its path; `None` when the label times already
/// carry seconds. The copy is only written when both files have the same number of rows and every label
/// row's minute is its feature row's minute; anything else is [`IngestError::LabelMismatch`].
///
/// # Errors
/// I/O and CSV failures, or [`IngestError::LabelMismatch`].
pub fn restamp_minute_labels(
    features: &Path,
    labels: &Path,
    dir: &Path,
) -> Result<Option<PathBuf>, IngestError> {
    let mismatch = |reason: String| IngestError::LabelMismatch {
        path: labels.to_owned(),
        reason,
    };
    let csv_err = |path: &Path| {
        let path = path.to_owned();
        move |source| IngestError::Csv { path, source }
    };
    let mut label_rows = csv::ReaderBuilder::new()
        .has_headers(false)
        .from_reader(open_text(labels)?)
        .into_records();
    let header = match label_rows.next() {
        Some(r) => r.map_err(csv_err(labels))?,
        None => return Ok(None),
    };
    let mut label_rows = label_rows.peekable();
    let minute_shaped = match label_rows.peek() {
        Some(Ok(first)) => first.get(0).and_then(minute_key).is_some(),
        _ => false,
    };
    if !minute_shaped {
        return Ok(None);
    }
    let mut feature_rows = csv::ReaderBuilder::new()
        .has_headers(true)
        .from_reader(open_text(features)?)
        .into_records();

    std::fs::create_dir_all(dir).map_err(IngestError::io(dir))?;
    let name = labels
        .file_name()
        .map(|n| n.to_string_lossy().trim_end_matches(".gz").to_owned())
        .unwrap_or_default();
    let out = dir.join(name);
    let mut w = BufWriter::new(File::create(&out).map_err(IngestError::io(&out))?);
    let line = |w: &mut BufWriter<File>, first: &str, rest: &csv::StringRecord| {
        let mut s = first.to_owned();
        for cell in rest.iter().skip(1) {
            s.push(',');
            s.push_str(cell.trim());
        }
        s.push('\n');
        w.write_all(s.as_bytes()).map_err(IngestError::io(&out))
    };
    line(&mut w, header.get(0).unwrap_or_default().trim(), &header)?;
    let mut row = 0_usize;
    loop {
        match (label_rows.next(), feature_rows.next()) {
            (None, None) => break,
            (Some(l), Some(f)) => {
                row += 1;
                let (l, f) = (l.map_err(csv_err(labels))?, f.map_err(csv_err(features))?);
                let ts = f.get(0).unwrap_or_default().trim();
                let label_min = l.get(0).and_then(minute_key);
                if label_min.is_none() || ts.get(..16) != label_min.as_deref() {
                    return Err(mismatch(format!(
                        "row {row}: label time {:?} is not the minute of feature time {ts:?}",
                        l.get(0).unwrap_or_default()
                    )));
                }
                line(&mut w, ts, &l)?;
            }
            (l, _) => {
                let longer = if l.is_some() { "label" } else { "feature" };
                return Err(mismatch(format!(
                    "minute-resolution labels must pair by row, but the {longer} file has more than {row} rows"
                )));
            }
        }
    }
    w.flush().map_err(IngestError::io(&out))?;
    warn!(labels = %labels.display(), rows = row, "label times stop at the minute; restamped from the features by row");
    Ok(Some(out))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn split_names() {
        assert_eq!(split_name(Path::new("/x/train1.csv.gz")), "train1");
        assert_eq!(split_name(Path::new("hai-test2.csv")), "test2");
    }

    #[test]
    fn label_files_are_recognised() {
        assert!(is_label_file(Path::new("x/label-test1.csv")));
        assert!(!is_label_file(Path::new("x/hai-test1.csv")));
    }

    #[test]
    fn rejects_names_that_escape_the_output_root() {
        for bad in ["", ".", "..", "../raw", "/abs", "a/b", "21.03\\x"] {
            assert!(check_safe_name(bad).is_err(), "{bad:?} should be rejected");
        }
        assert!(check_safe_name("21.03").is_ok());
        assert!(check_safe_name("train_1-a").is_ok());
    }
}
