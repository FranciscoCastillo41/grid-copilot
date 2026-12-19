"""`grid-model train <config.yaml>` and `grid-model report <artifacts dir>`."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import typer

from grid_model.config import load_config
from grid_model.train import run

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
