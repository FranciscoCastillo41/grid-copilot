"""Primary model: a small causal 1D-CNN that forecasts every tag one second ahead from the last
`window` seconds of all tags. Score = the worst tag's forecast error in units of its normal error spread.

Each tag's forecast uses the history of every tag, so an attack that breaks how tags move together
(a spoofed level reading while the pump keeps running) shows up as a miss even if each tag alone
looks plausible.
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import numpy.typing as npt
import torch
from torch import nn

from grid_model.config import CNNConfig
from grid_model.models.base import FloatArray, max_normalised_residual, per_tag_scale

log = logging.getLogger(__name__)

_SCORE_BATCH = 4096


class CausalForecaster(nn.Module):
    """(batch, window, tags) -> (batch, tags). Dilated convs see only the past; out = last value + delta."""

    def __init__(self, n_tags: int, channels: int, kernel_size: int, layers: int) -> None:
        super().__init__()
        convs: list[nn.Module] = []
        in_ch = n_tags
        for i in range(layers):
            dilation = 2**i
            convs += [
                nn.ConstantPad1d(((kernel_size - 1) * dilation, 0), 0.0),
                nn.Conv1d(in_ch, channels, kernel_size, dilation=dilation),
                nn.ReLU(),
            ]
            in_ch = channels
        self.body = nn.Sequential(*convs)
        self.head = nn.Linear(channels, n_tags)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        h = self.body(x.transpose(1, 2))  # (B, C, W)
        # Predict the change from the last observed second: persistence is a strong prior at 1 Hz.
        return x[:, -1, :] + self.head(h[:, :, -1])


def window_ends(length: int, window: int, stride: int) -> npt.NDArray[np.int64]:
    """Indices t whose window [t - window, t) fits in a segment of `length` rows. Target is row t."""
    return np.arange(window, length, stride, dtype=np.int64)


def gather_windows(values: FloatArray, ends: npt.NDArray[np.int64], window: int) -> FloatArray:
    """Stack windows values[t - window : t] for each t in `ends`: shape (len(ends), window, tags)."""
    offsets = np.arange(-window, 0, dtype=np.int64)
    return values[ends[:, None] + offsets[None, :]]


class CNNDetector:
    def __init__(self, config: CNNConfig, seed: int, n_tags: int) -> None:
        self.config = config
        self.seed = seed
        torch.manual_seed(seed)
        self.net = CausalForecaster(n_tags, config.channels, config.kernel_size, config.layers)
        self.scale: FloatArray | None = None
        self.history: list[dict[str, float]] = []

    def _pairs(self, segments: list[FloatArray], stride: int) -> tuple[torch.Tensor, torch.Tensor]:
        xs: list[FloatArray] = []
        ys: list[FloatArray] = []
        for seg in segments:
            ends = window_ends(seg.shape[0], self.config.window, stride)
            if ends.size:
                xs.append(gather_windows(seg, ends, self.config.window))
                ys.append(seg[ends])
        if not xs:
            raise ValueError(f"no segment is longer than window={self.config.window} s")
        return (
            torch.from_numpy(np.concatenate(xs)).float(),
            torch.from_numpy(np.concatenate(ys)).float(),
        )

    def _loss(self, x: torch.Tensor, y: torch.Tensor) -> float:
        self.net.eval()
        total = 0.0
        with torch.no_grad():
            for i in range(0, x.shape[0], _SCORE_BATCH):
                pred = self.net(x[i : i + _SCORE_BATCH])
                total += float(nn.functional.mse_loss(pred, y[i : i + _SCORE_BATCH], reduction="sum"))
        return total / (x.shape[0] * x.shape[1])

    def fit(self, fit: list[FloatArray], val: list[FloatArray]) -> None:
        cfg = self.config
        # Process-wide torch settings: a run is one process (CLI), so setting them here is safe and keeps
        # every knob that changes results inside this detector's config.
        torch.set_num_threads(cfg.threads)
        torch.use_deterministic_algorithms(True)
        torch.manual_seed(self.seed)
        x, y = self._pairs(fit, cfg.train_stride)
        vx, vy = self._pairs(val, cfg.train_stride)
        gen = torch.Generator().manual_seed(self.seed)
        opt = torch.optim.Adam(self.net.parameters(), lr=cfg.learning_rate)
        best = float("inf")
        best_state = {k: v.clone() for k, v in self.net.state_dict().items()}
        stale = 0
        for epoch in range(cfg.epochs):
            self.net.train()
            order = torch.randperm(x.shape[0], generator=gen)
            for i in range(0, x.shape[0], cfg.batch_size):
                idx = order[i : i + cfg.batch_size]
                opt.zero_grad()
                loss = nn.functional.mse_loss(self.net(x[idx]), y[idx])
                loss.backward()
                opt.step()
            train_loss, val_loss = self._loss(x, y), self._loss(vx, vy)
            self.history.append({"epoch": epoch, "train_loss": train_loss, "val_loss": val_loss})
            log.info("epoch=%d train_loss=%.5f val_loss=%.5f", epoch, train_loss, val_loss)
            if val_loss < best:
                best, stale = val_loss, 0
                best_state = {k: v.clone() for k, v in self.net.state_dict().items()}
            else:
                stale += 1
                if stale >= cfg.patience:
                    break
        self.net.load_state_dict(best_state)
        self.scale = per_tag_scale([self.residual(v) for v in val])

    def residual(self, values: FloatArray) -> FloatArray:
        """Observed minus forecast per row and tag; NaN for the first `window` rows (no full history yet)."""
        out = np.full(values.shape, np.nan)
        ends = window_ends(values.shape[0], self.config.window, 1)
        self.net.eval()
        with torch.no_grad():
            for i in range(0, ends.size, _SCORE_BATCH):
                batch = ends[i : i + _SCORE_BATCH]
                x = torch.from_numpy(gather_windows(values, batch, self.config.window)).float()
                out[batch] = values[batch] - self.net(x).double().numpy()
        return out

    def score(self, values: FloatArray) -> FloatArray:
        if self.scale is None:
            raise RuntimeError("fit before score")
        residual = self.residual(values)
        scores = np.full(values.shape[0], np.nan)
        ready = ~np.isnan(residual).any(axis=1)
        scores[ready] = max_normalised_residual(residual[ready], self.scale)
        return scores

    def save(self, path: Path) -> None:
        torch.save(self.net.state_dict(), path)

    def describe(self) -> dict[str, object]:
        return {
            "architecture": "causal dilated 1D-CNN forecaster (t+1), max normalised residual over tags",
            "window": self.config.window,
            "parameters": sum(p.numel() for p in self.net.parameters()),
            "epochs_run": len(self.history),
            "history": self.history,
        }
