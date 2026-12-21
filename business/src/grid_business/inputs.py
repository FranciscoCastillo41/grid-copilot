"""Every input to the business case: a cautious, base and optimistic value, and where each comes from.

`low` is always the value that makes the case worse and `high` the one that makes it better, whichever way the
number itself moves. An input with one value has no range worth testing.
"""

from dataclasses import dataclass

from grid_business.evidence import Evidence

HOURS_PER_YEAR = 8760
WORK_HOURS_PER_YEAR = 2080


@dataclass(frozen=True)
class Range:
    label: str
    unit: str  # "usd", "usd_small", "pct", "pct_small", "number"
    low: float
    base: float
    high: float
    source: str
    links: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Fixed:
    label: str
    value: float
    unit: str
    source: str
    links: tuple[tuple[str, str], ...] = ()


EPRI = (
    "EPRI and Strategic Power Systems, 2012",
    "https://latinamerica.chevronlubricants.com/content/dam/external/common/en_us/resources/Quantifying_Cost_Unplanned_Outages.pdf",
)
GE = (
    "GE, March 2015",
    "https://www.ge.com/news/press-releases/ges-monitoring-diagnostic-center-turning-fleet-knowledge-action-saved-70-million",
)
IBM = ("IBM, 2024", "https://www.ibm.com/think/insights/cost-of-a-data-breach-industrial-sector")
BLS = (
    "BLS, May 2025",
    "https://www.bls.gov/ooh/production/power-plant-operators-distributors-and-dispatchers.htm",
)
ASM = (
    "ASM Consortium, 2005",
    "https://process.honeywell.com/content/dam/process/en/documents/document-lists/doc_asm-consortium/white-papers/February%2028%202005%20-%20Acheiving%20Effective%20Alarm%20System%20Performance%20Benchmarking.pdf",
)
COST_MODEL = "run-cost model, prices of 2026-12-19"

# GE's claim for its remote monitoring service in 2014: the cross-check on the avoidable share.
GE_SAVINGS_USD = 70_000_000
GE_SITES = 502


def ranges(evidence: Evidence) -> dict[str, Range]:
    home, exam_2305 = evidence.home, evidence.exam_2305
    exams = f"`{evidence.exam_2204.run_id}` + `{exam_2305.run_id}`"
    return {
        "outage_cost": Range(
            "Unplanned-outage cost of one plant, per year",
            "usd",
            685_000,
            1_175_000,
            2_350_000,
            "Sourced: repairs plus lost net revenue for a 125 MW plant (cautious) and a 250 MW plant (base). "
            "Optimistic is an assumption: a 500 MW plant at twice the 250 MW figure. "
            "1995-2009 data, not inflated",
            (EPRI,),
        ),
        "avoidable_share": Range(
            "Share of that cost a perfect early warning would avoid, beyond today's monitoring",
            "pct",
            0.05,
            0.10,
            0.20,
            "Assumption. Cross-check: GE's claimed saving per monitored site, see below",
            (GE,),
        ),
        "catch_rate": Range(
            "Share of those events the detector catches in time",
            "pct",
            exam_2305.catch_rate.value,
            evidence.exam_catch_rate,
            home.catch_rate.value,
            f"Eval runs `{exam_2305.run_id}` (cautious), both exams pooled, {exams} (base), `{home.run_id}` "
            "(optimistic). Assumption: faults are caught as often as HAI's staged attacks",
        ),
        "false_alarms": Range(
            "False alarms per day, per monitored process unit",
            "number",
            exam_2305.false_alarms_per_day.value,
            evidence.exam_false_alarms_per_day,
            home.false_alarms_per_day.value,
            "The same eval runs, in the same order",
        ),
        "minutes_with_copilot": Range(
            "Operator minutes per alert, with the explanation",
            "number",
            10,
            5,
            2,
            "Assumption, not measured. Cautious means the explanation saves no time",
        ),
        "attack_probability": Range(
            "Chance per plant and year of an attack that manipulates the process",
            "pct_small",
            0.0,
            0.001,
            0.01,
            "Assumption: no public base rate exists",
        ),
        "people_factor": Range(
            "Platform team size against the staffing plan",
            "number",
            1.25,
            1.0,
            0.5,
            "Assumption",
        ),
        "llm_per_alert": Range(
            "Language-model cost per explained alert",
            "usd_small",
            0.052,
            0.022,
            0.0055,
            "Estimates, not measured: the run-cost model (cautious), then scripted runs of the Claude and "
            "DeepSeek configurations. `just eval-copilot` replaces them",
        ),
    }


