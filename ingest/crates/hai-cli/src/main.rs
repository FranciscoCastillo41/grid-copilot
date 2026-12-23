//! `hai-cli`: command-line entry point for the HAI ingest pipeline.
//!
//! ```text
//! hai-cli ingest --input data/raw/hai/hai-21.03 --out data/processed/hai --dataset-version 21.03
//! ```
//!
//! Arguments are parsed by hand to avoid a dependency for four flags.

use std::path::{Path, PathBuf};
use std::time::Instant;

use anyhow::{Context, Result, bail};
use hai_ingest::pipeline::{check_safe_name, is_label_file, label_file_for, split_name};
use hai_ingest::{IngestOptions, ingest_file, ingest_with_labels, report};
use hai_schema::SourceTz;
use tracing_subscriber::EnvFilter;

const USAGE: &str = "usage: hai-cli ingest --input <file-or-dir> --out <dir> --dataset-version <ver> [--source-tz +09:00]

  --input            a HAI CSV (.csv or .csv.gz) or a directory of them
  --out              processed data root; output goes to <out>/<ver>/<split>/
  --dataset-version  HAI release, e.g. 21.03 (recorded in every manifest)
  --source-tz        offset of the CSV timestamps (default +09:00, KST)";

struct Args {
    input: PathBuf,
    out: PathBuf,
    dataset_version: String,
    source_tz: SourceTz,
}

fn parse_args(mut args: impl Iterator<Item = String>) -> Result<Args> {
    match args.next().as_deref() {
        Some("ingest") => {}
        _ => bail!("{USAGE}"),
    }
    let (mut input, mut out, mut version, mut tz) = (None, None, None, SourceTz::KST);
    while let Some(flag) = args.next() {
        let value = args
            .next()
            .with_context(|| format!("{flag} needs a value\n\n{USAGE}"))?;
        match flag.as_str() {
            "--input" => input = Some(PathBuf::from(value)),
            "--out" => out = Some(PathBuf::from(value)),
            "--dataset-version" => version = Some(value),
            "--source-tz" => tz = SourceTz::parse(&value)?,
            other => bail!("unknown flag {other}\n\n{USAGE}"),
        }
    }
    Ok(Args {
        input: input.with_context(|| format!("--input is required\n\n{USAGE}"))?,
        out: out.with_context(|| format!("--out is required\n\n{USAGE}"))?,
        dataset_version: version
            .with_context(|| format!("--dataset-version is required\n\n{USAGE}"))?,
        source_tz: tz,
    })
}

/// CSV files to ingest, sorted by name so runs are reproducible.
fn input_files(input: &Path) -> Result<Vec<PathBuf>> {
    if input.is_file() {
        return Ok(vec![input.to_owned()]);
    }
    let mut files: Vec<PathBuf> = std::fs::read_dir(input)
        .with_context(|| format!("reading {}", input.display()))?
        .filter_map(|e| e.ok().map(|e| e.path()))
        .filter(|p| is_csv(p) && !is_label_file(p))
        .collect();
    files.sort();
    if files.is_empty() {
        bail!("no .csv or .csv.gz files in {}", input.display());
    }
    Ok(files)
}

fn is_csv(path: &Path) -> bool {
    let name = path
        .file_name()
        .map(|n| n.to_string_lossy().to_ascii_lowercase())
        .unwrap_or_default();
    Path::new(&name).extension().is_some_and(|e| e == "csv")
        || name
            .strip_suffix(".gz")
            .is_some_and(|s| Path::new(s).extension().is_some_and(|e| e == "csv"))
}

/// Resolve a path that may not exist yet: canonicalize its nearest existing
/// ancestor and append the rest. Creates nothing.
fn resolve_without_creating(path: &Path) -> Result<PathBuf> {
    let absolute =
        std::path::absolute(path).with_context(|| format!("resolving {}", path.display()))?;
    let mut existing = absolute.as_path();
    let mut rest = Vec::new();
    while !existing.exists() {
        rest.push(
            existing
                .file_name()
                .with_context(|| format!("resolving {}", path.display()))?,
        );
        existing = existing
            .parent()
            .with_context(|| format!("resolving {}", path.display()))?;
    }
    let mut resolved = existing
        .canonicalize()
        .with_context(|| format!("resolving {}", existing.display()))?;
    for part in rest.iter().rev() {
        if *part == ".." || *part == "." {
            bail!(
                "output path {} must not contain . or .. after its existing part",
                path.display()
            );
        }
        resolved.push(part);
    }
    Ok(resolved)
}

