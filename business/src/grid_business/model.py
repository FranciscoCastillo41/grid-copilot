"""Cost, value and ROI per year. An alert is a cost here: the system creates the alerts operators handle, so
faster handling shrinks that cost and is never counted as income (ADR 0021)."""

from collections.abc import Callable
from dataclasses import dataclass, replace

from grid_business.inputs import CONSTANTS as C
from grid_business.inputs import HOURS_PER_YEAR, WORK_HOURS_PER_YEAR, Deployment, Range

OPERATOR_HOURLY = C.operator_wage.value * C.loading.value / WORK_HOURS_PER_YEAR
DAYS_PER_YEAR = HOURS_PER_YEAR / 24


@dataclass(frozen=True)
class Assumptions:
    """One value for every ranged input; the field names are the keys of `inputs.ranges`."""

    outage_cost: float
    avoidable_share: float
    catch_rate: float
    false_alarms: float
    units_per_plant: float
    minutes_with_copilot: float
    attack_probability: float
    people_factor: float
    llm_per_alert: float


def at(ranges: dict[str, Range], case: str) -> Assumptions:
    return Assumptions(**{key: getattr(r, case) for key, r in ranges.items()})


@dataclass(frozen=True)
class Result:
    # Run cost
    people: float
    edge: float
    cloud: float
    llm: float
    audit: float
    # Operator time on the system's own alerts
    alerts: float
    operator_hours: float
    operator_cost: float
    hours_saved_by_copilot: float
    # Value
    outages_avoided: float
    attack_loss_avoided: float
    onboarding: float

    @property
    def run_cost(self) -> float:
        return self.people + self.edge + self.cloud + self.llm + self.audit

    @property
    def total_cost(self) -> float:
        return self.run_cost + self.operator_cost

    @property
    def value(self) -> float:
        return self.outages_avoided + self.attack_loss_avoided

    @property
    def net(self) -> float:
        return self.value - self.total_cost

    @property
    def roi(self) -> float:
        return self.net / self.total_cost

    @property
    def payback_months(self) -> float | None:
        """Months of net value that repay the one-off onboarding; None when the system never pays back."""
        return 12 * self.onboarding / self.net if self.net > 0 else None


def run(d: Deployment, a: Assumptions) -> Result:
    alerts = d.plants * a.units_per_plant * a.false_alarms * DAYS_PER_YEAR
    hours = alerts * a.minutes_with_copilot / 60
    pay = (
        d.engineers * C.engineer_wage.value
        + d.security * C.security_wage.value
        + d.technicians * C.technician_wage.value
    )
    edge_per_plant = (
        C.edge_hardware.value + C.edge_install.value
    ) / C.edge_life_years.value + C.edge_hardware.value * C.edge_support.value
    return Result(
        people=pay * C.loading.value * a.people_factor,
        edge=d.plants * edge_per_plant,
        cloud=C.cloud_per_year.value + d.plants * C.storage_per_plant.value,
        llm=alerts * a.llm_per_alert,
        audit=d.audit,
        alerts=alerts,
        operator_hours=hours,
        operator_cost=hours * OPERATOR_HOURLY,
        hours_saved_by_copilot=alerts * C.minutes_without_copilot.value / 60 - hours,
        outages_avoided=d.plants * a.outage_cost * a.avoidable_share * a.catch_rate,
        attack_loss_avoided=d.plants
        * a.attack_probability
        * C.attack_loss.value
        * C.attack_loss_avoided.value
        * a.catch_rate,
        onboarding=d.plants * C.onboarding_weeks.value / 52 * C.engineer_wage.value * C.loading.value,
    )


@dataclass(frozen=True)
class Swing:
    key: str
    net_low: float
    net_high: float

    @property
    def width(self) -> float:
        return abs(self.net_high - self.net_low)


def tornado(d: Deployment, ranges: dict[str, Range]) -> list[Swing]:
    """Move one input at a time from cautious to optimistic, the rest at base; widest swing first."""
    base = at(ranges, "base")
    swings = [
        Swing(
            key,
            run(d, replace(base, **{key: r.low})).net,
            run(d, replace(base, **{key: r.high})).net,
        )
        for key, r in ranges.items()
    ]
    return sorted(swings, key=lambda s: s.width, reverse=True)


def break_even(net: Callable[[float], float]) -> float:
    """The input value where `net` is zero. Net is linear in each input, so two points give it exactly."""
    at_zero, slope = net(0.0), net(1.0) - net(0.0)
    return -at_zero / slope


def break_even_input(d: Deployment, base: Assumptions, key: str) -> float:
    return break_even(lambda x: run(d, replace(base, **{key: x})).net)


def break_even_plants(d: Deployment, base: Assumptions) -> float:
    """Fleet size where the same team and audit budget break even: fixed cost over net value per plant."""
    return break_even(lambda n: run(replace(d, plants=int(n)), base).net)


def pilot_cost(d: Deployment, base: Assumptions, days: int) -> float:
    """Its share of a year's run cost, the full edge PC and the onboarding; not the plant's own staff time."""
    r = run(d, base)
    hardware = d.plants * (C.edge_hardware.value + C.edge_install.value)
    return (r.run_cost - r.edge) * days / DAYS_PER_YEAR + hardware + r.onboarding


def break_even_share_at(d: Deployment, base: Assumptions, targets: dict[str, float]) -> float:
    """The avoidable share a fleet needs once every other pilot target is met."""
    return break_even_input(d, replace(base, **targets), "avoidable_share")


def break_even_seconds_saved(base: Assumptions) -> float:
    """Seconds an explanation must save per alert to repay its own language-model cost."""
    return base.llm_per_alert / OPERATOR_HOURLY * 3600
