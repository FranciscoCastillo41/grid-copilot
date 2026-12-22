"""ADR 0029: control checks on a simulated tank whose level controller is a PI formula."""

from __future__ import annotations

import numpy as np
import numpy.typing as npt
import pytest

from grid_model.config import CheckConfig, CheckSetConfig
from grid_model.models.checks import CheckSet, NormalFile

FloatArray = npt.NDArray[np.float64]
TAGS = ["setpoint", "level", "command", "position", "constant"]


def tank(n: int, seed: int) -> FloatArray:
    """A PI controller holds a tank level at a setpoint that moves now and then. Columns as in TAGS."""
    rng = np.random.default_rng(seed)
    level, integral = 50.0, 40.0
    setpoint = np.repeat(rng.uniform(48, 52, n // 400 + 1), 400)[:n]
    outflow = 4.0 + np.sin(np.arange(n) / 300.0 + seed)
    out = np.zeros((n, len(TAGS)))
    for t in range(n):
        reading = level + rng.normal(0, 0.01)
        error = setpoint[t] - reading
        integral = float(np.clip(integral + 0.02 * error, 0, 100))
        command = float(np.clip(2.0 * error + integral, 0, 100))
        out[t] = [setpoint[t], reading, command, command + rng.normal(0, 0.05), 7.0]
        level += 0.02 * (command / 10.0 - outflow[t])
    return out


def config(**changes: object) -> CheckSetConfig:
    checks = [
        CheckConfig(
            name="command",
            loop="tank",
            target="command",
            inputs=["setpoint", "level", "constant"],
            change_s=10,
            meaning="m",
        ),
        CheckConfig(
            name="position", loop="valve", target="position", inputs=["command"], change_s=0, meaning="m"
        ),
    ]
    base = CheckSetConfig(lags_s=[*range(12), 20], ridge=1e-6, fit_stride=2, smooth_s=3, checks=checks)
    return base.model_copy(update=changes)


@pytest.fixture(scope="module")
def fitted() -> CheckSet:
    checks = CheckSet(config(), TAGS)
    checks.fit([NormalFile(f"train{i}", tank(4000, i)) for i in range(4)])
    return checks


def test_unseen_normal_data_stays_near_its_line(fitted: CheckSet) -> None:
    assert fitted.ratios(tank(4000, 99)).max() < 1.5


def test_a_moved_command_is_named_within_seconds(fitted: CheckSet) -> None:
    values = tank(4000, 99)
    values[2000:2100, TAGS.index("command")] += 5.0  # the valve was told more than the formula says
    values[2000:2100, TAGS.index("position")] += 5.0  # and it obeyed
    ratios = fitted.ratios(values)
    first = int(np.argmax(ratios.max(axis=1) > 1.5))
    assert 2000 <= first <= 2005
    assert fitted.loops[int(ratios[first].argmax())] == "tank"


def test_a_stuck_valve_is_named_as_the_valve(fitted: CheckSet) -> None:
    values = tank(4000, 99)
    values[2000:, TAGS.index("position")] = values[2000, TAGS.index("position")] + 3.0
    ratios = fitted.ratios(values)
    assert ratios[2000:, 1].max() > 1.5
    assert ratios[:, 0].max() < 1.5


def test_a_later_row_cannot_change_an_earlier_ratio(fitted: CheckSet) -> None:
    values = tank(1000, 5)
    changed = values.copy()
    changed[600:] += 50.0
    np.testing.assert_array_equal(fitted.ratios(values)[:600], fitted.ratios(changed)[:600])


def test_no_ratio_before_there_is_history(fitted: CheckSet) -> None:
    values = tank(1000, 5)
    values[:5] += 1000.0
    warmup = 20 + 3
    assert (fitted.ratios(values)[:warmup] == 0).all()


def test_an_input_that_never_moved_in_training_is_ignored(fitted: CheckSet) -> None:
    values = tank(1000, 5)
    changed = values.copy()
    changed[:, TAGS.index("constant")] = 9000.0
    np.testing.assert_allclose(fitted.ratios(values), fitted.ratios(changed))


def test_the_line_comes_from_files_the_model_did_not_see() -> None:
    files = [NormalFile(f"train{i}", tank(3000, i)) for i in range(3)]
    odd = files[2].values.copy()
    odd[1500:1550, TAGS.index("position")] += 4.0
    clean, noisy = CheckSet(config(), TAGS), CheckSet(config(), TAGS)
    clean.fit(files)
    noisy.fit([*files[:2], NormalFile("train2", odd)])
    # The odd stretch is only normal data's own error, so it must raise that check's line and no other.
    assert noisy.limits[1] > 5 * clean.limits[1]
    assert noisy.limits[0] == pytest.approx(clean.limits[0])


def test_a_valve_travelling_further_in_one_file_is_not_an_error() -> None:
    """The stops come from all training files, not only the ones the held-out model was fitted on."""
    values = [tank(3000, i) for i in range(3)]
    far = values[2].copy()
    far[1000:1400, TAGS.index("command")] += 60.0
    far[1000:1400, TAGS.index("position")] += 60.0
    checks = CheckSet(config(checks=[config().checks[1]]), TAGS)
    checks.fit([NormalFile("a", values[0]), NormalFile("b", values[1]), NormalFile("c", far)])
    assert checks.limits[0] < 1.0


def test_a_reading_beyond_its_training_range_is_not_an_error_by_itself(fitted: CheckSet) -> None:
    """Command and position both go further than on any training day, and still agree."""
    values = tank(1000, 5)
    climb = np.linspace(0.0, 60.0, 1000)  # slow, so only the range is unusual
    for tag in ("command", "position"):
        values[:, TAGS.index(tag)] += climb
    assert fitted.ratios(values)[:, 1].max() < 1.5


def test_a_check_without_its_tags_is_skipped() -> None:
    checks = CheckSet(config(), ["setpoint", "level", "command"])
    assert checks.names == ["command"]
    assert checks.skipped == ["position"]
    assert checks.missing == ["constant", "position"]
    with pytest.raises(ValueError, match="no check"):
        CheckSet(config(), ["setpoint"])


def test_one_training_file_is_refused() -> None:
    with pytest.raises(ValueError, match="at least two"):
        CheckSet(config(), TAGS).fit([NormalFile("train1", tank(1000, 1))])


def test_a_target_that_never_moved_is_refused() -> None:
    values = [tank(1000, i) for i in range(2)]
    for v in values:
        v[:, TAGS.index("position")] = 1.0
    with pytest.raises(ValueError, match="never moved"):
        CheckSet(config(), TAGS).fit([NormalFile(str(i), v) for i, v in enumerate(values)])
