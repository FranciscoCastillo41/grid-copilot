"""Evaluation plans (YAML) and the frozen-parameters record they produce."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

from grid_evals.calibrate import Choice, Grid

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


def load_plan[P: ValidationPlan | ExamPlan](path: Path, kind: type[P]) -> P:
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

    def params_sha256(self) -> str:
        """Hash of the choices alone: written before held-out labels are read."""
        blob = json.dumps({k: v.model_dump(mode="json") for k, v in self.choices.items()}, sort_keys=True)
        return hashlib.sha256(blob.encode()).hexdigest()


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
