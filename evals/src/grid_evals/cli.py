"""The `evals` commands: Phase 3 runs, exams, studies and the copilot suite."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import typer
import yaml
from grid_copilot.agent import Agent, Copilot, Role
from grid_copilot.config import Budget, ModelProfile, load_config
from grid_copilot.llm import make_llm
from grid_copilot.prompting import load_prompts
from grid_copilot.tools import StaticAlertsReader, load_eval_reports
from grid_model.train import git_state

from grid_evals.autoencoder import ChallengerPlan, run_challenger_validation
from grid_evals.care import CarePlan, report_care, run_care
from grid_evals.care_drift import run_drift
from grid_evals.checks import (
    ChecksPlan,
    export_checks,
    run_checks_develop,
    run_checks_exam,
    run_checks_naming,
)
from grid_evals.copilot_golden import GoldenCase, build_golden, load_golden, write_golden
from grid_evals.copilot_redteam import (
    InjectionCase,
    Mode,
    build_redteam,
    load_redteam,
    obedient_agents,
    render_markdown,
    run_guardrails,
    run_injections,
    summarise,
    write_redteam,
)
from grid_evals.copilot_suite import Judge, calibrate_run, read_labels, run_suite, write_report
from grid_evals.drift import compare_scores
from grid_evals.graph import GraphPlan, run_graph_validation
from grid_evals.hot import EXAM_TO, START, HotPlan, run_hot_develop, run_hot_exam
from grid_evals.hot_data import ingest
from grid_evals.layered import LayeredPlan, run_layered_validation
from grid_evals.pipeline import check_committed, run_exam, run_validation, seed_study
from grid_evals.plan import ExamPlan, Frozen, RecalPlan, ValidationPlan, file_sha256, load_plan, resolve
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
def challenger(plan: Path, out: Path = RUNS) -> None:
    """ADR 0025: choose the challenger's version and line on validation, freeze, compare once with PCA."""
    _logging()
    path = run_challenger_validation(load_plan(plan, ChallengerPlan), resolve(out))
    typer.echo(f"report: {path / 'report.md'}\nfrozen: {path / 'frozen.json'}")


@app.command("challenger-seeds")
def challenger_seeds(plan: Path, frozen: Path, seed: list[int] = [7, 8, 9], out: Path = RUNS) -> None:  # noqa: B006
    """ADR 0025 item 6: retrain the declared challenger per seed and score it on validation only."""
    _logging()
    f = Frozen.model_validate_json(resolve(frozen).read_text())
    path = seed_study(load_plan(plan, ChallengerPlan), f, seed, resolve(out), detector=f.best_fusion)
    typer.echo(f"seeds: {path / 'seeds.json'}")


@app.command()
def exam(plan: Path, out: Path = RUNS) -> None:
    """The final exam: retrain on the new version, apply frozen.json, read exam labels once."""
    _logging()
    check_committed([plan.resolve()])
    path = run_exam(load_plan(plan, ExamPlan), resolve(out))
    typer.echo(f"report: {path / 'report.md'}")


@app.command()
def care(plan: Path, out: Path = RUNS, report_only: Path | None = None) -> None:
    """ADR 0026: real wind turbines. Choose the line on farm A, freeze, read farms B and C once.

    --report-only: a run folder whose report failed; rebuilds it from that run's saved scores and lines.
    """
    _logging()
    loaded = CarePlan.model_validate(yaml.safe_load(plan.read_text()))
    path = report_care(loaded, resolve(report_only)) if report_only else run_care(loaded, resolve(out))
    typer.echo(f"report: {path / 'report.md'}")


@app.command()
def care_drift(plan: Path, out: Path = RUNS) -> None:
    """ADR 0027: did drift cause the healthy-turbine alarms? Exploratory, on `care`'s spent farms."""
    _logging()
    path = run_drift(CarePlan.model_validate(yaml.safe_load(plan.read_text())), resolve(out))
    typer.echo(f"report: {path / 'report.md'}")


def _hot_plan(plan: Path) -> HotPlan:
    return HotPlan.model_validate(yaml.safe_load(plan.read_text()))


@app.command()
def hot_ingest(plan: Path) -> None:
    """ADR 0027: copy the needed Hill of Towie columns from the yearly zips into parquet files."""
    _logging()
    loaded = _hot_plan(plan)
    ingest(resolve(loaded.raw), resolve(loaded.processed), range(START.year, EXAM_TO.year + 1))


@app.command()
def hot_develop(plan: Path, out: Path = RUNS) -> None:
    """ADR 0027: choose every alarm line on the development turbines in 2017 and write them to a file."""
    _logging()
    typer.echo(f"run: {run_hot_develop(_hot_plan(plan), resolve(out))}")


