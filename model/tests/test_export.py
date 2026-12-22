"""Producer side of `pca_scorer.v1` (ADR 0011): fit PCA on the committed `train1` fixture, export it, and
score the `test1` fixture. The committed golden files are what the Go consumer's parity test reads.

`UPDATE_GOLDEN=1 uv run pytest tests/test_export.py` rewrites them. Without it, the test refits and requires
the same numbers (to 1e-9: BLAS summation order differs between machines, so bytes may not).
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
from pathlib import Path

import numpy as np
import pytest
import yaml
from typer.testing import CliRunner

from grid_model.cli import app
from grid_model.config import PCAConfig, RunConfig
from grid_model.data import Normaliser, load_split, select, time_split, varying_tags
from grid_model.export import (
    SCHEMA_VERSION,
    from_pipeline,
    frozen_pca_k,
    pca_scorer,
    reference_rows,
    write,
    write_reference,
)
from grid_model.models.pca import PCADetector
from grid_model.scoring import causal_moving_average, threshold_for_false_alarm_rate
from grid_model.train import fit_pipeline

REPO = Path(__file__).resolve().parents[2]
FIXTURE = REPO / "contracts" / "fixtures" / "sensor_frame" / "21.03"
GOLDEN = REPO / "contracts" / "fixtures" / "pca_scorer" / "21.03"
SMOOTH = 10
SEED = 7
TOL = 1e-9
# A second, fixed alarm line inside the test1 score range. The fixture-fitted PCA scores all of test1 far
# above the frozen line, so this line is what gives the Go parity test several alarm runs to reproduce.
TEST_LINE = 200.0
# The 600 s fixture is too short for the production purge gap; 0 keeps the golden fit identical to before it.
PURGE_S = 0


def _frozen_k() -> float:
    frozen = json.loads((GOLDEN / "frozen_params.json").read_text())
    rule = frozen["choices"][frozen["champion"]]["rule"]
    assert rule == {"kind": "single", "detector": "pca", "k": rule["k"]}
    return float(rule["k"])


def _fit() -> tuple[dict[str, object], float, list[tuple[int, float, bool, bool]]]:
    train = load_split(FIXTURE, "train1", "21.03")
    fit_raw, val_raw = time_split(train.segments, 0.15, PURGE_S)
    tags = varying_tags(fit_raw, train.tags)
    fit = [select(s, train.tags, tags) for s in fit_raw]
    val = [select(s, train.tags, tags) for s in val_raw]
    norm = Normaliser.fit(fit, tags)
    det = PCADetector(PCAConfig(explained_variance=0.99), SEED)
    det.fit([norm.transform(s.values) for s in fit], [norm.transform(s.values) for s in val])
    val_scores = [causal_moving_average(det.score(norm.transform(s.values)), SMOOTH) for s in val]
    anchor = threshold_for_false_alarm_rate(val_scores, 1.0)
    artifact = pca_scorer(
        all_tags=train.tags,
        normaliser=norm,
        detector=det,
        anchor=anchor,
        smooth_seconds=SMOOTH,
        provenance={
            "dataset_version": "21.03",
            "source": "golden fixture: contracts/fixtures/sensor_frame/21.03/train1 (600 s), test only",
            "train_manifests": {"train1": train.manifest_sha256},
            "seed": SEED,
            "explained_variance": 0.99,
            "val_fraction": 0.15,
        },
    )
    line = _frozen_k() * anchor
    test = load_split(FIXTURE, "test1", "21.03")
    rows: list[tuple[int, float, bool, bool]] = []
    for seg in test.segments:
        s = causal_moving_average(det.score(norm.transform(select(seg, test.tags, tags).values)), SMOOTH)
        rows += [
            (int(t), float(v), bool(v > line), bool(v > TEST_LINE))
            for t, v in zip(seg.timestamps, s, strict=True)
        ]
    return artifact, line, rows


def _write_reference(line: float, rows: list[tuple[int, float, bool, bool]]) -> None:
    lines = {"frozen": line, "test": TEST_LINE, "frozen_rule": "k x anchor, k from frozen_params.json"}
    (GOLDEN / "test1_reference.json").write_text(json.dumps(lines, indent=1) + "\n")
    with (GOLDEN / "test1_reference.csv").open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["timestamp_ms", "score", "alarm_frozen", "alarm_test"])
        for t, v, a, b in rows:
            w.writerow([t, repr(v), int(a), int(b)])


def _read_reference() -> list[tuple[int, float, bool, bool]]:
    with (GOLDEN / "test1_reference.csv").open() as f:
        return [
            (int(r["timestamp_ms"]), float(r["score"]), r["alarm_frozen"] == "1", r["alarm_test"] == "1")
            for r in csv.DictReader(f)
        ]


def test_pca_scorer_golden() -> None:
    artifact, line, rows = _fit()
    if os.environ.get("UPDATE_GOLDEN") == "1":
        write(artifact, GOLDEN / "pca_scorer.json")
        _write_reference(line, rows)
    golden = json.loads((GOLDEN / "pca_scorer.json").read_text())
    fresh = json.loads(json.dumps(artifact))  # the JSON the consumer would read
    assert golden["schema_version"] == SCHEMA_VERSION
    for key in ("input_tags", "tags", "smooth_seconds", "provenance"):
        assert golden[key] == fresh[key], key
    for key in ("normaliser", "pca"):
        for sub, value in golden[key].items():
            np.testing.assert_allclose(value, fresh[key][sub], rtol=TOL, atol=TOL)
    np.testing.assert_allclose(golden["residual_scale"], fresh["residual_scale"], rtol=TOL)
    assert golden["anchor"] == pytest.approx(fresh["anchor"], rel=TOL)

    lines = json.loads((GOLDEN / "test1_reference.json").read_text())
    assert lines["frozen"] == pytest.approx(line, rel=TOL)
    assert lines["test"] == TEST_LINE
    ref = _read_reference()
    assert [r[0] for r in ref] == [r[0] for r in rows]
    np.testing.assert_allclose([r[1] for r in ref], [r[1] for r in rows], rtol=1e-7, atol=1e-9)
    assert [r[2:] for r in ref] == [r[2:] for r in rows]
    assert 0 < sum(r[3] for r in rows) < len(rows), "the test line must give the parity test some runs"


def test_export_refuses_unfitted() -> None:
    det = PCADetector(PCAConfig(explained_variance=0.9), SEED)
    norm = Normaliser(["a"], np.zeros(1), np.ones(1))
    with pytest.raises(ValueError, match="fit the detector"):
        pca_scorer(all_tags=["a"], normaliser=norm, detector=det, anchor=1.0, smooth_seconds=1, provenance={})


def _fixture_config(kind: str = "pca") -> RunConfig:
    """`fit_pipeline` on the fixture with the golden's settings: the export path used on full HAI."""
    model: dict[str, object] = (
        {"kind": "pca", "explained_variance": 0.99} if kind == "pca" else {"kind": kind}
    )
    return RunConfig.model_validate(
        {
            "name": "fixture-pca",
            "seed": SEED,
            "dataset_version": "21.03",
            "data": {
                "root": str(FIXTURE),
                "train_splits": ["train1"],
                "test_splits": ["test1"],
                "val_fraction": 0.15,
                "purge_seconds": PURGE_S,
            },
            "scoring": {"smooth_seconds": SMOOTH, "target_false_alarms_per_day": 1.0},
            "model": model,
        }
    )


