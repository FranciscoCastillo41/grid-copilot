"""ADR 0025: the LSTM autoencoder, on the small synthetic plant of the layer tests."""

from __future__ import annotations

from typing import Literal

import numpy as np
import pytest
from test_layers import TAGS, fit_split, plant

from grid_model.config import LSTMAutoencoderConfig
from grid_model.models.lstm_ae import LSTMAutoencoderDetector

Score = Literal["worst_tag", "window_mean"]
WINDOW = 8


def fitted(score: Score, seed: int = 7) -> LSTMAutoencoderDetector:
    config = LSTMAutoencoderConfig(
        window=WINDOW,
        hidden=16,
        latent=4,
        score=score,
        epochs=8,
        batch_size=64,
        learning_rate=0.01,
        train_stride=2,
        patience=3,
        threads=1,
    )
    d = LSTMAutoencoderDetector(config, seed, len(TAGS))
    d.fit(*fit_split(3000))
    return d


@pytest.fixture(scope="module", params=["worst_tag", "window_mean"])
def detector(request: pytest.FixtureRequest) -> LSTMAutoencoderDetector:
    return fitted(request.param)


def test_scores_are_causal_with_an_exact_warmup(detector: LSTMAutoencoderDetector) -> None:
    x = plant(400, 5)
    y = x.copy()
    y[300:] += 5.0
    a, b = detector.score(x), detector.score(y)
    assert np.isnan(a[: WINDOW - 1]).all()
    assert np.isfinite(a[WINDOW - 1 :]).all()
    np.testing.assert_allclose(a[:300], b[:300], rtol=1e-5)
    assert b[300] > a[300]  # the scored second itself is in its window


def test_broken_relation_raises_the_score(detector: LSTMAutoencoderDetector) -> None:
    x = plant(600, 6)
    broken = x.copy()
    broken[300:400, TAGS.index("P2_B")] += 4.0  # P2_B normally follows P2_A
    clean, attacked = detector.score(x), detector.score(broken)
    assert np.median(attacked[310:400]) > 3 * np.median(clean[310:400])


def test_training_lowers_the_loss(detector: LSTMAutoencoderDetector) -> None:
    losses = [h["val_loss"] for h in detector.history]
    assert min(losses) < 0.5 * losses[0]


def test_same_seed_same_scores(detector: LSTMAutoencoderDetector) -> None:
    x = plant(300, 8)
    np.testing.assert_array_equal(fitted(detector.config.score).score(x), detector.score(x))


def test_segments_shorter_than_a_window() -> None:
    d = fitted("worst_tag")
    assert np.isnan(d.score(plant(WINDOW - 1, 1))).all()
    with pytest.raises(ValueError, match="one full window"):
        d.fit([plant(WINDOW - 1, 1)], [plant(100, 2)])
