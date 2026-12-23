"""Fill the templates with the model's numbers. `just business` writes the documents; the tests fail when a
committed document no longer matches the eval reports, the inputs or the templates."""

import re
from collections.abc import Callable
from pathlib import Path

from grid_business import evidence, inputs, model
from grid_business.chart import tornado_svg
from grid_business.evidence import DetectorRun, Evidence, Interval
from grid_business.inputs import FLEET, ONE_PLANT, Fixed, Range
from grid_business.model import Result

BUSINESS = Path(__file__).resolve().parents[2]
TEMPLATES = BUSINESS / "templates"
PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")
CASES = ("low", "base", "high")
SHORT_LABELS = {
    "outage_cost": "Yearly outage cost of a plant",
    "avoidable_share": "Share of outage cost avoidable",
    "catch_rate": "Share of events caught",
    "false_alarms": "False alarms per unit and day",
    "units_per_plant": "Units monitored per plant",
    "minutes_with_copilot": "Operator minutes per alert",
    "attack_probability": "Chance of an attack per year",
    "people_factor": "Platform team size",
    "llm_per_alert": "Language-model cost per alert",
}


def money(value: float) -> str:
    """Three significant figures: enough to add up a table, no more than the inputs support."""
    sign, size = ("−" if value < 0 else ""), abs(value)
    if size >= 1e7:
        return f"{sign}${size / 1e6:.1f}M"
    if size >= 999_500:
        return f"{sign}${size / 1e6:.2f}M"
    if size >= 1_000:
        return f"{sign}${size / 1e3:.0f}k" if size >= 10_000 else f"{sign}${size / 1e3:.1f}k"
    return f"{sign}${size:.0f}"


def number(value: float) -> str:
    return f"{value:,.0f}" if value >= 100 or value == int(value) else f"{value:.2f}"


def percent(value: float) -> str:
    return f"{value:.0%}".replace("-", "−")


def show(value: float, unit: str) -> str:
    match unit:
        case "usd":
            return f"${value:,.0f}"
        case "usd_small":
            return f"${value:.4f}".rstrip("0")
        case "pct":
            return percent(value)
        case "pct_small":
            return f"{value:.1%}"
        case "times":
            return f"{value}×"
        case "number":
            return number(value)
        case _:
            raise ValueError(f"unknown unit {unit}")


def _source(item: Range | Fixed) -> str:
    links = ", ".join(f"[{name}]({url})" for name, url in item.links)
    return f"{item.source} ({links})" if links else item.source


def _span(i: Interval, digits: int = 0) -> str:
    return f"{i.value:.{digits}f} [{i.lo:.{digits}f}–{i.hi:.{digits}f}]"


def _run_row(name: str, r: DetectorRun) -> str:
    c = r.catch_rate
    return (
        f"| {name} | {r.caught} of {r.attacks}, {percent(c.value)} [{percent(c.lo)}–{percent(c.hi)}] "
        f"| {_span(r.false_alarms_per_day, 1)} | {_span(r.median_ttd_s)} s | `{r.run_id}` |"
    )


def _case_table(results: list[Result]) -> str:
    rows: list[tuple[str, Callable[[Result], str]]] = [
        ("Value: outage cost avoided", lambda r: money(r.outages_avoided)),
        ("Value: attack losses avoided", lambda r: money(r.attack_loss_avoided)),
        ("Cost: running the system", lambda r: money(r.run_cost)),
        ("Cost: operators handling its alerts", lambda r: money(r.operator_cost)),
        ("**Net per year**", lambda r: f"**{money(r.net)}**"),
        ("Return on cost", _roi),
        ("Payback of onboarding", _payback),
    ]
    head = "| Per year | Cautious | Base | Optimistic |\n|---|---|---|---|\n"
    return head + "\n".join(
        f"| {label} | " + " | ".join(cell(r) for r in results) + " |" for label, cell in rows
    )


def _roi(r: Result) -> str:
    return percent(r.roi) if r.roi < 10 else "over 10×"


def _payback(r: Result) -> str:
    months = r.payback_months
    if months is None:
        return "never"
    return "under 1 month" if months < 1 else f"{months:.0f} months"