def test_from_pipeline_matches_the_golden_fit() -> None:
    """The exporter on `fit_pipeline`'s output gives the same numbers as the golden (ADR 0011 parity), so a
    full-HAI export is the model Phase 3 evaluated."""
    fresh = json.loads(json.dumps(from_pipeline(fit_pipeline(_fixture_config()))))
    golden = json.loads((GOLDEN / "pca_scorer.json").read_text())
    for key in ("input_tags", "tags", "smooth_seconds"):
        assert golden[key] == fresh[key], key
    for key in ("normaliser", "pca"):
        for sub, value in golden[key].items():
            np.testing.assert_allclose(value, fresh[key][sub], rtol=TOL, atol=TOL)
    np.testing.assert_allclose(golden["residual_scale"], fresh["residual_scale"], rtol=TOL)
    assert golden["anchor"] == pytest.approx(fresh["anchor"], rel=TOL)
    prov = fresh["provenance"]
    assert prov["dataset_version"] == "21.03"
    assert prov["train_manifests"] == golden["provenance"]["train_manifests"]
    assert prov["purge_seconds"] == PURGE_S
    assert {"config_hash", "git_sha", "git_dirty", "fit_rows", "val_rows"} <= prov.keys()


def test_reference_rows_match_the_golden_reference(tmp_path: Path) -> None:
    pipeline = fit_pipeline(_fixture_config())
    test = load_split(FIXTURE, "test1", "21.03", labels=False)
    line = _frozen_k() * pipeline.threshold
    path = tmp_path / "ref.csv"
    write_reference(reference_rows(pipeline, test.segments, line), path)
    with path.open() as f:
        mine = list(csv.DictReader(f))
    golden = _read_reference()
    assert [int(r["timestamp_ms"]) for r in mine] == [g[0] for g in golden]
    np.testing.assert_allclose(
        [float(r["score"]) for r in mine], [g[1] for g in golden], rtol=1e-7, atol=1e-9
    )
    assert [r["alarm_frozen"] == "1" for r in mine] == [g[2] for g in golden]