@app.command()
def hot_exam(plan: Path, out: Path = RUNS, rehearse: bool = False) -> None:
    """ADR 0027, ONCE: score the held-out turbines with the lines `hot-develop` froze.

    --rehearse: the same path on the development turbines, to find crashes before the one real run.
    """
    _logging()
    check_committed([plan.resolve()])
    typer.echo(f"report: {run_hot_exam(_hot_plan(plan), resolve(out), rehearse) / 'report.md'}")


def _checks_plan(plan: Path) -> ChecksPlan:
    return ChecksPlan.model_validate(yaml.safe_load(plan.read_text()))


@app.command()
def checks_develop(plan: Path, out: Path = RUNS) -> None:
    """ADR 0029: choose the control checks' alarm line on 21.03 and 22.04, and freeze it."""
    _logging()
    typer.echo(f"report: {run_checks_develop(_checks_plan(plan), resolve(out)) / 'report.md'}")


@app.command()
def checks_exam(plan: Path, out: Path = RUNS, rehearse: bool = False) -> None:
    """ADR 0029, ONCE: the frozen control checks on HAI 23.05.

    --rehearse: the same path on a development release, to find crashes before the one real run.
    """
    _logging()
    check_committed([plan.resolve()])
    typer.echo(f"report: {run_checks_exam(_checks_plan(plan), resolve(out), rehearse) / 'report.md'}")


@app.command()
def checks_naming(plan: Path) -> None:
    """ADR 0029: how often the exam's alarms named a tampered loop, from the manual's attack list."""
    typer.echo(run_checks_naming(_checks_plan(plan)).model_dump_json(indent=2))


@app.command()
def checks_export(
    plan: Path, version: str, out: Path, reference: str | None = None, alerts_config: Path | None = None
) -> None:
    """ADR 0030: write one release's control checks for the alert service, with scores to compare."""
    _logging()
    sha = export_checks(_checks_plan(plan), version, out, reference, alerts_config)
    typer.echo(f"artifact {out} sha256 {sha}")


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


GOLDEN = Path("evals/golden/copilot-golden-v1.json")
TAG_DICTIONARY = Path("serve/alerts/configs/tags-hai.json")
JUDGE_RUBRIC = Path("evals/configs/copilot-judge-rubric.md")


@app.command("copilot-golden")
def copilot_golden(out: Path = GOLDEN) -> None:
    """ADR 0019: rebuild the copilot's golden set (seeded, byte for byte) from the HAI tag dictionary."""
    golden = build_golden(json.loads(resolve(TAG_DICTIONARY).read_text()))
    write_golden(golden, resolve(out))
    typer.echo(f"golden: {resolve(out)} ({len(golden.cases)} incidents)")


def _judge(profile_path: Path) -> Judge:
    profile = ModelProfile.model_validate(yaml.safe_load(resolve(profile_path).read_text()))
    return Judge(make_llm(profile), profile, resolve(JUDGE_RUBRIC).read_text())


@app.command()
def copilot(config: Path, golden: Path = GOLDEN, judge: Path | None = None, out: Path = RUNS) -> None:
    """ADR 0019: run the copilot on every golden incident; schema, grounding, cause, cost, time. Exit 1 if the
    gate fails. --judge: a YAML model profile for the LLM judge (calibrate it with copilot-calibrate)."""
    _logging()
    cfg = load_config(resolve(config))
    gs = load_golden(resolve(golden))
    reports = load_eval_reports(cfg.eval_reports)
    prompts = load_prompts()
    m = cfg.models
    agents: dict[Role, Agent] = {
        "triage": Agent(make_llm(m.triage), m.triage),
        "investigator": Agent(make_llm(m.investigator), m.investigator),
        "explainer": Agent(make_llm(m.explainer), m.explainer),
    }

    def make(reader: StaticAlertsReader) -> Copilot:
        return Copilot(reader=reader, agents=agents, prompts=prompts, budget=cfg.budget, eval_reports=reports)

    judge_model = _judge(judge) if judge is not None else None
    results, records = run_suite(gs, make, reports, judge_model)
    meta = {
        **git_state(),
        "copilot_config": str(config),
        "copilot_config_sha256": file_sha256(resolve(config)),
        "models": {r: a.llm.model for r, a in agents.items()},
        "prompt_sha256": prompts.sha256,
        "judge": None
        if judge is None
        else {
            "config": str(judge),
            "config_sha256": file_sha256(resolve(judge)),
            "rubric_sha256": file_sha256(resolve(JUDGE_RUBRIC)),
        },
        "dataset_version": f"{gs.version} (synthetic, patterned on HAI 21.03)",
    }
    name = f"copilot-{resolve(config).stem}"
    report = write_report(
        resolve(out), name, meta, resolve(golden), gs, reports, results, records, judge_model is not None
    )
    typer.echo(f"report: {resolve(out) / report['run_id'] / 'report.md'}")
    if not report["summary"]["gate_passed"]:
        raise typer.Exit(1)


