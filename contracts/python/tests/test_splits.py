"""Time splits keep every fit row before every validation row, and overlaps are refused."""

import polars as pl
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from sensor_frame import ContractError, assert_disjoint, open_split, time_holdout
from tests.conftest import DATASET_VERSION, GOLDEN

T0_MS = 1_594_393_200_000  # 2020-07-10T15:00:00Z, the first second of HAI 21.03 train1


def _frame(n: int, start_s: int = 0) -> pl.DataFrame:
    ms = [T0_MS + (start_s + i) * 1000 for i in range(n)]
    return pl.DataFrame(
        {
            "timestamp": pl.Series(ms, dtype=pl.Int64).cast(pl.Datetime("ms", "UTC")),
            "x": [float(i) for i in range(n)],
        }
    )


@settings(max_examples=200, deadline=None)
@given(
    n=st.integers(min_value=2, max_value=500),
    fraction=st.floats(min_value=0.01, max_value=0.99),
    seed=st.integers(min_value=0, max_value=2**32 - 1),
)
def test_every_fit_row_precedes_every_validation_row(n: int, fraction: float, seed: int) -> None:
    rows = round(n * fraction)
    if rows in (0, n):
        return
    shuffled = _frame(n).sample(fraction=1.0, shuffle=True, seed=seed)  # input order must not matter
    fit, val = time_holdout(shuffled, fraction)
    assert fit.height + val.height == n
    assert val.height == rows
    fit_ms: list[int] = fit["timestamp"].cast(pl.Int64).to_list()
    val_ms: list[int] = val["timestamp"].cast(pl.Int64).to_list()
    assert fit_ms == sorted(fit_ms)
    assert val_ms == sorted(val_ms)
    assert fit_ms[-1] < val_ms[0]


def test_holdout_on_the_golden_train_split() -> None:
    features = open_split(GOLDEN / "train1", DATASET_VERSION).features()
    fit, val = time_holdout(features, 0.15)
    assert (fit.height, val.height) == (510, 90)
    assert fit["timestamp"][-1] < val["timestamp"][0]


@pytest.mark.parametrize("fraction", [0.0, 1.0, -0.1, 1.5])
def test_holdout_refuses_fractions_that_empty_a_side(fraction: float) -> None:
    with pytest.raises(ValueError, match="validation_fraction"):
        time_holdout(_frame(10), fraction)


def test_holdout_refuses_duplicate_seconds() -> None:
    with pytest.raises(ContractError, match="duplicate"):
        time_holdout(pl.concat([_frame(5), _frame(1, start_s=2)]), 0.5)


def test_disjoint_accepts_separate_periods() -> None:
    assert_disjoint(_frame(10), _frame(10, start_s=10))


def test_disjoint_refuses_shared_seconds() -> None:
    with pytest.raises(ContractError, match="both sides"):
        assert_disjoint(_frame(10), _frame(10, start_s=9))