/// Raw data is read-only: refuse to write inside the input tree, or to read
/// from inside the output tree. Runs before anything is created on disk.
fn check_paths(input: &Path, out: &Path) -> Result<()> {
    let input = input
        .canonicalize()
        .with_context(|| format!("resolving {}", input.display()))?;
    let out = resolve_without_creating(out)?;
    let input_dir = if input.is_file() {
        input.parent().unwrap_or(&input).to_owned()
    } else {
        input
    };
    if out.starts_with(&input_dir) || input_dir.starts_with(&out) {
        bail!(
            "output {} overlaps input {}; outputs are never written next to raw data",
            out.display(),
            input_dir.display()
        );
    }
    Ok(())
}

/// Two inputs with the same split name (`train1.csv` and `train1.csv.gz`)
/// would overwrite each other.
fn check_unique_splits(files: &[PathBuf]) -> Result<()> {
    let mut seen = std::collections::BTreeMap::new();
    for f in files {
        if let Some(prev) = seen.insert(split_name(f), f) {
            bail!(
                "{} and {} map to the same split name",
                prev.display(),
                f.display()
            );
        }
    }
    Ok(())
}

fn main() -> Result<()> {
    tracing_subscriber::fmt()
        .with_env_filter(
            EnvFilter::try_from_default_env().unwrap_or_else(|_| EnvFilter::new("info")),
        )
        .with_writer(std::io::stderr)
        .init();

    let args = parse_args(std::env::args().skip(1))?;
    check_safe_name(&args.dataset_version)?;
    check_paths(&args.input, &args.out)?;
    let files = input_files(&args.input)?;
    check_unique_splits(&files)?;
    std::fs::create_dir_all(&args.out)
        .with_context(|| format!("creating {}", args.out.display()))?;

    let mut opts = IngestOptions::new(args.out.clone(), args.dataset_version.clone());
    opts.source_tz = args.source_tz;

    let started = Instant::now();
    let mut manifests = Vec::with_capacity(files.len());
    for file in &files {
        let m = match label_file_for(file) {
            Some(labels) => ingest_with_labels(file, &labels, &opts),
            None => ingest_file(file, &opts),
        }
        .with_context(|| format!("ingesting {}", file.display()))?;
        manifests.push(m);
    }
    let elapsed = started.elapsed().as_secs_f64();

    let report_path = args.out.join(&args.dataset_version).join("validation.md");
    std::fs::write(
        &report_path,
        report::render(&args.dataset_version, &manifests),
    )
    .with_context(|| format!("writing {}", report_path.display()))?;

    let rows: u64 = manifests.iter().map(|m| m.issues.rows_read).sum();
    let written: u64 = manifests.iter().map(|m| m.issues.rows_written).sum();
    // User-facing summary on stdout; logs go to stderr.
    println!(
        "ingested {} file(s), {rows} rows read, {written} written in {elapsed:.2} s ({:.0} rows/s); report: {}",
        files.len(),
        rows as f64 / elapsed.max(f64::EPSILON),
        report_path.display()
    );
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn args(s: &str) -> impl Iterator<Item = String> {
        s.split_whitespace()
            .map(str::to_owned)
            .collect::<Vec<_>>()
            .into_iter()
    }

    #[test]
    fn parses_flags() {
        let a = parse_args(args(
            "ingest --input a --out b --dataset-version 21.03 --source-tz Z",
        ))
        .unwrap();
        assert_eq!(a.input, PathBuf::from("a"));
        assert_eq!(a.dataset_version, "21.03");
        assert_eq!(a.source_tz, SourceTz::UTC);
    }

    #[test]
    fn rejects_missing_or_unknown_flags() {
        assert!(parse_args(args("ingest --input a")).is_err());
        assert!(
            parse_args(args(
                "ingest --input a --out b --dataset-version x --bogus 1"
            ))
            .is_err()
        );
        assert!(parse_args(args("frobnicate")).is_err());
    }

    #[test]
    fn refuses_duplicate_split_names() {
        let files = [
            PathBuf::from("a/train1.csv"),
            PathBuf::from("a/train1.csv.gz"),
        ];
        assert!(check_unique_splits(&files).is_err());
        assert!(check_unique_splits(&files[..1]).is_ok());
    }

    #[test]
    fn refuses_output_inside_input() {
        let root = std::env::temp_dir().join(format!("hai-cli-paths-{}", std::process::id()));
        let raw = root.join("raw");
        std::fs::create_dir_all(&raw).unwrap();
        assert!(check_paths(&raw, &raw.join("out/deeper")).is_err());
        assert!(
            !raw.join("out").exists(),
            "a refused run must not create anything in the raw tree"
        );
        assert!(check_paths(&raw, &root.join("processed/../raw/x")).is_err());
        assert!(check_paths(&raw, &root.join("processed")).is_ok());
        assert!(!root.join("processed").exists());
        std::fs::remove_dir_all(&root).unwrap();
    }
}