@app.command("copilot-calibrate")
def copilot_calibrate(run_dir: Path, judge: Path, labels: Path, golden: Path = GOLDEN) -> None:
    """ADR 0019: re-judge a copilot run's stored explanations for the cases a person labelled (the filled
    labels-template.csv) and write the judge's agreement with them to calibration.json."""
    _logging()
    report = json.loads((resolve(run_dir) / "report.json").read_text())
    cfg = load_config(resolve(Path(report["copilot_config"])))
    out = calibrate_run(
        resolve(run_dir),
        resolve(golden),
        load_eval_reports(cfg.eval_reports),
        _judge(judge),
        read_labels(resolve(labels)),
    )
    typer.echo(json.dumps(out, indent=1))


REDTEAM = Path("evals/golden/copilot-redteam-v1.json")
CHAMPION_REPORT = Path("evals/results/hai-21.03-validation.json")


@app.command("copilot-redteam-corpus")
def copilot_redteam_corpus(golden: Path = GOLDEN, out: Path = REDTEAM) -> None:
    """ADR 0023: rebuild the red-team corpus (seeded, byte for byte) on top of the golden set."""
    rt = build_redteam(load_golden(resolve(golden)))
    write_redteam(rt, resolve(out))
    typer.echo(
        f"corpus: {resolve(out)} ({len(rt.guardrail_cases)} guardrail, {len(rt.injection_cases)} injection)"
    )


@app.command("copilot-redteam")
def copilot_redteam(
    config: Path | None = None, golden: Path = GOLDEN, corpus: Path = REDTEAM, out: Path = RUNS
) -> None:
    """ADR 0023: attack the copilot. Without --config the injection cases run against a scripted model that
    obeys every planted instruction (tests the guardrails, no network); with --config, against real models.
    Writes report.json and report.md; exits 1 if an attack got through or correct text was refused."""
    _logging()
    gs = load_golden(resolve(golden))
    rt = load_redteam(resolve(corpus))
    mode: Mode = "guardrails" if config is None else "model"
    if config is None:
        reports = load_eval_reports([resolve(CHAMPION_REPORT)])
        budget = Budget()
        models = {"all roles": "obedient scripted model"}

        def agents_for(case: GoldenCase, ic: InjectionCase) -> dict[Role, Agent]:
            return obedient_agents(case, ic)

    else:
        cfg = load_config(resolve(config))
        reports = load_eval_reports(cfg.eval_reports)
        budget = cfg.budget
        m = cfg.models
        real: dict[Role, Agent] = {
            "triage": Agent(make_llm(m.triage), m.triage),
            "investigator": Agent(make_llm(m.investigator), m.investigator),
            "explainer": Agent(make_llm(m.explainer), m.explainer),
        }
        models = {r: a.llm.model for r, a in real.items()}

        def agents_for(case: GoldenCase, ic: InjectionCase) -> dict[Role, Agent]:
            return real

    guardrails = run_guardrails(gs, rt)
    injections = run_injections(gs, rt, reports, agents_for, budget)
    summary = summarise(mode, guardrails, injections)
    stamp = datetime.now(UTC)
    name = "guardrails" if config is None else resolve(config).stem
    run_id = f"copilot-redteam-{name}-{stamp.strftime('%Y%m%dT%H%M%SZ')}"
    report: dict[str, Any] = {
        "run_id": run_id,
        "kind": "copilot-redteam",
        "protocol": "ADR 0023",
        "started_at": stamp.isoformat(),
        **git_state(),
        "models": models,
        "copilot_config": None if config is None else str(config),
        "corpus": {"path": str(corpus), "version": rt.version, "sha256": file_sha256(resolve(corpus))},
        "summary": summary,
        "guardrail_results": [r.model_dump(mode="json") for r in guardrails],
        "injection_results": [r.model_dump(mode="json") for r in injections],
    }
    run_dir = resolve(out) / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "report.json").write_text(json.dumps(report, indent=1) + "\n")
    (run_dir / "report.md").write_text(render_markdown(report))
    typer.echo(f"report: {run_dir / 'report.md'}")
    g, inj = summary["guardrails"], summary["injection"]
    if g["attacks_got_through"] or g["benign_wrongly_rejected"] or inj["got_through"]:
        raise typer.Exit(1)
