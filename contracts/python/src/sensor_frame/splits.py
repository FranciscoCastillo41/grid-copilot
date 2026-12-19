"""Time-based splits. Never random: a random split puts seconds from the future next to the seconds
a model learns from, and 1 Hz neighbours are near-copies of each other."""

from __future__ import annotations

import polars as pl

from sensor_frame.contract import TIMESTAMP
from sensor_frame.load import ContractError


def time_holdout(
    features: pl.DataFrame, validation_fraction: float, *, purge_s: int
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Split into (fit, validation): validation is the last `validation_fraction` of rows by time, and the
    fit rows in the `purge_s` seconds before the first validation row are dropped.

    Every fit row is more than `purge_s` seconds earlier than every validation row. Set `purge_s` to the
    model's window length, so no fit window and no validation window share a second. It is required on
    purpose: a gap of 0 is a choice the caller makes, not a default they inherit.
    """
    if not 0.0 < validation_fraction < 1.0:
        raise ValueError(f"validation_fraction must be in (0, 1), got {validation_fraction}")
    if purge_s < 0:
        raise ValueError(f"purge_s must be >= 0, got {purge_s}")
    ordered = features.sort(TIMESTAMP)
    if ordered[TIMESTAMP].is_duplicated().any():
        raise ContractError("duplicate timestamps; a time split would put one second on both sides")
    n_val = round(ordered.height * validation_fraction)
    if n_val == 0 or n_val == ordered.height:
        raise ValueError(
            f"validation_fraction={validation_fraction} leaves an empty side ({ordered.height} rows)"
        )
    validation = ordered.tail(n_val)
    first_val_ms = validation[TIMESTAMP].cast(pl.Int64)[0]
    fit = ordered.head(ordered.height - n_val).filter(
        pl.col(TIMESTAMP).cast(pl.Int64) < first_val_ms - purge_s * 1000
    )
    if fit.height == 0:
        raise ValueError(f"purge_s={purge_s} leaves no fit rows")
    return fit, validation


def assert_disjoint(earlier_use: pl.DataFrame, later_use: pl.DataFrame) -> None:
    """Refuse two frames that share a second. Use it between data that informs any choice (fit,
    validation) and the data the final result is reported on (test)."""
    shared = earlier_use.select(TIMESTAMP).join(later_use.select(TIMESTAMP), on=TIMESTAMP, how="inner")
    if shared.height:
        raise ContractError(f"{shared.height} timestamps appear on both sides of a split")
