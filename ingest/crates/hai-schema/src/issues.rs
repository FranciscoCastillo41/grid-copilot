//! Data-quality issues, how many we saw, and what we did about each.
//!
//! Rule from the Phase 1 standard: a bad row is a *counted, reported* event,
//! never a crash and never silently dropped. Every counter here ends up in
//! `manifest.json` and the markdown validation report.

use std::collections::BTreeMap;

use serde::Serialize;

/// What the pipeline does when it meets each kind of issue.
///
/// v1 has one fixed policy (see `docs/adr/0004-missing-data-policy.md`).
/// It is still a value, not hard-coded behaviour, so the manifest can record
/// exactly which policy produced a file.
#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
pub struct Policy {
    /// Rows whose timestamp is empty or unparseable.
    pub bad_timestamp: Action,
    /// Rows whose timestamp equals the previous row's.
    pub duplicate_timestamp: Action,
    /// Rows whose timestamp is earlier than the previous row's.
    pub out_of_order_timestamp: Action,
    /// Rows with the wrong number of fields.
    pub wrong_field_count: Action,
    /// Missing seconds between consecutive rows.
    pub gap: Action,
    /// Cells that are not numbers, or are NaN/inf.
    pub bad_value: Action,
    /// Columns with a single value over the whole file.
    pub constant_column: Action,
}

/// One possible response to an issue.
#[derive(Debug, Clone, Copy, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Action {
    /// Remove the row from the output.
    DropRow,
    /// Keep the first occurrence, drop the rest.
    KeepFirst,
    /// Write the cell as null.
    SetNull,
    /// Keep the data as is and record the issue.
    Flag,
}

impl Default for Policy {
    fn default() -> Self {
        Self {
            bad_timestamp: Action::DropRow,
            duplicate_timestamp: Action::KeepFirst,
            out_of_order_timestamp: Action::DropRow,
            wrong_field_count: Action::DropRow,
            gap: Action::Flag,
            bad_value: Action::SetNull,
            constant_column: Action::Flag,
        }
    }
}

/// Counts of every issue type for one input file.
#[derive(Debug, Clone, Default, Serialize, PartialEq, Eq)]
pub struct IssueCounts {
    /// Data rows read from the CSV (header excluded).
    pub rows_read: u64,
    /// Rows written to Parquet.
    pub rows_written: u64,
    /// Rows dropped because the timestamp was empty or unparseable.
    pub bad_timestamp_rows: u64,
    /// Rows dropped because they repeated the previous timestamp.
    pub duplicate_timestamp_rows: u64,
    /// Rows dropped because they went back in time.
    pub out_of_order_rows: u64,
    /// Rows dropped because they had the wrong number of fields.
    pub wrong_field_count_rows: u64,
    /// Number of places where consecutive rows are more than 1 s apart.
    pub gaps: u64,
    /// Total missing seconds across all gaps.
    pub gap_seconds_missing: u64,
    /// Largest single gap in seconds (0 when there are none).
    pub largest_gap_seconds: u64,
    /// Steps between kept rows that are not a whole number of seconds
    /// (HAI should sit on a 1 Hz grid).
    pub off_grid_steps: u64,
    /// Cells set to null, per column, because they were not numbers.
    pub unparseable_values: BTreeMap<String, u64>,
    /// Cells set to null, per column, because they were NaN or infinite.
    pub non_finite_values: BTreeMap<String, u64>,
    /// Tag columns that hold one value for the whole file.
    pub constant_columns: Vec<String>,
    /// Tag columns that are null in every kept row.
    pub all_null_columns: Vec<String>,
}

impl IssueCounts {
    /// Add the counts the read stage produces (rows read, wrong field
    /// counts, bad cells) from a per-chunk counter into this one.
    pub fn add_read_counts(&mut self, other: &Self) {
        self.rows_read += other.rows_read;
        self.wrong_field_count_rows += other.wrong_field_count_rows;
        for (dst, src) in [
            (&mut self.unparseable_values, &other.unparseable_values),
            (&mut self.non_finite_values, &other.non_finite_values),
        ] {
            for (name, n) in src {
                *dst.entry(name.clone()).or_default() += n;
            }
        }
    }

    /// Rows dropped for any reason.
    #[must_use]
    pub fn rows_dropped(&self) -> u64 {
        self.bad_timestamp_rows
            + self.duplicate_timestamp_rows
            + self.out_of_order_rows
            + self.wrong_field_count_rows
    }
}
