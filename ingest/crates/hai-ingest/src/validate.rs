//! Stage 2: checks along the time axis, carried across batches.
//!
//! Most checks need the *previous* row, which may sit in the previous batch.
//! [`Validator`] keeps that small piece of state (last timestamp, per-column
//! "seen more than one value?" flags), so memory does not grow with the file.

use arrow_array::cast::AsArray;
use arrow_array::types::{Float64Type, TimestampMillisecondType};
use arrow_array::{BooleanArray, RecordBatch};
use arrow_select::filter::filter_record_batch;
use hai_schema::IssueCounts;

use crate::IngestError;

/// HAI is sampled at 1 Hz, so consecutive rows should be 1000 ms apart.
pub const EXPECTED_STEP_MS: i64 = 1000;

/// After this many out-of-order rows *in a row*, stop with an error instead
/// of dropping on. One far-future timestamp (a typo like 2099) would
/// otherwise make every later row "out of order" and quietly empty the file.
pub const MAX_CONSECUTIVE_OUT_OF_ORDER: u64 = 60;

/// Running state for one file.
#[derive(Debug, Default)]
pub struct Validator {
    prev_ts: Option<i64>,
    first_ts: Option<i64>,
    consecutive_out_of_order: u64,
    /// Per tag column: the first value seen, and whether a different one
    /// has appeared since.
    constant: Vec<(Option<f64>, bool)>,
}

impl Validator {
    /// A validator for a batch layout with `n_tags` tag columns starting at
    /// column 1.
    #[must_use]
    pub fn new(n_tags: usize) -> Self {
        Self {
            constant: vec![(None, false); n_tags],
            ..Self::default()
        }
    }

    /// Validate one raw batch, returning the rows to keep.
    ///
    /// LEARN: the policy (ADR 0004) decides what happens to each bad row.
    /// Here we build a boolean *mask* (true = keep) in one pass over the
    /// timestamp column, then let Arrow's `filter` kernel copy every column
    /// at once. That is the columnar way: decide per row, move per column.
    ///
    /// # Errors
    /// Only if Arrow's filter kernel fails, which would be a bug.
    pub fn check_batch(
        &mut self,
        batch: &RecordBatch,
        issues: &mut IssueCounts,
    ) -> Result<RecordBatch, IngestError> {
        let ts = batch.column(0).as_primitive::<TimestampMillisecondType>();
        let mut keep = Vec::with_capacity(ts.len());
        for t in ts {
            keep.push(self.step(t, issues)?);
        }
        let kept = filter_record_batch(batch, &BooleanArray::from(keep))?;
        self.track_constant_columns(&kept);
        issues.rows_written += kept.num_rows() as u64;
        Ok(kept)
    }

    /// Decide whether to keep one row, given its timestamp.
    fn step(&mut self, t: Option<i64>, issues: &mut IssueCounts) -> Result<bool, IngestError> {
        let Some(t) = t else {
            issues.bad_timestamp_rows += 1;
            return Ok(false);
        };
        if let Some(prev) = self.prev_ts {
            if t == prev {
                issues.duplicate_timestamp_rows += 1;
                return Ok(false);
            }
            if t < prev {
                issues.out_of_order_rows += 1;
                self.consecutive_out_of_order += 1;
                if self.consecutive_out_of_order >= MAX_CONSECUTIVE_OUT_OF_ORDER {
                    return Err(IngestError::TimeAxis(format!(
                        "{MAX_CONSECUTIVE_OUT_OF_ORDER} rows in a row are earlier than {}; \
                         the row that set it is probably a bad timestamp",
                        hai_schema::format_utc_ms(prev)
                    )));
                }
                return Ok(false);
            }
            self.consecutive_out_of_order = 0;
            let dt = t - prev;
            if dt % EXPECTED_STEP_MS != 0 {
                issues.off_grid_steps += 1;
            }
            if dt > EXPECTED_STEP_MS {
                // dt is positive here, so the conversion cannot fail.
                let gap_seconds = u64::try_from(dt / 1000).unwrap_or(0);
                issues.gaps += 1;
                issues.gap_seconds_missing += gap_seconds.saturating_sub(1);
                issues.largest_gap_seconds = issues.largest_gap_seconds.max(gap_seconds);
            }
        }
        self.first_ts.get_or_insert(t);
        self.prev_ts = Some(t);
        Ok(true)
    }

    fn track_constant_columns(&mut self, kept: &RecordBatch) {
        for (i, (first, varied)) in self.constant.iter_mut().enumerate() {
            if *varied {
                continue;
            }
            let col = kept.column(i + 1).as_primitive::<Float64Type>();
            for v in col.iter().flatten() {
                match *first {
                    None => *first = Some(v),
                    // Bit equality: we want "exactly the same value", and
                    // NaN never reaches here (read sets it to null).
                    Some(f) if f.to_bits() != v.to_bits() => {
                        *varied = true;
                        break;
                    }
                    Some(_) => {}
                }
            }
        }
    }

