"""The training loop the CNN and graph detectors share: early stopping and which weights it keeps."""

from __future__ import annotations

import pytest
import torch
from torch import nn

from grid_model.config import CNNConfig
from grid_model.models.training import fit_early_stopping


@pytest.mark.parametrize(
    ("val_losses", "epochs_run", "best_epoch"),
    [
        ([3.0, 1.0, 2.0, 1.0, 0.5], 4, 1),  # a tie is not an improvement: stops after 2 stale epochs
        ([5.0, 4.0, 3.0, 2.0, 1.0], 5, 4),  # always improving: every epoch runs
    ],
)
def test_keeps_the_best_epoch_and_stops_after_patience(
    val_losses: list[float], epochs_run: int, best_epoch: int
) -> None:
    torch.manual_seed(0)
    net = nn.Linear(1, 1)
    x = torch.linspace(-1, 1, 8)[:, None]
    seen: list[torch.Tensor] = []  # the weight at the end of each epoch

    def epoch_losses() -> tuple[float, float]:
        seen.append(net.weight.detach().clone())
        return 0.0, val_losses[len(seen) - 1]

    config = CNNConfig(
        kind="cnn",
        window=8,
        channels=4,
        kernel_size=3,
        layers=1,
        train_stride=1,
        threads=1,
        epochs=5,
        patience=2,
        batch_size=4,
        learning_rate=0.1,
    )
    history = fit_early_stopping(
        net, config, 0, 8, lambda idx: nn.functional.mse_loss(net(x[idx]), 3 * x[idx]), epoch_losses
    )
    assert [h["val_loss"] for h in history] == val_losses[:epochs_run]
    assert torch.equal(net.weight, seen[best_epoch])
    assert (
        len({float(w) for w in seen}) == epochs_run
    )  # every epoch moved the weights, so the check above bites
