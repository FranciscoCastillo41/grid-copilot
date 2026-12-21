"""ADR 0013: the layered (defence-in-depth) detector's validation run on HAI 21.03.

Same piles and choice rule as ADR 0009. Fit every layer on train data, score validation, choose the vote
and each new layer's line there, write `frozen_params.json`, and only then read held-out labels once and
apply the ADR 0007 champion rule against the committed PCA champion, which is copied verbatim and never
re-chosen. `run_against_reference` is that flow for any candidate (ADR 0016's graph detector uses it too).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from pydantic import Field

from grid_evals import calibrate as cal
from grid_evals.events import Track
from grid_evals.fusion import TRIPWIRE
from grid_evals.pipeline import (
    Fitted,
    champion,
    compare_to_reference,
    fit_all,
    git_state,
    read_labels,
    record_detectors,
    score_splits,
    stamp,
    summarise_all,
)
from grid_evals.plan import Frozen, ValidationPlan, resolve
from grid_evals.report import render_markdown

log = logging.getLogger(__name__)

LAYERED = "layered"
LAYERED_GATED = "layered_gated"


class ReferencePlan(ValidationPlan):
    """A candidate chosen on validation, then compared once on held-out with the committed PCA champion."""

    reference_frozen: Path = Field(
        description="Frozen file whose champion (PCA) is the reference, copied as is"
    )
    protocol: str = "ADR 0013"
    heldout_label: str = Field(default="heldout", description="Pile name; ADR 0015 marks a second look")


class LayeredPlan(ReferencePlan):
    layers: list[str] = Field(min_length=2, description="Detectors that vote; each must be in `detectors`")
    diagnostics: list[str] = Field(default_factory=list, description="Layers also calibrated alone")
    gated: bool = Field(
        default=False,
        description="ADR 0015: also calibrate the gated vote; the better one on validation is declared",
    )


def reference_choice(path: Path) -> cal.Choice:
    """The committed champion, verbatim. Must be PCA: the ADR 0013 comparison is against it."""
    ref = Frozen.model_validate_json(resolve(path).read_text())
    if ref.champion != TRIPWIRE:
        raise ValueError(f"{path}: champion is {ref.champion}, expected {TRIPWIRE}")
    return ref.choices[TRIPWIRE]


# (validation tracks, fitted) -> (choices other than the PCA reference, the declared candidate's name)
Choose = Callable[[list[Track], Fitted], tuple[dict[str, cal.Choice], str]]
# (fitted, choices, validation tracks, held-out tracks) -> extra report sections
Extra = Callable[[Fitted, dict[str, cal.Choice], list[Track], list[Track]], dict[str, object]]


def run_against_reference(
    plan: ReferencePlan,
    out_root: Path,
    choose: Choose,
    kind: str,
    extra: Extra | None = None,
    started: datetime | None = None,
) -> Path:
    """Fit on train data, choose on validation, write `frozen_params.json`, and only then read held-out labels
    once and apply the ADR 0007 champion rule against the committed PCA champion, copied verbatim."""
    started = started or datetime.now(UTC)
    run_id = stamp(plan.name, started)
    out = out_root / run_id
    out.mkdir(parents=True, exist_ok=False)
    git_sha, dirty = git_state()
    reference = reference_choice(plan.reference_frozen)

    # 1. Train data only.
    fitted = fit_all(plan.detectors, plan.data_root, plan.dataset_version)
    # 2. Validation pile (the quiz): score, then labels.
    val = read_labels(
        plan.data_root,
        plan.dataset_version,
        score_splits(fitted, plan.data_root, plan.dataset_version, plan.validation_splits),
    )
    # 3. Every choice on validation. The PCA reference is not re-chosen.
    chosen, declared = choose(val, fitted)
    choices: dict[str, cal.Choice] = {TRIPWIRE: reference, **chosen}
    frozen = Frozen(
        protocol=plan.protocol,
        source_run_id=run_id,
        git_sha=git_sha,
        dataset_version=plan.dataset_version,
        validation_splits=plan.validation_splits,
        choices=choices,
        best_fusion=declared,
    )
    (out / "frozen_params.json").write_text(frozen.model_dump_json(indent=2) + "\n")
    params_sha = frozen.params_sha256()
    log.info("parameters frozen: sha256=%s", params_sha)
    val_summary = summarise_all(choices, val, fitted, plan.bootstrap_resamples)
    val_paired = compare_to_reference(choices, val, fitted, plan.bootstrap_resamples)

    # 4. Only now: held-out pile, scored and labelled once; ADR 0007 champion rule.
    held = read_labels(
        plan.data_root,
        plan.dataset_version,
        score_splits(fitted, plan.data_root, plan.dataset_version, plan.heldout_splits),
    )
    held_summary = summarise_all(choices, held, fitted, plan.bootstrap_resamples)
    held_paired = compare_to_reference(choices, held, fitted, plan.bootstrap_resamples)
    champ, reason = champion(held_summary, declared)
    frozen = frozen.model_copy(update={"champion": champ, "champion_reason": reason})
    (out / "frozen.json").write_text(frozen.model_dump_json(indent=2) + "\n")

    report = {
        "run_id": run_id,
        "kind": kind,
        "protocol": plan.protocol,
        "started_at": started.isoformat(),
        "git_sha": git_sha,
        "git_dirty": dirty,
        "dataset_version": plan.dataset_version,
        "plan": plan.model_dump(mode="json"),
        "params_sha256": params_sha,
        "anchors": fitted.anchors.model_dump(),
        "piles": {
            "validation": {k: v.model_dump() for k, v in val_summary.items()},
            plan.heldout_label: {k: v.model_dump() for k, v in held_summary.items()},
        },
        "comparisons": {"validation": val_paired, plan.heldout_label: held_paired},
        "declared_vote": declared,
        "champion": champ,
        "champion_reason": reason,
        **(extra(fitted, choices, val, held) if extra else {}),
        "detectors": record_detectors(fitted, git_sha, dirty),
    }
    (out / "report.json").write_text(json.dumps(report, indent=2, default=str) + "\n")
    (out / "report.md").write_text(render_markdown(report, choices))
    return out


def run_layered_validation(plan: LayeredPlan, out_root: Path, started: datetime | None = None) -> Path:
    missing = [d for d in [TRIPWIRE, *plan.layers, *plan.diagnostics] if d not in plan.detectors]
    if missing:
        raise ValueError(f"layers {missing} have no detector config")

    def choose(val: list[Track], fitted: Fitted) -> tuple[dict[str, cal.Choice], str]:
        choices: dict[str, cal.Choice] = {}
        for d in plan.diagnostics:
            choices[d] = cal.calibrate_single(d, val, fitted.tail, fitted.anchors, plan.grid)
            log.info("chose %s", choices[d].rule)
        choices[LAYERED] = cal.calibrate_layered(plan.layers, val, fitted.tail, fitted.anchors, plan.grid)
        log.info("chose %s", choices[LAYERED].rule)
        if plan.gated:
            choices[LAYERED_GATED] = cal.calibrate_layered(
                plan.layers, val, fitted.tail, fitted.anchors, plan.grid, gated=True, name=LAYERED_GATED
            )
            log.info("chose %s", choices[LAYERED_GATED].rule)
        declared = cal.best_fusion([choices[n] for n in (LAYERED, LAYERED_GATED) if n in choices]).name
        log.info("declared vote (better on validation): %s", declared)
        return choices, declared

    return run_against_reference(plan, out_root, choose, "validation (layered)", started=started)
