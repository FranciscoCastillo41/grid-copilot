"""ADR 0028: the control-loop detector, on a small simulated tank loop with one spare sensor."""

from __future__ import annotations

import numpy as np
import pytest

from grid_model.config import ControlLoop, LoopConfig, LoopNetworkConfig
from grid_model.models.base import FloatArray
from grid_model.models.loop import LoopDetector, links

TAGS = ["SP", "PV", "CO", "FF", "OTHER"]
LOOP = ControlLoop(name="level", setpoints=["SP"], process="PV", outputs=["CO"], feed_forward=["FF"])
WINDOW = 10


def tank(n: int, seed: int) -> FloatArray:
    """A controller moves CO towards the setpoint; the level PV follows CO and the disturbance FF."""
    rng = np.random.default_rng(seed)
    out = np.zeros((n, len(TAGS)))
    level, valve = 0.0, 0.0
    for t in range(n):
        setpoint = float((t // 200) % 2)
        disturbance = 0.3 * np.sin(t / 30)
        valve = 0.7 * valve + 0.3 * 2.0 * (setpoint - level)
        level = 0.9 * level + 0.1 * (valve + disturbance)
        out[t] = [setpoint, level, valve, disturbance, 0.0]
    out[:, 1:] += rng.normal(0, 0.01, (n, 4))
    return out


def config(neural: bool, own_history: bool) -> LoopConfig:
    network = LoopNetworkConfig(
        hidden=16, epochs=15, batch_size=64, learning_rate=0.005, train_stride=1, patience=5, threads=1
    )
    return LoopConfig(
        window=WINDOW, own_history=own_history, ridge=1e-6, network=network if neural else None, loops=[LOOP]
    )


def fitted(neural: bool, own_history: bool) -> LoopDetector:
    d = LoopDetector(config(neural, own_history), 7, TAGS)
    d.fit([tank(3000, 1)], [tank(1000, 2)])
    return d


@pytest.fixture(scope="module", params=[(False, True), (False, False), (True, True), (True, False)])
def detector(request: pytest.FixtureRequest) -> LoopDetector:
    return fitted(*request.param)


def test_scores_are_causal_with_an_exact_warmup(detector: LoopDetector) -> None:
    x = tank(400, 5)
    y = x.copy()
    y[300:, :4] += 5.0
    a, b = detector.score(x), detector.score(y)
    assert np.isnan(a[:WINDOW]).all()
    assert np.isfinite(a[WINDOW:]).all()
    np.testing.assert_allclose(a[:300], b[:300], rtol=1e-5)
    assert b[300] > a[300]


def test_a_false_level_reading_raises_the_score(detector: LoopDetector) -> None:
    x = tank(600, 6)
    spoofed = x.copy()
    spoofed[300:400, TAGS.index("PV")] += 1.0
    assert np.nanmax(detector.score(spoofed)[300:310]) > 3 * np.nanmax(detector.score(x)[300:310])


def test_a_false_command_raises_the_controller_residual(detector: LoopDetector) -> None:
    x = tank(600, 6)
    forged = x.copy()
    forged[300:400, TAGS.index("CO")] += 1.0
    controller = 0  # the first column is the controller model's
    usual = np.nanmax(np.abs(detector.residual(x)[300:310, controller]))
    assert np.nanmax(np.abs(detector.residual(forged)[300:310, controller])) > 3 * usual


def test_a_constant_shift_since_the_fit_data_does_not_drown_the_other_signals() -> None:
    def shifted(n: int, seed: int) -> FloatArray:
        x = tank(n, seed)
        x[:, TAGS.index("CO")] += 5.0
        return x

    d = LoopDetector(config(False, False), 7, TAGS)
    d.fit([tank(3000, 1)], [shifted(1000, 2)])
    assert np.nanmedian(d.score(shifted(600, 3))) < 3


def test_a_segment_shorter_than_the_window_is_skipped_in_training() -> None:
    d = LoopDetector(config(True, True), 7, TAGS)
    d.fit([tank(500, 1), tank(WINDOW, 3)], [tank(300, 2)])
    assert np.isfinite(d.score(tank(100, 4))[WINDOW:]).all()


def test_without_its_own_past_a_lasting_false_reading_stays_visible() -> None:
    x = tank(600, 6)
    x[300:500, TAGS.index("PV")] += 1.0
    late = slice(300 + 2 * WINDOW, 500)
    own, blind = fitted(False, True), fitted(False, False)
    plant = -1  # the last column is the plant model's
    kept = np.abs(blind.residual(x)[late, plant]).mean()
    absorbed = np.abs(own.residual(x)[late, plant]).mean()
    assert kept > 2 * absorbed


def test_a_sensor_outside_every_loop_is_not_watched(detector: LoopDetector) -> None:
    x = tank(200, 3)
    y = x.copy()
    y[:, TAGS.index("OTHER")] += 9.0
    np.testing.assert_array_equal(detector.score(x), detector.score(y))


def test_links_use_only_the_loops_own_signals() -> None:
    controller, plant = links(LOOP, TAGS, own_history=True)
    assert (controller.targets, controller.history, controller.current) == ([2], [0, 1, 2], [0, 1])
    assert (plant.targets, plant.history, plant.current) == ([1], [2, 3, 1], [2, 3])
    controller, plant = links(LOOP, TAGS, own_history=False)
    assert (controller.history, plant.history) == ([0, 1], [2, 3])


def test_controller_feed_forward_reaches_only_the_controller() -> None:
    told = LOOP.model_copy(update={"feed_forward": [], "controller_feed_forward": ["FF"]})
    controller, plant = links(told, TAGS, own_history=False)
    assert (controller.current, plant.current) == ([0, 1, 3], [2])


def test_missing_tags_drop_a_setpoint_or_skip_the_loop() -> None:
    controller, _ = links(LOOP, ["PV", "CO"], own_history=True)
    assert controller.current == [0]
    assert links(LOOP, ["SP", "CO"], own_history=True) == []
    with pytest.raises(ValueError, match="no control loop"):
        LoopDetector(config(False, True), 7, ["SP"])


def test_describe_names_skipped_loops_and_counts_parameters() -> None:
    absent = LOOP.model_copy(update={"name": "cooling", "process": "GONE"})
    d = LoopDetector(config(False, True).model_copy(update={"loops": [LOOP, absent]}), 7, TAGS)
    d.fit([tank(500, 1)], [tank(300, 2)])
    about = d.describe()
    assert about["loops_skipped"] == ["cooling"]
    # controller: 1 + 3 signals x 10 s + 2 current; plant: the same shape
    assert about["parameters"] == 33 + 33
