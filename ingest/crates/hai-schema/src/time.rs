//! Timestamp parsing for HAI CSVs.
//!
//! HAI writes wall-clock local time with no offset, e.g. `2020-07-11 00:00:00`.
//! We convert it to UTC milliseconds since the Unix epoch using a *fixed*
//! offset. The dataset was recorded in South Korea (KST, UTC+09:00, no
//! daylight saving), which is why a fixed offset is enough and we do not need
//! a timezone database. See `docs/adr/0002-hai-dataset-version-and-timezone.md`.
//!
//! Why hand-roll this instead of pulling in `chrono`? The format is
//! fixed and this function runs once per row (millions of times). A tiny
//! parser over bytes is fast, has no allocation, and is easy to property-test.

use serde::Serialize;
use thiserror::Error;

/// A fixed offset from UTC for the source data, in seconds east of UTC.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
pub struct SourceTz {
    /// Seconds to add to UTC to get local time (KST is `9 * 3600`).
    pub offset_seconds: i32,
}

impl SourceTz {
    /// Korea Standard Time, the assumed source timezone for HAI.
    pub const KST: Self = Self {
        offset_seconds: 9 * 3600,
    };
    /// UTC, useful for tests and for sources that already log in UTC.
    pub const UTC: Self = Self { offset_seconds: 0 };

    /// Parse `+09:00`, `-05:30` or `Z`.
    ///
    /// # Errors
    /// Returns [`TimeParseError::BadOffset`] for anything else.
    pub fn parse(s: &str) -> Result<Self, TimeParseError> {
        if s == "Z" {
            return Ok(Self::UTC);
        }
        let b = s.as_bytes();
        if b.len() != 6 || b[3] != b':' {
            return Err(TimeParseError::BadOffset(s.to_owned()));
        }
        let sign = match b[0] {
            b'+' => 1,
            b'-' => -1,
            _ => return Err(TimeParseError::BadOffset(s.to_owned())),
        };
        let h = digits(&b[1..3]).ok_or_else(|| TimeParseError::BadOffset(s.to_owned()))?;
        let m = digits(&b[4..6]).ok_or_else(|| TimeParseError::BadOffset(s.to_owned()))?;
        if h > 14 || m > 59 {
            return Err(TimeParseError::BadOffset(s.to_owned()));
        }
        // h <= 14 and m <= 59, so this fits in i32 comfortably.
        let secs = i32::try_from(h * 3600 + m * 60)
            .map_err(|_| TimeParseError::BadOffset(s.to_owned()))?;
        Ok(Self {
            offset_seconds: sign * secs,
        })
    }

    /// Render as `+09:00`, the form written into manifests (UTC is `+00:00`).
    #[must_use]
    pub fn to_rfc3339_offset(self) -> String {
        let sign = if self.offset_seconds < 0 { '-' } else { '+' };
        let abs = self.offset_seconds.unsigned_abs();
        format!("{sign}{:02}:{:02}", abs / 3600, (abs % 3600) / 60)
    }
}

/// Why a timestamp could not be parsed.
#[derive(Debug, Error, PartialEq, Eq)]
pub enum TimeParseError {
    /// The text did not match `YYYY-MM-DD HH:MM:SS[.fff]`.
    #[error("timestamp {0:?} is not in the form YYYY-MM-DD HH:MM:SS")]
    BadFormat(String),
    /// A field was out of range (month 13, second 61, ...).
    #[error("timestamp {0:?} has a field out of range")]
    OutOfRange(String),
    /// A timezone offset string could not be parsed.
    #[error("timezone offset {0:?} is not in the form +HH:MM, -HH:MM or Z")]
    BadOffset(String),
}

