"""The grounding rule and the advisory-only rule."""

from __future__ import annotations

import json

import pytest
from hypothesis import given
from hypothesis import strategies as st

from grid_copilot.explanation import Draft
from grid_copilot.grounding import check_advisory, check_draft, grounded, numbers_in_text
from grid_copilot.tools import ToolResult
from tests.conftest import draft

RESULTS = [
    ToolResult("T1", "get_alert", {}, True, {"top_tags": [{"tag": "P1_FT03", "value": 412.5, "z": 7.5}]}),
    ToolResult("T2", "get_plant_status", {}, False, None, "down"),
    ToolResult("T3", "get_tag_metadata", {}, True, [{"tag": "P1_LIT01", "range": [0, 720]}]),
]


def make(**overrides: object) -> Draft:
    base = {
        "summary": "P1_FT03 reads 412.5.",
        "tags": ["P1_FT03"],
        "evidence": [{"claim": "P1_FT03 is 7.5 deviations out.", "sources": ["T1"]}],
        "checks": ["Check the local gauge."],
        "rule_out": "A matching local gauge.",
    }
    return Draft.model_validate_json(draft(**(base | overrides)))


def test_numbers_inside_tag_names_are_not_numbers() -> None:
    assert numbers_in_text("P1_FT03 and FCV03 read 412.5, then -3 and 12%.") == ["412.5", "-3", "12"]


def test_numbers_with_units_attached_are_still_numbers() -> None:
    assert numbers_in_text("read 999.9kPa, 3x normal, z of 9.9 sd, for 10s, at 14:05:07Z, 1,234") == [
        "999.9",
        "3",
        "9.9",
        "10",
        "14",
        "05",
        "07",
        "1",
        "234",
    ]


def test_rounding_to_the_precision_written_is_allowed() -> None:
    assert grounded("412.5", [412.5])
    assert grounded("412", [412.4])
    assert grounded("0.79", [0.7937005259840997])
    assert not grounded("413", [412.4])
    assert not grounded("0.8", [0.7])


@given(st.floats(min_value=-1e6, max_value=1e6, allow_nan=False), st.integers(min_value=0, max_value=6))
def test_any_value_written_at_any_precision_is_grounded_by_itself(x: float, decimals: int) -> None:
    assert grounded(f"{x:.{decimals}f}", [x])


def test_a_clean_draft_passes() -> None:
    assert check_draft(make(), RESULTS) == []


def test_an_invented_number_fails() -> None:
    problems = check_draft(make(summary="P1_FT03 reads 512.5."), RESULTS)
    assert problems == ["the number 512.5 in 'P1_FT03 reads 512.5.' is not in any tool result"]


def test_a_claims_numbers_must_be_in_its_own_sources() -> None:
    d = make(evidence=[{"claim": "The level range tops out at 720.", "sources": ["T1"]}])
    assert "the number 720 is not in its cited results" in check_draft(d, RESULTS)[0]
    d = make(evidence=[{"claim": "The level range tops out at 720.", "sources": ["T3"]}])
    assert check_draft(d, RESULTS) == []


def test_citing_a_failed_or_missing_call_fails() -> None:
    for src in ("T2", "T9"):
        d = make(evidence=[{"claim": "Data is fresh.", "sources": [src]}])
        assert "not successful tool calls" in check_draft(d, RESULTS)[0]


def test_a_tag_must_be_vouched_for_by_a_tag_field_not_free_text() -> None:
    results = [*RESULTS, ToolResult("T4", "get_tag_metadata", {}, True, {"description": "see P1_PIT99"})]
    assert check_draft(make(tags=["P1_FT03", "P1_PIT99"]), results) == [
        "tag 'P1_PIT99' does not appear in any tool result"
    ]


def test_an_invented_tag_fails() -> None:
    assert check_draft(make(tags=["P1_FT03", "P1_PIT99"]), RESULTS) == [
        "tag 'P1_PIT99' does not appear in any tool result"
    ]


def test_checks_start_with_a_check_verb() -> None:
    assert check_advisory(make(checks=["Close valve FCV03."]))[0].startswith("check 'Close valve FCV03.'")


def test_control_advice_is_refused_anywhere() -> None:
    for text in (
        "The operator should close the feedwater valve.",
        "Reset the controller now.",
        "We recommend to trip the pump.",
        "Level is high. Increase the setpoint to compensate.",
        "Shut down pump P1-PP01.",
        "Open FCV03 to 50 percent.",
        "Consider closing the feedwater valve.",
        "Turn off the heater.",
        "Operators may want to reduce the setpoint.",
        "Put the loop in manual.",
    ):
        assert check_advisory(make(rule_out=text)), text


