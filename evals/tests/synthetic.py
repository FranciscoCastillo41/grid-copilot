"""A tiny synthetic HAI-like dataset in the exact `sensor_frame.v1` layout, for end-to-end tests.

Reuses the generator of `model/tests/conftest.py` (loaded by path, so the two suites share one definition):
correlated sines plus seeded noise, step attacks on one tag. Splits:
train1, train2 (normal), test2 + test4 (labelled validation), test1 + test3 (held-out), all 1 Hz.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import numpy as np
import yaml

_spec = importlib.util.spec_from_file_location(
    "model_conftest", Path(__file__).resolve().parents[2] / "model" / "tests" / "conftest.py"
)
assert _spec is not None
assert _spec.loader is not None
model_conftest = importlib.util.module_from_spec(_spec)
sys.modules["model_conftest"] = model_conftest
_spec.loader.exec_module(model_conftest)

T0_MS = 1_600_000_000_000
Attack = tuple[int, int, str, float]

VALIDATION = ["test2", "test4"]
HELDOUT = ["test1", "test3"]
DEFAULT_ATTACKS: dict[str, list[Attack]] = {
    "test1": [(300, 360, "P1_A", 8.0), (900, 970, "P1_C", 3.0)],
    "test2": [(250, 320, "P1_B", -6.0), (800, 860, "P1_A", 6.0)],
    "test3": [(500, 580, "P1_D", 120.0)],
    "test4": [(400, 470, "P1_C", -3.0), (1000, 1050, "P1_B", 5.0)],
}


def _ts(start: int, n: int) -> np.ndarray[Any, np.dtype[np.int64]]:
    return T0_MS + 1000 * np.arange(start, start + n, dtype=np.int64)


def build(root: Path, attacks: dict[str, list[Attack]] | None = None) -> Path:
    attacks = DEFAULT_ATTACKS if attacks is None else attacks
    mc = model_conftest
    mc.write_split(root, "train1", _ts(0, 2000), mc.signals(0, 2000, seed=1, noise=0.05))
    mc.write_split(root, "train2", _ts(2600, 2000), mc.signals(2600, 2000, seed=2, noise=0.05))
    for i, name in enumerate(["test1", "test2", "test3", "test4"]):
        start = 6000 + 2000 * i
        cols, label = mc.build_test_columns(start, 1400, 10 + i, attacks[name], noise=0.025)
        mc.write_split(root, name, _ts(start, 1400), cols, {"attack": label, "attack_P1": label})
    return root


def configs(
    root: Path, directory: Path, kinds: tuple[str, ...] = ("pca", "cnn", "zscore")
) -> dict[str, Path]:
    out: dict[str, Path] = {}
    directory.mkdir(parents=True, exist_ok=True)
    for kind in kinds:
        raw: dict[str, Any] = {
            "name": f"smoke-{kind}",
            "seed": 7,
            "dataset_version": "21.03",
            "data": {
                "root": str(root),
                "train_splits": ["train1", "train2"],
                "test_splits": HELDOUT,
                "val_fraction": 0.25,
                "purge_seconds": 8,
            },
            "scoring": {"smooth_seconds": 5, "target_false_alarms_per_day": 1.0},
            "model": model_conftest.model_section(kind),
        }
        path = directory / f"{kind}.yaml"
        path.write_text(yaml.safe_dump(raw))
        out[kind] = path
    return out


def small_grid() -> dict[str, Any]:
    return {"k_steps": 8, "windows": [0, 10], "blend_weights": [0.0, 0.5, 1.0]}


def all_committed(_paths: list[Path]) -> None:
    """Stands in for `check_committed`: synthetic plans and configs live outside git."""