/// Parse a HAI local timestamp into UTC epoch milliseconds.
///
/// Accepts `YYYY-MM-DD HH:MM:SS` with an optional `.f`, `.ff` or `.fff`
/// fraction, and `T` in place of the space. Never panics on any input.
///
/// # Errors
/// [`TimeParseError::BadFormat`] or [`TimeParseError::OutOfRange`].
pub fn parse_local_timestamp_ms(raw: &[u8], tz: SourceTz) -> Result<i64, TimeParseError> {
    let bad = || TimeParseError::BadFormat(String::from_utf8_lossy(raw).into_owned());
    let range = || TimeParseError::OutOfRange(String::from_utf8_lossy(raw).into_owned());

    let s = raw.trim_ascii();
    if s.len() < 19 {
        return Err(bad());
    }
    if s[4] != b'-'
        || s[7] != b'-'
        || !(s[10] == b' ' || s[10] == b'T')
        || s[13] != b':'
        || s[16] != b':'
    {
        return Err(bad());
    }
    let year = i64::from(digits(&s[0..4]).ok_or_else(bad)?);
    let month = digits(&s[5..7]).ok_or_else(bad)?;
    let day = digits(&s[8..10]).ok_or_else(bad)?;
    let hour = digits(&s[11..13]).ok_or_else(bad)?;
    let minute = digits(&s[14..16]).ok_or_else(bad)?;
    let second = digits(&s[17..19]).ok_or_else(bad)?;

    let millis = match &s[19..] {
        [] => 0,
        [b'.', frac @ ..] if !frac.is_empty() && frac.len() <= 3 => {
            let v = digits(frac).ok_or_else(bad)?;
            // Scale ".5" to 500 ms, ".25" to 250 ms.
            v * 10u32.pow(3 - u32::try_from(frac.len()).map_err(|_| bad())?)
        }
        _ => return Err(bad()),
    };

    if !(1..=12).contains(&month)
        || day == 0
        || day > days_in_month(year, month)
        || hour > 23
        || minute > 59
        || second > 59
    {
        return Err(range());
    }

    let days = days_from_civil(year, month, day);
    let local_secs = days * 86_400 + i64::from(hour * 3600 + minute * 60 + second);
    let utc_secs = local_secs - i64::from(tz.offset_seconds);
    Ok(utc_secs * 1000 + i64::from(millis))
}

/// Days since 1970-01-01 for a proleptic Gregorian date.
///
/// This is Howard Hinnant's `days_from_civil`. It shifts the year to
/// start in March so the leap day is the *last* day of the year, which turns
/// month lengths into a simple linear formula `(153 * m + 2) / 5`.
/// <http://howardhinnant.github.io/date_algorithms.html#days_from_civil>
#[must_use]
pub fn days_from_civil(year: i64, month: u32, day: u32) -> i64 {
    let y = if month <= 2 { year - 1 } else { year };
    let era = y.div_euclid(400);
    let yoe = y - era * 400; // [0, 399]
    let m = i64::from(month);
    let mp = if m > 2 { m - 3 } else { m + 9 }; // March = 0
    let doy = (153 * mp + 2) / 5 + i64::from(day) - 1; // [0, 365]
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy; // [0, 146096]
    era * 146_097 + doe - 719_468
}

/// Inverse of [`days_from_civil`]: `(year, month, day)` for a day count.
#[must_use]
pub fn civil_from_days(days: i64) -> (i64, u32, u32) {
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z - era * 146_097; // [0, 146096]
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365; // [0, 399]
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100); // [0, 365]
    let mp = (5 * doy + 2) / 153; // [0, 11]
    // Both values are small and non-negative by construction.
    let day = u32::try_from(doy - (153 * mp + 2) / 5 + 1).unwrap_or(1);
    let month = u32::try_from(if mp < 10 { mp + 3 } else { mp - 9 }).unwrap_or(1);
    let year = yoe + era * 400 + i64::from(month <= 2);
    (year, month, day)
}

/// Format UTC epoch milliseconds as RFC 3339, e.g. `2020-07-10T15:00:00.000Z`.
#[must_use]
pub fn format_utc_ms(ms: i64) -> String {
    let secs = ms.div_euclid(1000);
    let millis = ms.rem_euclid(1000);
    let (y, mo, d) = civil_from_days(secs.div_euclid(86_400));
    let sod = secs.rem_euclid(86_400);
    format!(
        "{y:04}-{mo:02}-{d:02}T{:02}:{:02}:{:02}.{millis:03}Z",
        sod / 3600,
        (sod % 3600) / 60,
        sod % 60
    )
}

fn days_in_month(year: i64, month: u32) -> u32 {
    match month {
        4 | 6 | 9 | 11 => 30,
        2 if (year % 4 == 0 && year % 100 != 0) || year % 400 == 0 => 29,
        2 => 28,
        _ => 31,
    }
}