@dataclass(frozen=True)
class Constants:
    units_per_plant: Fixed = Fixed(
        "Process units monitored per plant, each the size of the HAI testbed",
        5,
        "number",
        "Assumption: the critical units only",
    )
    minutes_without_copilot: Fixed = Fixed(
        "Operator minutes per alert, without an explanation",
        10,
        "number",
        "Assumption. A simulator study estimated about 49 s per routine alarm during alarm bursts; an "
        "unexplained anomaly needs a look through trends, so more",
        (ASM,),
    )
    operator_wage: Fixed = Fixed(
        "Power plant operator, median pay per year", 102_040, "usd", "Sourced", (BLS,)
    )
    loading: Fixed = Fixed("Benefits and overhead on top of pay", 1.4, "times", "Assumption, " + COST_MODEL)
    attack_loss: Fixed = Fixed(
        "Loss from one successful attack",
        5_560_000,
        "usd",
        "Sourced: average industrial data breach, used as a stand-in for a process attack",
        (IBM,),
    )
    attack_loss_avoided: Fixed = Fixed(
        "Share of that loss avoided when the attack is caught", 0.5, "pct", "Assumption"
    )
    onboarding_weeks: Fixed = Fixed(
        "Engineer weeks to bring one plant live, once", 4, "number", "Assumption (ADR 0014)"
    )
    engineer_wage: Fixed = Fixed(
        "Software engineer, median pay per year", 135_980, "usd", "BLS May 2025, " + COST_MODEL
    )
    security_wage: Fixed = Fixed(
        "Security engineer, median pay per year", 129_180, "usd", "BLS May 2025, " + COST_MODEL
    )
    technician_wage: Fixed = Fixed(
        "Field technician, median pay per year", 103_020, "usd", "BLS May 2025, " + COST_MODEL
    )
    edge_hardware: Fixed = Fixed("Industrial PC per plant", 3_000, "usd", "Part sourced (CDW), " + COST_MODEL)
    edge_install: Fixed = Fixed("Installing it", 4_000, "usd", "Assumption, " + COST_MODEL)
    edge_life_years: Fixed = Fixed("Years it lasts", 5, "number", "Assumption, " + COST_MODEL)
    edge_support: Fixed = Fixed(
        "Spares and support per year, share of hardware", 0.10, "pct", "Assumption, " + COST_MODEL
    )
    cloud_per_year: Fixed = Fixed(
        "Central servers per year (three m8g.xlarge plus 50% for database and monitoring)",
        7_077,
        "usd",
        "AWS list price, " + COST_MODEL,
    )
    storage_per_plant: Fixed = Fixed(
        "Seven years of sensor history, per plant and year", 29, "usd", "AWS list price, " + COST_MODEL
    )


CONSTANTS = Constants()


@dataclass(frozen=True)
class Deployment:
    """Staffing and audit budgets are assumptions from the run-cost model."""

    name: str
    plants: int
    engineers: float
    security: float
    technicians: float
    audit: float


PILOT_DAYS = 90
# What the pilot must show, set at values where a 30-plant fleet clears its costs (tested).
PILOT_TARGET = {"false_alarms": 1.0, "minutes_with_copilot": 4.0, "catch_rate": 0.5}

ONE_PLANT = Deployment("One plant", 1, 0.5, 0.25, 0.1, 15_000)
FLEET = Deployment("30-plant fleet", 30, 3, 1, 1, 50_000)
