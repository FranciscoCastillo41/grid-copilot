"""`evals validate | layered | graph | exam | recalibrate | seeds | compare-scores`."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import typer

from grid_evals.drift import compare_scores
from grid_evals.graph import GraphPlan, run_graph_validation
from grid_evals.layered import LayeredPlan, run_layered_validation
from grid_evals.pipeline import run_exam, run_validation, seed_study
from grid_evals.plan import ExamPlan, Frozen, RecalPlan, ValidationPlan, load_plan, resolve
from grid_evals.recalibrate import run_recalibration

app = typer.Typer(no_args_is_help=True)
RUNS = Path("artifacts/evals")


def _logging() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")


@app.command()
def validate(plan: Path, out: Path = RUNS) -> None:
    """Calibrate on labelled validation, freeze, score held-out once, pick the champion (ADR 0009)."""
    _logging()
    path = run_validation(load_plan(plan, ValidationPlan), resolve(out))
    typer.echo(f"report: {path / 'report.md'}\nfrozen: {path / 'frozen.json'}")


@app.command()
def layered(plan: Path, out: Path = RUNS) -> None:
    """ADR 0013: choose the layered vote on 21.03 validation, freeze, score held-out once against PCA."""
    _logging()
    path = run_layered_validation(load_plan(plan, LayeredPlan), resolve(out))
    typer.echo(f"report: {path / 'report.md'}\nfrozen: {path / 'frozen.json'}")


@app.command()
def graph(plan: Path, out: Path = RUNS) -> None:
    """ADR 0016: choose the graph detector's line on 21.03 validation, freeze, compare once with PCA."""
    _logging()
    path = run_graph_validation(load_plan(plan, GraphPlan), resolve(out))
    typer.echo(f"report: {path / 'report.md'}\nfrozen: {path / 'frozen.json'}")


@app.command()
def exam(plan: Path, out: Path = RUNS) -> None:
    """The final exam: retrain on the new version, apply frozen.json, read exam labels once."""
    _logging()
    path = run_exam(load_plan(plan, ExamPlan), resolve(out))
    typer.echo(f"report: {path / 'report.md'}")


@app.command()
def recalibrate(plan: Path, out: Path = RUNS) -> None:
    """ADR 0012 follow-up (not the exam): per-site recalibration, two whole-file folds, learning curve."""
    _logging()
    path = run_recalibration(load_plan(plan, RecalPlan), resolve(out))
    typer.echo(f"report: {path / 'report.md'}")


@app.command()
def seeds(plan: Path, frozen: Path, seed: list[int] = [7, 8, 9, 10, 11], out: Path = RUNS) -> None:  # noqa: B006
    """Retrain the CNN per seed and score it on validation only (drift study)."""
    _logging()
    f = Frozen.model_validate_json(resolve(frozen).read_text())
    path = seed_study(load_plan(plan, ValidationPlan), f, seed, resolve(out))
    typer.echo(f"seeds: {path / 'seeds.json'}")


@app.command("compare-scores")
def compare(run_a: Path, run_b: Path) -> None:
    """Compare two Phase 2 runs of the same config (e.g. Mac vs Linux): score and threshold differences."""
    ta = json.loads((run_a / "run.json").read_text())["threshold"]["value"]
    tb = json.loads((run_b / "run.json").read_text())["threshold"]["value"]
    result = compare_scores(run_a / "test_scores.parquet", run_b / "test_scores.parquet", ta, tb)
    typer.echo(result.model_dump_json(indent=2))
