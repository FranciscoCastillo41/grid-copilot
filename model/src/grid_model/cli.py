"""The `grid-model` CLI: `train`, `report` and `export-pca` (the alert service's PCA artifact)."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Annotated

import typer

from grid_model import export
from grid_model.config import load_config
from grid_model.data import load_split
from grid_model.train import fit_pipeline, run

app = typer.Typer(no_args_is_help=True)

_COLUMNS = [
    ("event_recall", "event recall", "{:.2f}"),
    ("events_detected", "caught", "{}"),
    ("false_alarms_per_day", "false alarms/day", "{:.2f}"),
    ("median_seconds_to_detect", "median TTD s", "{:.0f}"),
    ("point_f1", "point F1", "{:.3f}"),
    ("auroc", "AUROC", "{:.3f}"),
    ("auprc", "AUPRC", "{:.3f}"),
]


@app.command()
def train(config: Path, artifacts: Path = Path("artifacts/runs")) -> None:
    """Fit one detector, freeze its threshold on validation, score the test splits."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    result = run(load_config(config), artifacts)
    typer.echo(f"{result.run_id}: {json.dumps(result.metrics.to_json())}")


@app.command()
def report(artifacts: Path = Path("artifacts/runs")) -> None:
    """Markdown table of every run's provisional metrics."""
    header = ["run", *[c[1] for c in _COLUMNS]]
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    for metrics_file in sorted(artifacts.glob("*/metrics.json")):
        m = json.loads(metrics_file.read_text())
        cells = ["n/a" if m[key] is None else fmt.format(m[key]) for key, _, fmt in _COLUMNS]
        cells[1] = f"{m['events_detected']}/{m['events']}"
        lines.append("| " + " | ".join([metrics_file.parent.name, *cells]) + " |")
    typer.echo("\n".join(lines))


@app.command("export-pca")
def export_pca(
    config: Path,
    out: Annotated[Path, typer.Option(help="Where to write the pca_scorer.v1 artifact (JSON)")],
    frozen: Annotated[Path | None, typer.Option(help="Phase 3 frozen params; needed for --reference")] = None,
    reference: Annotated[
        str | None, typer.Option(help="Also score this split for `alerts parity` (no labels read)")
    ] = None,
    alerts_config: Annotated[
        Path | None, typer.Option(help="Also write an alert-service config that pins this artifact")
    ] = None,
) -> None:
    """Fit PCA exactly as Phase 3 did (train splits only) and export it for the alert service."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    if reference is not None and frozen is None:
        raise typer.BadParameter("--reference needs --frozen for the alarm line")
    if alerts_config is not None and reference is None:
        raise typer.BadParameter("--alerts-config needs --reference (the split it replays)")
    run_config = load_config(config)
    if reference is not None and reference not in run_config.data.test_splits:
        raise typer.BadParameter(f"--reference {reference} is not one of {run_config.data.test_splits}")
    k = None if frozen is None else export.frozen_pca_k(frozen)  # fail before the fit, not after it
    pipeline = fit_pipeline(run_config)
    sha = export.write(export.from_pipeline(pipeline, frozen), out)
    typer.echo(f"artifact {out} sha256 {sha} anchor {pipeline.threshold!r}")
    if reference is None or frozen is None or k is None:
        return
    split = load_split(pipeline.config.data.root, reference, pipeline.config.dataset_version, labels=False)
    pipeline.check_tags(split)
    line = k * pipeline.threshold
    ref_path = out.with_name(f"{out.stem}.{reference}_reference.csv")
    export.write_reference(export.reference_rows(pipeline, split.segments, line), ref_path)
    typer.echo(f"reference {ref_path} line {line!r}")
    if alerts_config is not None:
        split_dir = pipeline.config.data.root / reference
        config_json = export.alerts_config(pipeline.config.dataset_version, out, sha, frozen, split_dir)
        alerts_config.parent.mkdir(parents=True, exist_ok=True)
        alerts_config.write_text(json.dumps(config_json, indent=1) + "\n")
        typer.echo(f"alerts config {alerts_config}")
