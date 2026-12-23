"""Run configuration: one pydantic model per run, loaded from `configs/*.yaml`.

Every hyperparameter that changes behaviour lives here, not in code.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

REPO_ROOT = Path(__file__).resolve().parents[3]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class DataConfig(_Strict):
    """Which `sensor_frame.v1` splits to read and how to hold out validation."""

    root: Path = Field(
        description="Directory holding one sub-directory per split, e.g. data/processed/hai/21.03"
    )
    train_splits: list[str] = Field(min_length=1)
    test_splits: list[str] = Field(min_length=1)
    val_fraction: float = Field(
        gt=0.0, lt=1.0, description="Share of train rows, taken from the end in time, held out for thresholds"
    )
    purge_seconds: int = Field(
        ge=0,
        description="Fit rows this close before the first validation row are dropped (set to the CNN window)",
    )


class ScoringConfig(_Strict):
    """How raw per-second scores become alarms. Applied identically to every detector."""

    smooth_seconds: int = Field(ge=1, description="Trailing (causal) moving average over this many seconds")
    target_false_alarms_per_day: float = Field(
        gt=0.0,
        description="Threshold rule: lowest threshold with at most this many alarm events/day on validation",
    )


class ZScoreConfig(_Strict):
    kind: Literal["zscore"] = "zscore"


class PCAConfig(_Strict):
    kind: Literal["pca"] = "pca"
    explained_variance: float = Field(gt=0.0, lt=1.0)


class IForestConfig(_Strict):
    kind: Literal["iforest"] = "iforest"
    n_estimators: int = Field(ge=1)
    max_samples: int = Field(ge=2)
    fit_rows: int = Field(ge=2, description="Rows sampled (seeded) from the fit data")


class CNNConfig(_Strict):
    kind: Literal["cnn"] = "cnn"
    window: int = Field(ge=2, description="Seconds of history used to predict the next second")
    channels: int = Field(ge=1)
    kernel_size: int = Field(ge=1)
    layers: int = Field(ge=1, description="Dilated conv layers; dilation doubles per layer")
    epochs: int = Field(ge=1)
    batch_size: int = Field(ge=1)
    learning_rate: float = Field(gt=0.0)
    train_stride: int = Field(ge=1, description="Use every n-th window for training (stride 1 at scoring)")
    patience: int = Field(ge=1, description="Early stopping on validation loss")
    threads: int = Field(ge=1)


Lag = Annotated[int, Field(ge=0, le=3600)]


class PhysicsPair(_Strict):
    """One declared relationship: `target` predicted from lagged `inputs` (ADR 0013)."""

    target: str
    inputs: list[str] = Field(min_length=1)


class PhysicsConfig(_Strict):
    kind: Literal["physics"] = "physics"
    lags: list[Lag] = Field(min_length=1, description="Input lags in seconds (causal: never negative)")
    pairs: list[PhysicsPair] = Field(min_length=1)


class SubsystemConfig(_Strict):
    kind: Literal["subsystem"] = "subsystem"
    explained_variance: float = Field(gt=0.0, lt=1.0)
    group_quantile: float = Field(
        gt=0.0, lt=1.0, description="Each group's score is divided by this quantile of it on the train tail"
    )


class DriftConfig(_Strict):
    kind: Literal["drift"] = "drift"
    window: int = Field(ge=2, description="Trailing mean of each residual channel over this many seconds")
    explained_variance: float = Field(gt=0.0, lt=1.0)
    lags: list[Lag] = Field(min_length=1)
    pairs: list[PhysicsPair] = Field(min_length=1)


class GraphConfig(_Strict):
    """ADR 0016: physics-informed graph forecaster. Training as `CNNConfig`; the graph is declared here."""

    kind: Literal["graph"] = "graph"
    window: int = Field(
        ge=2, description="Seconds of each node's own history used to predict the next second"
    )
    hidden: int = Field(ge=1, description="Width of node states and of the per-node history encoder")
    rounds: int = Field(ge=1, description="Message-passing rounds along the declared edges")
    epochs: int = Field(ge=1)
    batch_size: int = Field(ge=1)
    learning_rate: float = Field(gt=0.0)
    train_stride: int = Field(ge=1, description="Use every n-th window for training (stride 1 at scoring)")
    patience: int = Field(ge=1, description="Early stopping on train-tail loss")
    threads: int = Field(ge=1)
    lags: list[Lag] = Field(min_length=1, description="Input lags of the physics pairs")
    pairs: list[PhysicsPair] = Field(min_length=1, description="Command/response and redundant-sensor checks")
    balance_lags: list[Annotated[int, Field(ge=1, le=3600)]] = Field(
        min_length=1, description="Lags of the balances: >= 1 s, so a level is predicted from its past"
    )
    balances: list[PhysicsPair] = Field(
        default_factory=list[PhysicsPair],
        description="Mass balances: a level from its own past and its flows",
    )
    devices: dict[str, list[str]] = Field(description="Plant device -> the tags that measure or drive it")
    links: list[tuple[str, str]] = Field(description="Device-device connections (published plant graph)")
    hub_links: list[tuple[str, str]] = Field(description="Process hub-hub connections, e.g. P1-P4")


class LSTMAutoencoderConfig(_Strict):
    """ADR 0025: causal LSTM autoencoder. Training as `CNNConfig`."""

    kind: Literal["lstm_ae"] = "lstm_ae"
    window: int = Field(ge=2, description="Seconds rebuilt per score, ending at the scored second")
    hidden: int = Field(ge=1, description="Width of the encoder and decoder LSTMs")
    latent: int = Field(ge=1, description="Width of the bottleneck between them")
    score: Literal["worst_tag", "window_mean"] = Field(
        description="Worst tag's error on the newest second, or root mean squared error of the whole window"
    )
    epochs: int = Field(ge=1)
    batch_size: int = Field(ge=1)
    learning_rate: float = Field(gt=0.0)
    train_stride: int = Field(ge=1, description="Use every n-th window for training (stride 1 at scoring)")
    patience: int = Field(ge=1, description="Early stopping on train-tail loss")
    threads: int = Field(ge=1)


class ControlLoop(_Strict):
    """A documented feedback loop (ADR 0028): the setpoint drives the outputs, they drive the process."""

    name: str
    setpoints: list[str] = Field(min_length=1)
    process: str = Field(description="The measured variable the loop holds at its setpoint")
    outputs: list[str] = Field(
        min_length=1, description="Commands to the valves or pump, and their positions"
    )
    feed_forward: list[str] = Field(default_factory=list, description="Other drivers of the process")
    controller_feed_forward: list[str] = Field(
        default_factory=list, description="Disturbances the controller itself is told about"
    )


class LoopNetworkConfig(_Strict):
    hidden: int = Field(ge=1, description="Width of the two hidden layers")
    epochs: int = Field(ge=1)
    batch_size: int = Field(ge=1)
    learning_rate: float = Field(gt=0.0)
    train_stride: int = Field(ge=1, description="Use every n-th second for training (every one at scoring)")
    patience: int = Field(ge=1, description="Early stopping on train-tail loss")
    threads: int = Field(ge=1)


class LoopConfig(_Strict):
    """ADR 0028: one controller model and one plant model per control loop."""

    kind: Literal["loop"] = "loop"
    window: int = Field(ge=1, description="Seconds of history each prediction sees")
    own_history: bool = Field(
        description="Whether a prediction also sees the past of the signal it predicts. With it, a false "
        "reading that lasts soon looks normal; without it, the prediction is less exact"
    )
    ridge: float = Field(gt=0.0, description="Penalty of the linear form, per training row")
    network: LoopNetworkConfig | None = Field(default=None, description="None: the linear form")
    loops: list[ControlLoop] = Field(min_length=1)


class CheckConfig(_Strict):
    """One relationship from the plant's documentation (ADR 0029): `target` follows from `inputs`."""

    name: str
    loop: str = Field(description="The control loop to name when this check alarms")
    target: str
    inputs: list[str] = Field(min_length=1)
    change_s: int = Field(ge=0, description="Predict the change over this many seconds; 0 predicts the level")
    meaning: str = Field(description="What an alarm of this check says is wrong, for the operator")


