//! Fast decimal parsing for sensor cells.
//!
//! Almost every HAI cell is a short plain decimal like `397.63785`. For those
//! we use the Clinger fast path: read the digits as an integer `m` and count
//! the fraction digits `k`. If `m < 2^53` and `k <= 22`, both `m` and `10^k`
//! are exact `f64`s, so one IEEE division gives the correctly rounded result,
//! the same bits `str::parse::<f64>` would produce. Anything else (exponents,
//! long mantissas, `NaN`, `inf`, junk) falls back to the standard library.
//! Profiling showed float parsing was the largest cost in the read stage.

/// `10^0 ..= 10^22`, all exactly representable as `f64`.
const POW10: [f64; 23] = [
    1e0, 1e1, 1e2, 1e3, 1e4, 1e5, 1e6, 1e7, 1e8, 1e9, 1e10, 1e11, 1e12, 1e13, 1e14, 1e15, 1e16,
    1e17, 1e18, 1e19, 1e20, 1e21, 1e22,
];

/// Largest integer below which every integer is exact in an `f64`.
const MAX_EXACT: u64 = 1 << 53;

/// Parse an ASCII number. Same result as `str::parse::<f64>` on every input.
#[must_use]
pub fn parse_f64(cell: &[u8]) -> Option<f64> {
    fast_path(cell).or_else(|| std::str::from_utf8(cell).ok()?.parse::<f64>().ok())
}

fn fast_path(cell: &[u8]) -> Option<f64> {
    let (negative, body) = match cell.split_first() {
        Some((b'-', rest)) => (true, rest),
        Some((b'+', rest)) => (false, rest),
        _ => (false, cell),
    };
    let mut mantissa: u64 = 0;
    let mut digits = 0usize;
    let mut frac_digits = 0usize;
    let mut seen_dot = false;
    for &b in body {
        match b {
            b'0'..=b'9' => {
                // At most 19 digits keeps the u64 from overflowing.
                if digits == 19 {
                    return None;
                }
                mantissa = mantissa * 10 + u64::from(b - b'0');
                digits += 1;
                frac_digits += usize::from(seen_dot);
            }
            b'.' if !seen_dot => seen_dot = true,
            _ => return None,
        }
    }
    if digits == 0 || mantissa >= MAX_EXACT || frac_digits >= POW10.len() {
        return None;
    }
    // mantissa < 2^53, so the conversion is exact.
    #[allow(clippy::cast_precision_loss)]
    let value = mantissa as f64 / POW10[frac_digits];
    Some(if negative { -value } else { value })
}

#[cfg(test)]
mod tests {
    use super::*;
    use proptest::prelude::*;

    fn same(text: &str) {
        let ours = parse_f64(text.as_bytes()).map(f64::to_bits);
        let std = text.parse::<f64>().ok().map(f64::to_bits);
        assert_eq!(ours, std, "{text:?}");
    }

    #[test]
    fn matches_std_on_hai_style_and_edge_cases() {
        for t in [
            "397.63785",
            "0",
            "-0",
            "-0.0",
            "100",
            "1.29784",
            "-3.066",
            "540833",
            ".5",
            "5.",
            "+1.5",
            "123456789012345678",
            "9007199254740993",
            "1e5",
            "1.5E-3",
            "NaN",
            "inf",
            "-inf",
            "",
            ".",
            "-",
            "1.2.3",
            "abc",
            "0.1",
            "0.3",
            "12345678901234567890123",
            "1.0000000000000000000001",
        ] {
            same(t);
        }
    }

    proptest! {
        #[test]
        fn matches_std_on_decimals(int in 0u64..10_000_000_000, frac in 0u64..1_000_000_000_000, neg: bool, width in 0usize..13) {
            let sign = if neg { "-" } else { "" };
            let frac = format!("{frac:0width$}");
            same(&format!("{sign}{int}.{frac}"));
            same(&format!("{sign}{int}"));
        }

        #[test]
        fn matches_std_on_any_float(x in any::<f64>()) {
            same(&x.to_string());
            same(&format!("{x:e}"));
        }

        #[test]
        fn matches_std_on_arbitrary_bytes(text in "[-+0-9.eE]{0,24}") {
            same(&text);
        }
    }
}
