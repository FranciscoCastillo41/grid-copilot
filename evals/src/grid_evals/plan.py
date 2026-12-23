"""Evaluation plans (YAML) and the frozen-parameters record they produce."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

from grid_evals.calibrate import Choice, Grid
from grid_evals.fusion import Anchors

REPO_ROOT = Path(__file__).resolve().parents[3]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ValidationPlan(_Strict):
    """Calibrate on labelled validation, freeze, then score the held-out pile once (ADR 0009)."""

    name: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    dataset_version: str
    data_root: Path
    detectors: dict[str, Path]  # detector name -> model config (relative paths: from the repo root)
    validation_splits: list[str] = Field(min_length=1)
    heldout_splits: list[str] = Field(min_length=1)
    grid: Grid = Field(default_factory=Grid)
    bootstrap_resamples: int = Field(default=2000, ge=1000)


class ExamPlan(_Strict):
    """Retrain on a new dataset version, apply frozen parameters, score the exam pile once."""

    name: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    dataset_version: str
    data_root: Path
    detectors: dict[str, Path]
    exam_splits: list[str] = Field(min_length=1)
    frozen: Path
    expected_params_sha256: str = Field(pattern=r"^[0-9a-f]{64}$", description="From the validation report")
    reference_detectors: dict[str, Path] = Field(description="The configs of the frozen run, for comparison")
    results_dir: Path = Field(description="Committed results: the exam report and its lock are written here")
    bootstrap_resamples: int = Field(default=2000, ge=1000)
    post_exam: bool = Field(
        default=False, description="ADR 0013 item 7: labels already seen before the design; not a clean test"
    )
    notice: str | None = Field(default=None, description="Printed at the top of the report")


def resolve(path: Path) -> Path:
    return path if path.is_absolute() else REPO_ROOT / path


class RecalPlan(_Strict):
    """ADR 0012: per-site recalibration on a new dataset version, two whole-file folds. Not the exam."""

    name: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    dataset_version: str
    data_root: Path
    detectors: dict[str, Path]
    reference_detectors: dict[str, Path] = Field(description="The configs of the frozen run, for comparison")
    frozen: Path
    expected_params_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    files: tuple[str, str] = Field(description="The two labelled files; each calibrates, the other evaluates")
    budgets: list[int] = Field(default_factory=lambda: [1, 2, 3, 5, 8, 12], description="Attacks seen")
    grid: Grid = Field(default_factory=lambda: Grid(k_min=0.25, k_max=8.0, k_steps=96))
    pair_k_steps: int = Field(default=32, ge=3)
    min_gap_s: int = Field(default=70, description="ADR 0009 purge: CNN window + smoothing")
    reference_record: Path = Field(description="A run report of the frozen version, for its tag list")
    results_dir: Path
    sites_dir: Path
    scorecard: Path | None = None
    bootstrap_resamples: int = Field(default=2000, ge=1000)


def load_plan[P: ValidationPlan | ExamPlan | RecalPlan](path: Path, kind: type[P]) -> P:
    return kind.model_validate(yaml.safe_load(path.read_text()))


class Frozen(BaseModel):
    """Everything chosen on validation (and the champion, chosen on held-out 21.03) before the exam."""

    model_config = ConfigDict(frozen=True)
    protocol: str = "ADR 0009"
    source_run_id: str
    git_sha: str
    dataset_version: str
    validation_splits: list[str]
    choices: dict[str, Choice]  # candidate name -> chosen rule
    best_fusion: str
    champion: str | None = None  # set after the held-out comparison
    champion_reason: str | None = None
    # Detector -> hash of its config apart from the data section. Files frozen before this field have none.
    hyperparameters_sha256: dict[str, str] | None = None

    def params_sha256(self) -> str:
        """Hash of the choices alone: written before held-out labels are read."""
        blob = json.dumps({k: v.model_dump(mode="json") for k, v in self.choices.items()}, sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class SiteCalibration(BaseModel):
    """Where a site's parameters came from."""

    model_config = ConfigDict(frozen=True)
    split: str
    events_used: int
    events_in_file: int
    run_id: str


class SiteParams(Frozen):
    """Per-site parameters (ADR 0012 item 9): the `frozen.json` schema plus a site id and its anchors.

    `Frozen.model_validate_json` reads this file too, so one parser serves both.
    """

    site_id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")
    base_params_sha256: str = Field(pattern=r"^[0-9a-f]{64}$", description="The frozen choices this replaces")
    anchors: Anchors
    calibration: SiteCalibration
