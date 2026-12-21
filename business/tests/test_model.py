from dataclasses import replace

import pytest

from grid_business import evidence, inputs, model
from grid_business.inputs import FLEET, ONE_PLANT, PILOT_TARGET

EVIDENCE = evidence.committed()
RANGES = inputs.ranges(EVIDENCE)
BASE = model.at(RANGES, "base")


def test_base_case_pools_the_two_exams() -> None:
    assert (EVIDENCE.exam_caught, EVIDENCE.exam_attacks) == (28 + 13, 58 + 52)
    assert pytest.approx((8 + 7) / (4.0413194 + 3.1599074), rel=1e-6) == BASE.false_alarms
    assert pytest.approx(41 / 110) == BASE.catch_rate


def test_one_plant_by_hand() -> None:
    a = model.Assumptions(
        outage_cost=1_000_000,
        avoidable_share=0.1,
        catch_rate=0.5,
        false_alarms=2,
        units_per_plant=5,
        minutes_with_copilot=6,
        attack_probability=0.01,
        people_factor=1,
        llm_per_alert=0.02,
    )
    r = model.run(ONE_PLANT, a)
    assert r.alerts == 3650
    assert r.operator_hours == pytest.approx(365)
    assert r.operator_cost == pytest.approx(365 * 102_040 * 1.4 / 2080)
    assert r.hours_saved_by_copilot == pytest.approx(3650 * 4 / 60)
    assert r.outages_avoided == pytest.approx(50_000)
    assert r.attack_loss_avoided == pytest.approx(0.01 * 5_560_000 * 0.5 * 0.5)
    assert r.people == pytest.approx(1.4 * (0.5 * 135_980 + 0.25 * 129_180 + 0.1 * 103_020))
    assert r.edge == pytest.approx(7000 / 5 + 300)
    assert r.llm == pytest.approx(73)
    assert r.net == pytest.approx(r.value - r.run_cost - r.operator_cost)


def test_operator_time_is_a_cost_and_never_income() -> None:
    more_alerts = replace(BASE, false_alarms=BASE.false_alarms * 2)
    assert (
        model.run(FLEET, more_alerts).hours_saved_by_copilot > model.run(FLEET, BASE).hours_saved_by_copilot
    )
    assert model.run(FLEET, more_alerts).value == model.run(FLEET, BASE).value
    assert model.run(FLEET, more_alerts).net < model.run(FLEET, BASE).net


@pytest.mark.parametrize("deployment", [ONE_PLANT, FLEET])
def test_every_low_hurts_and_every_high_helps(deployment: inputs.Deployment) -> None:
    base = model.run(deployment, BASE).net
    for swing in model.tornado(deployment, RANGES):
        assert swing.net_low < base < swing.net_high, swing.key


@pytest.mark.parametrize("key", ["catch_rate", "false_alarms", "minutes_with_copilot", "avoidable_share"])
def test_break_even_input_zeroes_the_net(key: str) -> None:
    at_break_even = replace(BASE, **{key: model.break_even_input(FLEET, BASE, key)})
    assert model.run(FLEET, at_break_even).net == pytest.approx(0, abs=0.01)


def test_break_even_fleet_size_lies_between_a_loss_and_a_gain() -> None:
    plants = int(model.break_even_plants(FLEET, BASE))
    assert model.run(replace(FLEET, plants=plants), BASE).net < 0
    assert model.run(replace(FLEET, plants=plants + 1), BASE).net > 0


def test_payback_only_exists_when_the_case_pays() -> None:
    assert model.run(FLEET, BASE).payback_months is None
    best = model.run(FLEET, model.at(RANGES, "high"))
    assert best.payback_months == pytest.approx(12 * best.onboarding / best.net)


def test_a_fleet_pays_with_every_pilot_target_at_its_limit() -> None:
    assert model.run(FLEET, replace(BASE, **PILOT_TARGET)).net > 0


def test_the_other_targets_are_not_enough_without_the_avoidable_share() -> None:
    needed = model.break_even_share_at(FLEET, BASE, PILOT_TARGET)
    assert RANGES["avoidable_share"].low < needed < PILOT_TARGET["avoidable_share"]
    assert model.run(FLEET, replace(BASE, **{**PILOT_TARGET, "avoidable_share": needed - 0.01})).net < 0