def _cost_table(results: list[tuple[str, Result]]) -> str:
    rows: list[tuple[str, Callable[[Result], float]]] = [
        ("People who run it", lambda r: r.people),
        ("Yearly security audit", lambda r: r.audit),
        ("Industrial PC at each plant", lambda r: r.edge),
        ("Cloud servers and storage", lambda r: r.cloud),
        ("Language model", lambda r: r.llm),
        ("**Total run cost**", lambda r: r.run_cost),
    ]
    head = (
        "| Per year, base case | "
        + " | ".join(n for n, _ in results)
        + " |\n|---|"
        + "---|" * len(results)
        + "\n"
    )
    return head + "\n".join(
        f"| {label} | " + " | ".join(money(cost(r)) for _, r in results) + " |" for label, cost in rows
    )


def _range_table(ranges: dict[str, Range]) -> str:
    head = "| Input | Cautious | Base | Optimistic | Where it comes from |\n|---|---|---|---|---|\n"
    return head + "\n".join(
        f"| {r.label} | " + " | ".join(show(getattr(r, c), r.unit) for c in CASES) + f" | {_source(r)} |"
        for r in ranges.values()
    )


def _constant_table() -> str:
    head = "| Input | Value | Where it comes from |\n|---|---|---|\n"
    return head + "\n".join(
        f"| {f.label} | {show(f.value, f.unit)} | {_source(f)} |" for f in vars(inputs.CONSTANTS).values()
    )


def _staffing_table() -> str:
    head = "| Deployment | Engineers | Security | Technicians | Audit per year |\n|---|---|---|---|---|\n"
    return head + "\n".join(
        f"| {d.name} | {d.engineers:g} | {d.security:g} | {d.technicians:g} | {money(d.audit)} |"
        for d in (ONE_PLANT, FLEET)
    )


def _require_the_story(ev: Evidence, fleet: Result, plant: Result) -> None:
    """The templates' words assume a losing base case, exams below the home result and no proof on real
    faults. When that changes, a person rewrites them: new numbers inside old sentences would mislead."""
    proven = max(ev.turbine_faults.gap_low, ev.turbine_stops.gap_low) > 0
    if fleet.net >= 0 or plant.net >= 0 or ev.exam_catch_rate >= ev.home.catch_rate.value or proven:
        raise ValueError("the results changed the story: rewrite business/templates and this check")