    /// Finish the file: record constant columns and return the time range
    /// `(first, last)` of kept rows in UTC ms, if any rows were kept.
    pub fn finish(self, tag_names: &[String], issues: &mut IssueCounts) -> Option<(i64, i64)> {
        issues.constant_columns = self
            .constant
            .iter()
            .zip(tag_names)
            .filter(|((first, varied), _)| first.is_some() && !varied)
            .map(|(_, name)| name.clone())
            .collect();
        issues.all_null_columns = self
            .constant
            .iter()
            .zip(tag_names)
            .filter(|((first, _), _)| first.is_none())
            .map(|(_, name)| name.clone())
            .collect();
        self.first_ts.zip(self.prev_ts)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::Arc;

    use arrow_array::{Float64Array, TimestampMillisecondArray};
    use arrow_schema::{DataType, Field, Schema, TimeUnit};
    use proptest::prelude::*;

    fn batch(ts: &[Option<i64>], vals: &[f64]) -> RecordBatch {
        let schema = Schema::new(vec![
            Field::new(
                "timestamp",
                DataType::Timestamp(TimeUnit::Millisecond, Some("UTC".into())),
                true,
            ),
            Field::new("a", DataType::Float64, true),
        ]);
        RecordBatch::try_new(
            Arc::new(schema),
            vec![
                Arc::new(TimestampMillisecondArray::from(ts.to_vec()).with_timezone("UTC")),
                Arc::new(Float64Array::from(vals.to_vec())),
            ],
        )
        .unwrap()
    }

    #[test]
    fn drops_bad_duplicate_and_out_of_order_rows_and_counts_gaps() {
        let mut v = Validator::new(1);
        let mut issues = IssueCounts::default();
        let ts = [
            Some(0),
            Some(1000),
            Some(1000),
            None,
            Some(500),
            Some(5000),
            Some(6000),
        ];
        let kept = v.check_batch(&batch(&ts, &[1.0; 7]), &mut issues).unwrap();
        assert_eq!(kept.num_rows(), 4);
        assert_eq!(issues.duplicate_timestamp_rows, 1);
        assert_eq!(issues.bad_timestamp_rows, 1);
        assert_eq!(issues.out_of_order_rows, 1);
        assert_eq!(issues.gaps, 1);
        assert_eq!(issues.gap_seconds_missing, 3); // 2, 3 and 4 s are missing
        assert_eq!(issues.largest_gap_seconds, 4);
        assert_eq!(v.finish(&["a".into()], &mut issues), Some((0, 6000)));
        assert_eq!(issues.constant_columns, ["a"]);
    }

    #[test]
    fn state_carries_across_batches() {
        let mut v = Validator::new(1);
        let mut issues = IssueCounts::default();
        v.check_batch(&batch(&[Some(0), Some(1000)], &[1.0, 1.0]), &mut issues)
            .unwrap();
        v.check_batch(&batch(&[Some(1000), Some(4000)], &[1.0, 2.0]), &mut issues)
            .unwrap();
        assert_eq!(issues.duplicate_timestamp_rows, 1);
        assert_eq!(issues.gaps, 1);
        v.finish(&["a".into()], &mut issues);
        assert!(issues.constant_columns.is_empty());
    }

    #[test]
    fn one_far_future_timestamp_stops_the_file_instead_of_emptying_it() {
        let mut v = Validator::new(1);
        let mut issues = IssueCounts::default();
        let mut ts: Vec<Option<i64>> = vec![Some(0), Some(4_000_000_000_000)];
        ts.extend((1..=70).map(|s| Some(s * 1000)));
        let err = v.check_batch(&batch(&ts, &vec![1.0; ts.len()]), &mut issues);
        assert!(matches!(err, Err(IngestError::TimeAxis(_))));
    }

    #[test]
    fn counts_off_grid_steps_and_all_null_columns() {
        let mut v = Validator::new(1);
        let mut issues = IssueCounts::default();
        let schema = batch(&[Some(0)], &[0.0]).schema();
        let b = RecordBatch::try_new(
            schema,
            vec![
                Arc::new(
                    TimestampMillisecondArray::from(vec![0, 500, 1500, 2200]).with_timezone("UTC"),
                ),
                Arc::new(Float64Array::from(vec![None, None, None, None])),
            ],
        )
        .unwrap();
        v.check_batch(&b, &mut issues).unwrap();
        assert_eq!(issues.off_grid_steps, 2);
        v.finish(&["a".into()], &mut issues);
        assert_eq!(issues.all_null_columns, ["a"]);
        assert!(issues.constant_columns.is_empty());
    }

    /// The obvious reference: sort out the kept timestamps, then count gaps.
    fn naive_gaps(ts: &[i64]) -> (u64, u64) {
        let mut kept: Vec<i64> = Vec::new();
        for &t in ts {
            if kept.last().is_none_or(|&p| t > p) {
                kept.push(t);
            }
        }
        let mut gaps = 0;
        let mut missing = 0;
        for w in kept.windows(2) {
            let dt = w[1] - w[0];
            if dt > 1000 {
                gaps += 1;
                missing += u64::try_from(dt / 1000 - 1).unwrap();
            }
        }
        (gaps, missing)
    }

    proptest! {
        #[test]
        fn gap_detection_matches_naive_reference(
            // Steps of -2..=5 s: reversals happen but never 60 in a row.
            steps in proptest::collection::vec(-2i64..6, 1..300),
            chunk in 1usize..50,
        ) {
            // Build mostly-increasing timestamps with repeats, reversals and gaps.
            let mut t = 0i64;
            let ts: Vec<i64> = steps.iter().map(|s| { t += s * 1000; t }).collect();
            let mut v = Validator::new(1);
            let mut issues = IssueCounts::default();
            for part in ts.chunks(chunk) {
                let opts: Vec<Option<i64>> = part.iter().copied().map(Some).collect();
                v.check_batch(&batch(&opts, &vec![0.0; part.len()]), &mut issues).unwrap();
            }
            prop_assert_eq!((issues.gaps, issues.gap_seconds_missing), naive_gaps(&ts));
            prop_assert_eq!(issues.rows_written + issues.rows_dropped(), ts.len() as u64);
        }
    }
}