/// Parse ASCII digits into a number; `None` on any non-digit or empty input.
fn digits(b: &[u8]) -> Option<u32> {
    if b.is_empty() || b.len() > 9 {
        return None;
    }
    b.iter().try_fold(0u32, |acc, &c| {
        c.is_ascii_digit().then(|| acc * 10 + u32::from(c - b'0'))
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use proptest::prelude::*;

    #[test]
    fn parses_hai_timestamp_as_kst() {
        // 2020-07-11 00:00:00 KST is 2020-07-10 15:00:00 UTC.
        let ms = parse_local_timestamp_ms(b"2020-07-11 00:00:00", SourceTz::KST).unwrap();
        assert_eq!(ms, 1_594_393_200_000);
    }

    #[test]
    fn epoch_is_zero_in_utc() {
        assert_eq!(
            parse_local_timestamp_ms(b"1970-01-01 00:00:00", SourceTz::UTC),
            Ok(0)
        );
    }

    #[test]
    fn fractional_seconds() {
        assert_eq!(
            parse_local_timestamp_ms(b"1970-01-01T00:00:01.5", SourceTz::UTC),
            Ok(1500)
        );
        assert_eq!(
            parse_local_timestamp_ms(b"1970-01-01 00:00:00.123", SourceTz::UTC),
            Ok(123)
        );
    }

    #[test]
    fn rejects_bad_dates() {
        assert!(matches!(
            parse_local_timestamp_ms(b"2021-02-29 00:00:00", SourceTz::UTC),
            Err(TimeParseError::OutOfRange(_))
        ));
        assert!(parse_local_timestamp_ms(b"2020-02-29 00:00:00", SourceTz::UTC).is_ok());
        assert!(matches!(
            parse_local_timestamp_ms(b"not a time at all!!", SourceTz::UTC),
            Err(TimeParseError::BadFormat(_))
        ));
        assert!(parse_local_timestamp_ms(b"", SourceTz::UTC).is_err());
    }

    #[test]
    fn offsets_round_trip() {
        // The manifest schema wants a numeric offset, so UTC is never written as `Z`.
        for (input, rendered) in [
            ("+09:00", "+09:00"),
            ("-05:30", "-05:30"),
            ("+00:00", "+00:00"),
            ("Z", "+00:00"),
        ] {
            assert_eq!(
                SourceTz::parse(input).unwrap().to_rfc3339_offset(),
                rendered
            );
        }
        assert!(SourceTz::parse("09:00").is_err());
        assert!(SourceTz::parse("+99:00").is_err());
    }

    /// Reference: count days by walking years and months one by one.
    fn naive_days(year: i64, month: u32, day: u32) -> i64 {
        let mut d = 0i64;
        for y in 1970..year {
            d += if days_in_month(y, 2) == 29 { 366 } else { 365 };
        }
        for m in 1..month {
            d += i64::from(days_in_month(year, m));
        }
        d + i64::from(day) - 1
    }

    proptest! {
        #[test]
        fn never_panics_on_arbitrary_bytes(bytes in proptest::collection::vec(any::<u8>(), 0..40)) {
            let _ = parse_local_timestamp_ms(&bytes, SourceTz::KST);
        }

        #[test]
        fn agrees_with_naive_day_count(year in 1970i64..2100, month in 1u32..=12, day in 1u32..=28) {
            prop_assert_eq!(days_from_civil(year, month, day), naive_days(year, month, day));
        }

        #[test]
        fn civil_round_trips(days in -1_000_000i64..1_000_000) {
            let (y, m, d) = civil_from_days(days);
            prop_assert_eq!(days_from_civil(y, m, d), days);
        }

        #[test]
        fn formatted_times_round_trip(
            year in 1970i64..2100, month in 1u32..=12, day in 1u32..=28,
            h in 0u32..24, mi in 0u32..60, s in 0u32..60,
        ) {
            let text = format!("{year:04}-{month:02}-{day:02} {h:02}:{mi:02}:{s:02}");
            let ms = parse_local_timestamp_ms(text.as_bytes(), SourceTz::UTC).unwrap();
            let expected = (naive_days(year, month, day) * 86_400 + i64::from(h * 3600 + mi * 60 + s)) * 1000;
            prop_assert_eq!(ms, expected);
            let iso = format_utc_ms(ms);
            prop_assert_eq!(parse_local_timestamp_ms(iso.trim_end_matches('Z').as_bytes(), SourceTz::UTC), Ok(ms));
        }
    }
}
