//! The human-readable validation report: one markdown table, one column per
//! split, one row per issue type. Every issue type appears even when its
//! count is zero, so "zero" is a checked fact and not a missing line.

use std::collections::BTreeMap;
use std::fmt::Write;

use crate::Manifest;

/// Render the report for a set of splits.
#[must_use]
pub fn render(dataset_version: &str, manifests: &[Manifest]) -> String {
    let mut out = format!("# HAI {dataset_version} validation report\n\n");
    let _ = writeln!(
        out,
        "Schema: `{}`. Policy: see `docs/adr/0004-missing-data-policy.md`.\n",
        hai_schema::SCHEMA_VERSION
    );
    let splits: Vec<&str> = manifests.iter().map(|m| m.split.as_str()).collect();
    let _ = writeln!(out, "| Issue | {} |", splits.join(" | "));
    let _ = writeln!(out, "|---|{}", "---:|".repeat(manifests.len()));

    let mut row = |name: &str, cell: &dyn Fn(&Manifest) -> String| {
        let cells: Vec<String> = manifests.iter().map(cell).collect();
        let _ = writeln!(out, "| {name} | {} |", cells.join(" | "));
    };
    row("Rows read", &|m| m.issues.rows_read.to_string());
    row("Rows written", &|m| m.issues.rows_written.to_string());
    row("Bad timestamp (dropped)", &|m| {
        m.issues.bad_timestamp_rows.to_string()
    });
    row("Duplicate timestamp (dropped)", &|m| {
        m.issues.duplicate_timestamp_rows.to_string()
    });
    row("Out-of-order timestamp (dropped)", &|m| {
        m.issues.out_of_order_rows.to_string()
    });
    row("Wrong field count (dropped)", &|m| {
        m.issues.wrong_field_count_rows.to_string()
    });
    row("Gaps > 1 s (flagged)", &|m| m.issues.gaps.to_string());
    row("Missing seconds in gaps", &|m| {
        m.issues.gap_seconds_missing.to_string()
    });
    row("Off-grid steps (flagged)", &|m| {
        m.issues.off_grid_steps.to_string()
    });
    row("Unparseable values (set null)", &|m| {
        total(&m.issues.unparseable_values).to_string()
    });
    row("NaN/inf values (set null)", &|m| {
        total(&m.issues.non_finite_values).to_string()
    });
    row("Constant columns (flagged)", &|m| {
        m.issues.constant_columns.len().to_string()
    });
    row("All-null columns (flagged)", &|m| {
        m.issues.all_null_columns.len().to_string()
    });
    row("Out-of-range values", &|_| "not checked".to_owned());

    out.push_str(
        "\nOut-of-range checks need per-tag ranges in `contracts/`, which do not exist yet \
         (see the roadmap in `ingest/README.md`).\n",
    );
    for m in manifests
        .iter()
        .filter(|m| !m.issues.constant_columns.is_empty())
    {
        let _ = writeln!(
            out,
            "\n**{} constant columns:** {}",
            m.split,
            m.issues.constant_columns.join(", ")
        );
    }
    out
}

fn total(per_column: &BTreeMap<String, u64>) -> u64 {
    per_column.values().sum()
}