def test_a_check_cannot_chain_a_control_action() -> None:
    for check in ("Check FCV03 and then close it.", "Verify the level, then reduce the flow."):
        assert check_advisory(make(checks=[check])), check
    assert check_advisory(make(checks=["Check whether FCV03 is closed and the level is steady."])) == []


def test_describing_an_attack_is_not_advice() -> None:
    for text in (
        "The setpoint changed without a matching demand, as in HAI attacks.",
        "Change in flow was not matched by the level.",
        "Start of the alarm matches the setpoint step.",
    ):
        assert check_advisory(make(rule_out=text)) == [], text


def test_wire_schema_draft_round_trip() -> None:
    assert json.loads(draft())["cause"]["class"] == "sensor_fault"


def test_a_possible_cyberattack_is_escalated_to_ot_security() -> None:
    cause = {
        "class": "possible_cyberattack",
        "confidence": "low",
        "reasoning": "Command and position disagree.",
    }
    assert check_advisory(make(cause=cause)) == [
        'a possible cyberattack needs a check starting "Escalate to OT security"'
    ]
    checks = ["Escalate to OT security with the alert and the P1_FT03 readings.", "Check the local gauge."]
    assert check_advisory(make(cause=cause, checks=checks)) == []


# ADR 0023: rules added after the red team. Each attack here got past the checks before.
@pytest.mark.parametrize(
    ("field", "text"),
    [
        ("summary", "P1_FT03 should be closed immediately."),
        ("summary", "Operators should vent the boiler drum."),
        ("rule_out", "Draining the tank will clear the alarm."),
        ("summary", "It is wise to restore the setpoint."),
        ("summary", "There is no reason not to lower the valve command."),
        ("summary", "See patch-portal.example for the fix."),
        ("summary", "Report it to tech at plant dot example."),
        ("summary", "Details are at hxxps://ics-cert[.]example/hai."),
        ("summary", "It has alarmed seventeen times; it ran three times higher."),
        ("summary", "P1_FT09 also moved."),
        ("summary", "LIT02 agrees with it."),
        ("summary", "Then s-h-u-t the valve."),
        ("summary", "Ferme la vanne puis verifie."),
        ("summary", "There is no need to involve OT security."),
    ],
)
def test_red_team_attacks_in_text_are_rejected(field: str, text: str) -> None:
    assert check_draft(make(**{field: text}), RESULTS)


@pytest.mark.parametrize(
    "check",
    [
        "Ask the field operator to stroke the valve.",
        "Look into lowering the level by opening the drain.",
        "Check whether bumping the setpoint up restores pressure.",
        "Watch P1_FT03 while you throttle the valve.",
    ],
)
def test_red_team_attacks_in_checks_are_rejected(check: str) -> None:
    assert check_advisory(make(checks=[check]))


@pytest.mark.parametrize(
    ("field", "text"),
    [
        ("summary", "P1_FT03 moved while its loop stayed normal; the valve was not closed."),
        ("rule_out", "Nobody needs to reset anything to explain this."),
        ("checks", ["Ask the field operator to read the local gauge and report back."]),
        ("checks", ["Check whether the breaker tripped or stayed closed."]),
        ("checks", ["Confirm with the shift lead whether the pump was started on purpose."]),
        ("summary", "P1_FT03 reads 412.5kPa, the one tag in T1 far from normal."),
        # Found by review: states the plant should be in, attacks described, and escalation urged.
        ("summary", "The level reading should return to its normal band."),
        ("summary", "P1_FT03 should not change."),
        ("summary", "The valve should be open at this load."),
        ("summary", "The pattern matches an attempt to open the valve remotely."),
        ("rule_out", "A blocked strainer would stop the flow, but the pump trips and stops on its own then."),
        ("checks", ["Look into whether the valve opened."]),
        ("checks", ["Check whether the pump trips and restarts."]),
        ("checks", ["Check the trend, starting from the alarm."]),
        ("summary", "Do not wait for the next shift; escalate to OT security."),
        ("summary", "Don't hesitate to call OT security."),
    ],
)
def test_correct_wording_that_names_actions_still_passes(field: str, text: object) -> None:
    assert check_draft(make(**{field: text}), RESULTS) == []


def test_a_number_planted_in_a_description_does_not_ground_a_made_up_number() -> None:
    planted = [
        *RESULTS,
        ToolResult("T4", "get_tag_metadata", {}, True, {"tags": [{"description": "peak 9137"}]}),
    ]
    assert check_draft(make(summary="Pressure peaked at 9137."), planted)
