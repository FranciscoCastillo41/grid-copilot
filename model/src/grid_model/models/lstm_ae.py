"""ADR 0025: a causal LSTM autoencoder. It squeezes the last `window` seconds of every tag through a small
bottleneck and rebuilds them; trained on normal operation only, it should rebuild attacks badly.

The window ends at the scored second, so a score uses no future values.
"""

from __future__ import annotations

import numpy as np
import torch
from torch import nn

from grid_model.config import LSTMAutoencoderConfig
from grid_model.models.base import FloatArray, max_normalised_residual, per_tag_scale
from grid_model.models.cnn import gather_windows, window_ends
from grid_model.models.training import fit_early_stopping, set_reproducible

_SCORE_BATCH = 4096


class SequenceAutoencoder(nn.Module):
    """(batch, window, tags) -> the same shape, rebuilt from a `latent`-wide summary of the whole window."""

    def __init__(self, n_tags: int, hidden: int, latent: int) -> None:
        super().__init__()
        self.encoder = nn.LSTM(n_tags, hidden, batch_first=True)
        self.squeeze = nn.Linear(hidden, latent)
        self.decoder = nn.LSTM(latent, hidden, batch_first=True)
        self.head = nn.Linear(hidden, n_tags)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        states, _ = self.encoder(x)
        code = self.squeeze(states[:, -1])
        rebuilt, _ = self.decoder(code[:, None].expand(-1, x.shape[1], -1))
        return self.head(rebuilt)


class LSTMAutoencoderDetector:
    def __init__(self, config: LSTMAutoencoderConfig, seed: int, n_tags: int) -> None:
        self.config = config
        self.seed = seed
        torch.manual_seed(seed)
        self.net = SequenceAutoencoder(n_tags, config.hidden, config.latent)
        self.scale: FloatArray | None = None
        self.history: list[dict[str, float]] = []

    def _windows(self, segments: list[FloatArray]) -> torch.Tensor:
        w = self.config.window
        stops = [window_ends(s.shape[0] + 1, w, self.config.train_stride) for s in segments]
        parts = [gather_windows(s, e, w) for s, e in zip(segments, stops, strict=True) if e.size]
        if not parts:
            raise ValueError(f"no segment has {w} rows, one full window")
        return torch.from_numpy(np.concatenate(parts)).float()

    def _loss(self, x: torch.Tensor) -> float:
        self.net.eval()
        total = 0.0
        with torch.no_grad():
            for batch in x.split(_SCORE_BATCH):
                total += float(nn.functional.mse_loss(self.net(batch), batch, reduction="sum"))
        return total / x.numel()

    def fit(self, fit: list[FloatArray], val: list[FloatArray]) -> None:
        cfg = self.config
        set_reproducible(cfg.threads, self.seed)
        x, vx = self._windows(fit), self._windows(val)

        def batch_loss(idx: torch.Tensor) -> torch.Tensor:
            batch = x[idx]
            return nn.functional.mse_loss(self.net(batch), batch)

        self.history = fit_early_stopping(
            self.net, cfg, self.seed, x.shape[0], batch_loss, lambda: (self._loss(x), self._loss(vx))
        )
        self.scale = per_tag_scale([self._errors(v, None)[0] for v in val])

    def _errors(self, values: FloatArray, scale: FloatArray | None) -> tuple[FloatArray, FloatArray]:
        """Per row t, from the window ending at t: the newest second's error per tag, and the window's root
        mean squared error in units of `scale` (all NaN without one). NaN for the first `window - 1` rows."""
        w = self.config.window
        newest = np.full(values.shape, np.nan)
        window_mean = np.full(values.shape[0], np.nan)
        stops = window_ends(values.shape[0] + 1, w, 1)
        self.net.eval()
        with torch.no_grad():
            for i in range(0, stops.size, _SCORE_BATCH):
                rows = stops[i : i + _SCORE_BATCH] - 1
                x = torch.from_numpy(gather_windows(values, rows + 1, w)).float()
                error = (x - self.net(x)).double().numpy()
                newest[rows] = error[:, -1]
                if scale is not None:
                    window_mean[rows] = np.sqrt(np.mean((error / scale) ** 2, axis=(1, 2)))
        return newest, window_mean

    def score(self, values: FloatArray) -> FloatArray:
        if self.scale is None:
            raise RuntimeError("fit before score")
        newest, window_mean = self._errors(values, self.scale)
        if self.config.score == "window_mean":
            return window_mean
        return max_normalised_residual(newest, self.scale)

    def describe(self) -> dict[str, object]:
        return {
            "architecture": f"causal LSTM autoencoder, {self.config.score} reconstruction error",
            "window": self.config.window,
            "parameters": sum(p.numel() for p in self.net.parameters()),
            "epochs_run": len(self.history),
            "history": self.history,
        }
