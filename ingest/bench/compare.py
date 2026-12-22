# /// script
# requires-python = ">=3.12"
# dependencies = ["polars==1.*", "pandas==2.*", "pyarrow>=17"]
# ///
"""Rust vs Python ingest benchmark.

Runs `hai-cli ingest`, the polars baseline and the pandas baseline on the same
file, several times each, and prints a markdown table of wall time, rows/s
and peak RSS. Each run is a fresh process; peak RSS comes from `os.wait4`,
so it works the same on macOS and Linux. The implementations take turns, so
other load on the machine falls on all of them alike.

Usage (from the repo root, after `cargo build --release` in ingest/):
  uv run ingest/bench/compare.py data/raw/hai/hai-21.03/train3.csv.gz --runs 5
"""

from __future__ import annotations

import argparse
import gzip
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CLI = REPO / "ingest" / "target" / "release" / "hai-cli"
BASELINE = REPO / "ingest" / "bench" / "python" / "baseline.py"


def count_rows(path: Path) -> int:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rb") as f:
        return sum(1 for _ in f) - 1


def measure(cmd: list[str]) -> tuple[float, float]:
    """Run cmd once; return (wall seconds, peak RSS in MiB)."""
    start = time.perf_counter()
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    _, status, usage = os.wait4(proc.pid, 0)
    wall = time.perf_counter() - start
    stderr = proc.stderr.read().decode() if proc.stderr else ""
    if os.waitstatus_to_exitcode(status) != 0:
        sys.exit(f"command failed: {' '.join(cmd)}\n{stderr}")
    # ru_maxrss is bytes on macOS and KiB on Linux.
    scale = 1 if platform.system() == "Darwin" else 1024
    return wall, usage.ru_maxrss * scale / 2**20


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("input", type=Path)
    ap.add_argument("--runs", type=int, default=5)
    args = ap.parse_args()
    if not CLI.exists():
        sys.exit(f"{CLI} not found: run `cargo build --release` in ingest/ first")
    # This script's own environment has the baseline's dependencies (see the
    # header), so the baselines run on it directly and uv start-up is not timed.
    python = sys.executable

    rows = count_rows(args.input)
    with tempfile.TemporaryDirectory() as tmp:
        commands = {
            "Rust (hai-cli)": [
                str(CLI),
                "ingest",
                "--input",
                str(args.input),
                "--out",
                f"{tmp}/rust",
                "--dataset-version",
                "bench",
            ],
            "Python (polars)": [python, str(BASELINE), "polars", str(args.input), f"{tmp}/polars"],
            "Python (pandas)": [python, str(BASELINE), "pandas", str(args.input), f"{tmp}/pandas"],
        }
        print(
            f"Input: `{args.input.name}`, {rows} rows, {args.input.stat().st_size / 2**20:.1f} MiB on disk. "
            f"{args.runs} runs each.\n"
        )
        print(
            f"Machine: {platform.platform()}, {platform.machine()}, {os.cpu_count()} logical CPUs, Python {platform.python_version()}\n"
        )
        load_before = os.getloadavg()[0]
        results: dict[str, list[tuple[float, float]]] = {name: [] for name in commands}
        for _ in range(args.runs):
            for name, cmd in commands.items():
                results[name].append(measure(cmd))
        print(
            f"1-minute load average: {load_before:.1f} before, {os.getloadavg()[0]:.1f} after (includes this benchmark)\n"
        )
        print("| Implementation | Median wall (s) | Max wall (s) | Rows/s (median) | Peak RSS (MiB) |")
        print("|---|---:|---:|---:|---:|")
        for name, runs in results.items():
            walls = [w for w, _ in runs]
            med = statistics.median(walls)
            rss = max(r for _, r in runs)
            print(f"| {name} | {med:.2f} | {max(walls):.2f} | {rows / med:,.0f} | {rss:.0f} |")


if __name__ == "__main__":
    main()
