"""Producer side of `check_scorer.v1` (ADR 0030): fit a few control checks on the committed `train1` fixture,
export them, and score the `test1` fixture. The golden files are what the Go consumer's parity test reads.

`UPDATE_GOLDEN=1 uv run pytest tests/test_export_checks.py` rewrites them. Without it, the test refits and
requires the same numbers. Ten minutes of data cannot fit a real check: this is a test of the export only.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import yaml

from grid_model.config import CheckSetConfig
from grid_model.data import load_split
from grid_model.export import write, write_reference
from grid_model.export_checks import check_reference_rows, check_scorer
from grid_model.models.checks import CheckSet, NormalFile

REPO = Path(__file__).resolve().parents[2]
FIXTURE = REPO / "contracts" / "fixtures" / "sensor_frame" / "21.03"
GOLDEN = REPO / "contracts" / "fixtures" / "check_scorer" / "21.03"
# What 21.03 calls two of the tags, as in evals/configs/hai-checks.yaml.
RENAMES = {"P2_HILout": "P2_AutoSD", "P2_CO_rpm": "P2_SCO"}
# Checks whose tags move in the fixture: commands, a valve, readings, and every kind of change_s.
NAMES = [
    "pressure command",
    "level valve position",
    "turbine speed",
    "return tank balance",
    "outflow",
    "pressure response",
]
LINE = 2.5
HOLD_S = 30


def _config() -> CheckSetConfig:
    full = yaml.safe_load((REPO / "model" / "configs" / "checks.yaml").read_text())
    kept = [c for c in full["checks"] if c["name"] in NAMES]
    lags = [0, 1, 2, 3, 4, 5, 10, 20]
    return CheckSetConfig.model_validate({**full, "checks": kept, "lags_s": lags, "fit_stride": 1})


def _export() -> tuple[dict[str, Any], list[tuple[int, float, bool]]]:
    config = _config()
    train = load_split(FIXTURE, "train1", "21.03")
    values = train.segments[0].values
    halves = [values[:300], values[300:]]
    checks = CheckSet(config, [RENAMES.get(t, t) for t in train.tags])
    checks.fit([NormalFile(str(i), half) for i, half in enumerate(halves)])
    provenance: dict[str, object] = {
        "dataset_version": "21.03",
        "checks_sha256": hashlib.sha256(config.model_dump_json().encode()).hexdigest(),
        "source": "golden fixture: contracts/fixtures/sensor_frame/21.03/train1 (600 s), test only",
        "train_manifests": {"train1": train.manifest_sha256},
    }
    artifact = check_scorer(checks, train.tags, halves, provenance)
    rows = check_reference_rows(checks, load_split(FIXTURE, "test1", "21.03"), LINE)
    return json.loads(json.dumps(artifact)), rows  # the JSON the consumer would read


def _write_golden(artifact: dict[str, Any], rows: list[tuple[int, float, bool]]) -> None:
    write(artifact, GOLDEN / "check_scorer.json")
    write_reference(rows, GOLDEN / "test1_reference.csv")
    rule = {
        "source_run_id": "fixture",
        "git_sha": "fixture",
        "checks_sha256": artifact["provenance"]["checks_sha256"],
        "line": LINE,
        "hold_s": HOLD_S,
    }
    (GOLDEN / "frozen_checks.json").write_text(json.dumps(rule, indent=2) + "\n")


def _assert_close(got: Any, want: Any, at: str = "artifact") -> None:
    if isinstance(want, dict):
        assert got.keys() == want.keys(), at
        for k in want:
            _assert_close(got[k], want[k], f"{at}.{k}")
    elif isinstance(want, list):
        assert len(got) == len(want), at
        for i, (g, w) in enumerate(zip(got, want, strict=True)):
            _assert_close(g, w, f"{at}[{i}]")
    elif isinstance(want, float):  # ridge weights: BLAS order differs by machine
        assert got == pytest.approx(want, rel=1e-6, abs=1e-6), at
    else:
        assert got == want, at


def test_check_scorer_golden() -> None:
    artifact, rows = _export()
    if os.environ.get("UPDATE_GOLDEN") == "1":
        _write_golden(artifact, rows)
    _assert_close(artifact, json.loads((GOLDEN / "check_scorer.json").read_text()))
    with (GOLDEN / "test1_reference.csv").open() as f:
        golden = list(csv.DictReader(f))
    assert [int(r["timestamp_ms"]) for r in golden] == [t for t, _, _ in rows]
    np.testing.assert_allclose([float(r["score"]) for r in golden], [s for _, s, _ in rows], rtol=1e-6)
    assert [r["alarm_frozen"] == "1" for r in golden] == [a for _, _, a in rows]
    alarms = np.array([a for _, _, a in rows])
    assert np.count_nonzero(np.diff(alarms.astype(int)) == 1) >= 2, "the Go parity test needs several alarms"


def test_the_plant_s_own_tag_names_are_exported() -> None:
    artifact, _ = _export()
    speed = next(c for c in artifact["checks"] if c["name"] == "turbine speed")
    assert [i["tag"] for i in speed["inputs"]] == ["P2_CO_rpm"]


def test_export_refuses_unfitted_or_mislabelled_checks() -> None:
    checks = CheckSet(_config(), ["P1_PCV01D", "P1_B2016", "P1_PIT01"])
    with pytest.raises(ValueError, match="fit the checks"):
        check_scorer(checks, checks.tags, [], {})