def values(ev: Evidence) -> dict[str, str]:
    ranges = inputs.ranges(ev)
    base = model.at(ranges, "base")
    plant = [model.run(ONE_PLANT, model.at(ranges, c)) for c in CASES]
    fleet = [model.run(FLEET, model.at(ranges, c)) for c in CASES]
    _require_the_story(ev, fleet[1], plant[1])
    at_target = model.run(FLEET, model.replace(base, **inputs.PILOT_TARGET))
    recal = model.replace(
        base,
        catch_rate=ev.recal_2305.catch_rate.value,
        false_alarms=ev.recal_2305.false_alarms_per_day.value,
    )
    ge_per_site = inputs.GE_SAVINGS_USD / inputs.GE_SITES
    top = [SHORT_LABELS[s.key].lower() for s in model.tornado(FLEET, ranges)[:3]]
    return {
        "row_home": _run_row("21.03, held-out files", ev.home),
        "row_2204": _run_row("22.04 exam", ev.exam_2204),
        "row_2305": _run_row("23.05 exam", ev.exam_2305),
        "exam_caught": str(ev.exam_caught),
        "exam_attacks": str(ev.exam_attacks),
        "exam_catch": percent(ev.exam_catch_rate),
        "exam_fa": f"{ev.exam_false_alarms_per_day:.1f}",
        "home_catch": percent(ev.home.catch_rate.value),
        "plant_table": _case_table(plant),
        "fleet_table": _case_table(fleet),
        "cost_table": _cost_table([("One plant", plant[1]), ("30-plant fleet", fleet[1])]),
        "fleet_plants": str(FLEET.plants),
        "plant_loss": money(-plant[1].net),
        "fleet_loss": money(-fleet[1].net),
        "fleet_run_per_plant": money(fleet[1].run_cost / FLEET.plants),
        "plant_run_month": money(plant[1].run_cost / 12),
        "fleet_run_month": money(fleet[1].run_cost / 12),
        "llm_fleet_month": money(fleet[1].llm / 12),
        "llm_cents": f"{100 * base.llm_per_alert:.1f}",
        "llm_plant_year": money(plant[1].llm),
        "alerts_per_plant_day": f"{plant[1].alerts / model.DAYS_PER_YEAR:.0f}",
        "minutes_without": number(inputs.CONSTANTS.minutes_without_copilot.value),
        "minutes_with": number(base.minutes_with_copilot),
        "hours_saved_plant": number(plant[1].hours_saved_by_copilot),
        "hours_saved_usd": money(plant[1].hours_saved_by_copilot * model.OPERATOR_HOURLY),
        "operator_hourly": f"${model.OPERATOR_HOURLY:.0f}",
        "seconds_saved": f"{model.break_even_seconds_saved(base):.1f}",
        "be_catch": percent(model.break_even_input(FLEET, base, "catch_rate")),
        "be_fa": f"{model.break_even_input(FLEET, base, 'false_alarms'):.1f}",
        "be_minutes": f"{model.break_even_input(FLEET, base, 'minutes_with_copilot'):.1f}",
        "base_share": percent(base.avoidable_share),
        "be_plants": f"{model.break_even_plants(FLEET, base):.0f}",
        "top_inputs": f"{top[0]}; {top[1]}; {top[2]}",
        "ge_per_site": money(ge_per_site),
        "ge_share": percent(ge_per_site / base.outage_cost),
        "base_outage_value": money(plant[1].outages_avoided),
        "pilot_days": str(inputs.PILOT_DAYS),
        "pilot_cost": money(model.pilot_cost(ONE_PLANT, base, inputs.PILOT_DAYS)),
        "target_fa": f"{inputs.PILOT_TARGET['false_alarms']:g}",
        "target_minutes": f"{inputs.PILOT_TARGET['minutes_with_copilot']:g}",
        "target_catch": percent(inputs.PILOT_TARGET["catch_rate"]),
        "target_net": money(at_target.net),
        "target_share": percent(inputs.PILOT_TARGET["avoidable_share"]),
        "target_share_be": percent(model.break_even_share_at(FLEET, base, inputs.PILOT_TARGET)),
        "target_failures": str(inputs.PILOT_MIN_FAILURES),
        "target_payback": _payback(at_target),
        "onboarding_fleet": money(fleet[1].onboarding),
        "recal_caught": str(ev.recal_2305.caught),
        "recal_attacks": str(ev.recal_2305.attacks),
        "recal_from": str(ev.exam_2305.caught),
        "recal_fa": f"{ev.recal_2305.false_alarms_per_day.value:.1f}",
        "recal_fa_from": f"{ev.exam_2305.false_alarms_per_day.value:.1f}",
        "recal_run": f"`{ev.recal_2305.run_id}`",
        "recal_loss": money(-model.run(FLEET, recal).net),
        "faults_alarmed": f"{ev.turbine_faults.faults_alarmed} of {ev.turbine_faults.faults}",
        "healthy_alarmed": f"{ev.turbine_faults.healthy_alarmed} of {ev.turbine_faults.healthy}",
        "faults_run": f"`{ev.turbine_faults.run_id}`",
        "stops_alarmed": f"{ev.turbine_stops.faults_alarmed} of {ev.turbine_stops.faults}",
        "twins_alarmed": f"{ev.turbine_stops.healthy_alarmed} of {ev.turbine_stops.healthy}",
        "stops_run": f"`{ev.turbine_stops.run_id}`",
        "f1_home": _span(ev.home.etapr_f1, 2),
        "f1_2204": _span(ev.exam_2204.etapr_f1, 2),
        "f1_2305": _span(ev.exam_2305.etapr_f1, 2),
        "ge_total": f"${inputs.GE_SAVINGS_USD / 1e6:.0f} million",
        "ge_sites": str(inputs.GE_SITES),
        "effective_share": f"{base.avoidable_share * base.catch_rate:.1%}",
        "range_table": _range_table(ranges),
        "constant_table": _constant_table(),
        "staffing_table": _staffing_table(),
    }


def fill(template: str, known: dict[str, str]) -> str:
    return PLACEHOLDER.sub(lambda m: known[m.group(1)], template)


def documents(ev: Evidence) -> dict[Path, str]:
    known = values(ev)
    ranges = inputs.ranges(ev)
    base = model.run(FLEET, model.at(ranges, "base")).net
    title = f"What moves the yearly net of a {FLEET.plants}-plant fleet"
    chart = tornado_svg(title, model.tornado(FLEET, ranges), SHORT_LABELS, base, money)
    pages = {BUSINESS / t.name: fill(t.read_text(), known) for t in sorted(TEMPLATES.glob("*.md"))}
    return {**pages, BUSINESS / "tornado.svg": chart}


def stale(ev: Evidence) -> list[str]:
    return [p.name for p, text in documents(ev).items() if not p.is_file() or p.read_text() != text]


def main() -> None:
    ev = evidence.committed()
    for path, text in documents(ev).items():
        path.write_text(text)
        print(f"wrote business/{path.name}")
