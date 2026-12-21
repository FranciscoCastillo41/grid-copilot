"""ADR 0023: the LSTM autoencoder challenger's run on HAI 21.03, and what a looser scoring makes of it.

Same flow as ADR 0013 (`run_against_reference`): every version's line is chosen on validation by the ADR 0009
rule, the best version there is declared the challenger, everything is frozen, and only then is held-out read.
The looser scoring is reported beside it and never selected on.
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

import numpy as np
from pydantic import BaseModel, Field

from grid_evals import calibrate as cal
from grid_evals.etapr import ranges
from grid_evals.events import Track, attack_mask, false_alarms_per_day, track_events
from grid_evals.fusion import TRIPWIRE, above, held
from grid_evals.layered import ReferencePlan, run_against_reference
from grid_evals.pipeline import Fitted

log = logging.getLogger(__name__)


class LooseScoring(BaseModel):
    """ADR 0023 item 5: a low alarm line, and alarms count until the scored window has left the attack."""

    quantile: float = Field(
        gt=0.0, lt=1.0, description="Line = this quantile of attack-free validation scores"
    )
    window_s: int = Field(ge=1, description="Seconds of data in one window")
    smooth_s: int = Field(ge=1, description="Seconds of scores averaged into one (each detector's scoring)")


class ChallengerPlan(ReferencePlan):
    challengers: list[str] = Field(
        min_length=1, description="Versions to calibrate; the best one is declared"
    )
    loose: LooseScoring


class LooseResult(BaseModel):
    line: float
    events: int
    caught: int
    median_delay_s: float | None
    already_on: (
        int  # of the caught, attacks that began with the alarm already on: a delay of 0 earned by nothing
    )
    false_alarms_per_day: float  # strict: alarms overlapping no attack second
    normal_time_in_alarm: float  # share of attack-free seconds; exposes one endless alarm that counts as none


def loose_line(val: list[Track], detector: str, loose: LooseScoring) -> float:
    """Quantile of the score over validation seconds whose data, smoothing included, is attack-free."""
    reach = loose.window_s + loose.smooth_s - 2
    clean = [t.scores[detector][~held(attack_mask(t), reach)] for t in val]
    return float(np.nanquantile(np.concatenate(clean), loose.quantile))


def loose_result(tracks: list[Track], detector: str, line: float, loose: LooseScoring) -> LooseResult:
    delays: list[int | None] = []
    already_on = 0
    strict = []
    for t in tracks:
        mask = above(t.scores[detector], line)
        strict.append(track_events(t, mask))
        for first, last in ranges(attack_mask(t)).tolist():
            hits = np.flatnonzero(mask[first : last + loose.window_s])
            delays.append(int(hits[0]) if hits.size else None)
            already_on += bool(first > 0 and mask[first - 1] and mask[first])
    caught = [d for d in delays if d is not None]
    return LooseResult(
        line=line,
        events=len(delays),
        caught=len(caught),
        median_delay_s=float(np.median(caught)) if caught else None,
        already_on=already_on,
        false_alarms_per_day=false_alarms_per_day(strict),
        normal_time_in_alarm=sum(e.alarm_seconds_on_normal for e in strict)
        / sum(e.normal_seconds for e in strict),
    )


def run_challenger_validation(plan: ChallengerPlan, out_root: Path, started: datetime | None = None) -> Path:
    missing = [d for d in (TRIPWIRE, *plan.challengers) if d not in plan.detectors]
    if missing:
        raise ValueError(f"{missing} have no detector config")

    def choose(val: list[Track], fitted: Fitted) -> tuple[dict[str, cal.Choice], str]:
        choices = {
            d: cal.calibrate_single(d, val, fitted.tail, fitted.anchors, plan.grid) for d in plan.challengers
        }
        declared = cal.best_fusion(list(choices.values())).name
        log.info("declared challenger (best on validation): %s", choices[declared].rule)
        return choices, declared

    def extra(
        fitted: Fitted, choices: dict[str, cal.Choice], val: list[Track], held_out: list[Track]
    ) -> dict[str, object]:
        lines = {d: loose_line(val, d, plan.loose) for d in choices}
        return {
            "loose_scoring": {
                **plan.loose.model_dump(),
                "piles": {
                    pile: {d: loose_result(tracks, d, lines[d], plan.loose).model_dump() for d in choices}
                    for pile, tracks in (("validation", val), (plan.heldout_label, held_out))
                },
            }
        }

    return run_against_reference(plan, out_root, choose, "validation (challenger)", extra, started)