class CheckSetConfig(_Strict):
    """ADR 0029: every check of one plant, and how all of them are fitted."""

    lags_s: list[int] = Field(min_length=1, description="How long ago each input is read, in seconds")
    ridge: float = Field(gt=0.0)
    fit_stride: int = Field(ge=1, description="Use every n-th second for fitting (every one at scoring)")
    smooth_s: int = Field(ge=1, description="Errors are averaged over this many seconds")
    checks: list[CheckConfig] = Field(min_length=1)


ModelConfig = Annotated[
    ZScoreConfig
    | PCAConfig
    | IForestConfig
    | CNNConfig
    | SubsystemConfig
    | PhysicsConfig
    | DriftConfig
    | GraphConfig
    | LSTMAutoencoderConfig
    | LoopConfig,
    Field(discriminator="kind"),
]


class RunConfig(_Strict):
    name: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]*$")
    seed: int
    dataset_version: str
    data: DataConfig
    scoring: ScoringConfig
    model: ModelConfig

    def hash(self) -> str:
        """Short content hash of the config, used in run ids.

        A data root inside the repo counts as its path from the repo root, so every checkout of one config
        gives the same hash.
        """
        raw = self.model_dump(mode="json")
        if self.data.root.is_relative_to(REPO_ROOT):
            raw["data"]["root"] = self.data.root.relative_to(REPO_ROOT).as_posix()
        blob = json.dumps(raw, sort_keys=True).encode()
        return hashlib.sha256(blob).hexdigest()[:12]


def load_config(path: Path) -> RunConfig:
    """Load a YAML config. A relative `data.root` is resolved against the repo root (parent of `model/`)."""
    raw = yaml.safe_load(path.read_text())
    config = RunConfig.model_validate(raw)
    if not config.data.root.is_absolute():
        data = config.data.model_copy(update={"root": REPO_ROOT / config.data.root})
        config = config.model_copy(update={"data": data})
    return config
