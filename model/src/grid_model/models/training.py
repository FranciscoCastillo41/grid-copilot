"""The neural detectors' shared training loop: seeded mini-batches, Adam, early stopping on validation."""

from __future__ import annotations

import logging
from collections.abc import Callable

import torch
from torch import nn

from grid_model.config import CNNConfig, GraphConfig, LoopNetworkConfig, LSTMAutoencoderConfig

log = logging.getLogger(__name__)


def set_reproducible(threads: int, seed: int) -> None:
    """Process-wide torch settings: a run is one process (CLI), so setting them here is safe and keeps every
    knob that changes results inside the detector's config."""
    torch.set_num_threads(threads)
    torch.use_deterministic_algorithms(True)
    torch.manual_seed(seed)


def fit_early_stopping(
    net: nn.Module,
    config: CNNConfig | GraphConfig | LoopNetworkConfig | LSTMAutoencoderConfig,
    seed: int,
    rows: int,
    batch_loss: Callable[[torch.Tensor], torch.Tensor],
    epoch_losses: Callable[[], tuple[float, float]],
) -> list[dict[str, float]]:
    """Train `net` in place, keep the weights of the best validation epoch, and return the loss history.

    `batch_loss` takes the row indices of one batch; `epoch_losses` returns (train, validation) loss.
    """
    gen = torch.Generator().manual_seed(seed)
    opt = torch.optim.Adam(net.parameters(), lr=config.learning_rate)
    history: list[dict[str, float]] = []
    best = float("inf")
    best_state = {k: v.clone() for k, v in net.state_dict().items()}
    stale = 0
    for epoch in range(config.epochs):
        net.train()
        order = torch.randperm(rows, generator=gen)
        for i in range(0, rows, config.batch_size):
            opt.zero_grad()
            batch_loss(order[i : i + config.batch_size]).backward()
            opt.step()
        train_loss, val_loss = epoch_losses()
        history.append({"epoch": epoch, "train_loss": train_loss, "val_loss": val_loss})
        log.info("epoch=%d train_loss=%.5f val_loss=%.5f", epoch, train_loss, val_loss)
        if val_loss < best:
            best, stale = val_loss, 0
            best_state = {k: v.clone() for k, v in net.state_dict().items()}
        else:
            stale += 1
            if stale >= config.patience:
                break
    net.load_state_dict(best_state)
    return history