def test_a_score_on_the_line_is_not_an_alarm() -> None:
    pipeline = fit_pipeline(_fixture_config())
    segments = load_split(FIXTURE, "test1", "21.03", labels=False).segments
    line = float(np.nanmax(pipeline.score(segments[0])))
    rows = [r for r in reference_rows(pipeline, segments, line) if r[1] == line]
    assert rows
    assert not any(alarm for _, _, alarm in rows)


def test_export_refuses_a_whitened_pca() -> None:
    pipeline = fit_pipeline(_fixture_config())
    assert isinstance(pipeline.detector, PCADetector)
    pipeline.detector.pca.whiten = True  # the consumer has no whitening step
    with pytest.raises(ValueError, match="whitened"):
        from_pipeline(pipeline)


def test_from_pipeline_refuses_other_detectors() -> None:
    with pytest.raises(ValueError, match="PCA only"):
        from_pipeline(fit_pipeline(_fixture_config("zscore")))


def test_frozen_k_refuses_a_non_pca_champion(tmp_path: Path) -> None:
    frozen = json.loads((GOLDEN / "frozen_params.json").read_text())
    assert frozen_pca_k(GOLDEN / "frozen_params.json") == pytest.approx(_frozen_k())
    frozen["choices"][frozen["champion"]]["rule"] = {"kind": "single", "detector": "cnn", "k": 1.0}
    path = tmp_path / "frozen.json"
    path.write_text(json.dumps(frozen))
    with pytest.raises(ValueError, match="not a single PCA"):
        frozen_pca_k(path)


def test_export_pca_cli_writes_a_parity_set(tmp_path: Path) -> None:
    """The command `just alerts-parity` runs: artifact, reference and a config that pins both files."""
    config = tmp_path / "pca.yaml"
    config.write_text(yaml.safe_dump(_fixture_config().model_dump(mode="json")))
    out = tmp_path / "serving" / "fixture-pca.json"
    alerts = tmp_path / "serving" / "alerts.json"
    frozen = GOLDEN / "frozen_params.json"
    args = ["export-pca", str(config), "--out", str(out), "--frozen", str(frozen), "--reference", "test1"]
    result = CliRunner().invoke(app, [*args, "--alerts-config", str(alerts)])
    assert result.exit_code == 0, result.output
    ref = out.with_name("fixture-pca.test1_reference.csv")
    assert ref.read_text().startswith("timestamp_ms,score,alarm_frozen\n")
    cfg = json.loads(alerts.read_text())
    assert cfg["artifact"] == {"path": str(out), "sha256": hashlib.sha256(out.read_bytes()).hexdigest()}
    assert cfg["frozen"] == {"path": str(frozen), "sha256": hashlib.sha256(frozen.read_bytes()).hexdigest()}
    assert cfg["plants"] == [
        {"id": "hai-test1", "source": {"kind": "parquet", "split_dir": str(FIXTURE / "test1")}}
    ]
    prov = json.loads(out.read_text())["provenance"]
    assert prov["frozen_source_run_id"] == json.loads(frozen.read_text())["source_run_id"]


def test_export_pca_cli_refuses_a_split_it_does_not_test(tmp_path: Path) -> None:
    config = tmp_path / "pca.yaml"
    config.write_text(yaml.safe_dump(_fixture_config().model_dump(mode="json")))
    frozen = str(GOLDEN / "frozen_params.json")
    out = str(tmp_path / "a.json")
    result = CliRunner().invoke(
        app, ["export-pca", str(config), "--out", out, "--frozen", frozen, "--reference", "train1"]
    )
    assert result.exit_code != 0
    assert not (tmp_path / "a.json").exists(), "refused before fitting"


def test_export_pca_cli_refuses_a_reference_from_a_release_waiting_for_its_exam(tmp_path: Path) -> None:
    config = str(REPO / "model/configs/hai-20.07/pca.yaml")
    frozen = str(GOLDEN / "frozen_params.json")
    args = [
        "export-pca",
        config,
        "--out",
        str(tmp_path / "a.json"),
        "--frozen",
        frozen,
        "--reference",
        "test1",
    ]
    result = CliRunner().invoke(app, args)
    assert isinstance(result.exception, ValueError)
    assert "one-shot exam" in str(result.exception)


def test_frozen_k_refuses_a_bad_k(tmp_path: Path) -> None:
    frozen = json.loads((GOLDEN / "frozen_params.json").read_text())
    frozen["choices"][frozen["champion"]]["rule"]["k"] = -1.0
    path = tmp_path / "frozen.json"
    path.write_text(json.dumps(frozen))
    with pytest.raises(ValueError, match="positive and finite"):
        frozen_pca_k(path)
