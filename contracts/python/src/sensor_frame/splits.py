"""Time-based splits. Never random: a random split puts seconds from the future next to the seconds
a model learns from, and 1 Hz neighbours are near-copies of each other."""

from __future__ import annotations

import polars as pl

from sensor_frame.contract import TIMESTAMP
from sensor_frame.load import ContractError


def time_holdout(features: pl.DataFrame, validation_fraction: float) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Split into (fit, validation) where validation is the last `validation_fraction` of rows by time.

    Every fit row is strictly earlier than every validation row.
    """
    if not 0.0 < validation_fraction < 1.0:
        raise ValueError(f"validation_fraction must be in (0, 1), got {validation_fraction}")
    ordered = features.sort(TIMESTAMP)
    if ordered[TIMESTAMP].is_duplicated().any():
        raise ContractError("duplicate timestamps; a time split would put one second on both sides")
    n_val = round(ordered.height * validation_fraction)
    if n_val == 0 or n_val == ordered.height:
        raise ValueError(
            f"validation_fraction={validation_fraction} leaves an empty side ({ordered.height} rows)"
        )
    cut = ordered.height - n_val
    return ordered.head(cut), ordered.tail(n_val)


def assert_disjoint(earlier_use: pl.DataFrame, later_use: pl.DataFrame) -> None:
    """Refuse two frames that share a second. Use it between data that informs any choice (fit,
    validation) and the data the final result is reported on (test)."""
    shared = earlier_use.select(TIMESTAMP).join(later_use.select(TIMESTAMP), on=TIMESTAMP, how="inner")
    if shared.height:
        raise ContractError(f"{shared.height} timestamps appear on both sides of a split")
