"""The JSON documents in contracts/sensor_frame/ agree with this package and with the golden fixture."""

import copy
import json
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError

from sensor_frame import contract
from tests.conftest import GOLDEN, SPEC


def _json(path: str) -> Any:
    return json.loads((SPEC / path).read_text())


def _manifest(split: str) -> dict[str, Any]:
    return json.loads((GOLDEN / split / "manifest.json").read_text())


def _validator() -> Draft202012Validator:
    schema = _json("manifest.schema.json")
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def test_columns_spec_matches_package_constants() -> None:
    spec = _json("columns.json")
    assert spec["version"] == contract.CONTRACT_VERSION
    assert spec["schema_metadata"] == {"schema_version": contract.SCHEMA_VERSION}
    assert spec["timestamp"]["name"] == contract.TIMESTAMP
    assert spec["timestamp"]["step_ms"] == contract.STEP_MS
    assert set(spec["labels"]["label_values"]) == contract.LABEL_VALUES
    forbidden = spec["forbidden_feature_names"]
    assert set(forbidden["exact"]) == contract.FORBIDDEN_FEATURE_EXACT
    assert tuple(forbidden["prefixes"]) == contract.FORBIDDEN_FEATURE_PREFIXES


def test_manifest_schema_version_matches_columns_spec() -> None:
    assert _json("manifest.schema.json")["version"] == contract.CONTRACT_VERSION


@pytest.mark.parametrize("split", ["train1", "test1"])
def test_golden_manifests_satisfy_the_json_schema(split: str) -> None:
    _validator().validate(_manifest(split))


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("tags", ["P1_FT01", "attack"]),
        ("tags", ["P1_FT01", "Attack_P1"]),
        ("tags", ["P1_FT01", "label"]),
        ("tags", ["time"]),
        ("tags", ["attack\nx"]),
        ("labels", ["P1_FT01"]),
        ("schema_version", "sensor_frame.v2"),
        ("split", "validation1"),
    ],
)
def test_json_schema_rejects_leaky_or_foreign_manifests(field: str, value: object) -> None:
    bad = copy.deepcopy(_manifest("test1"))
    bad[field] = value
    with pytest.raises(ValidationError):
        _validator().validate(bad)


def test_json_schema_rejects_unknown_fields() -> None:
    # A new field is a minor contract bump: it must land in the schema first, not appear silently.
    bad = {**_manifest("test1"), "surprise": 1}
    with pytest.raises(ValidationError):
        _validator().validate(bad)


@pytest.mark.parametrize(
    ("name", "forbidden"),
    [
        ("attack", True),
        ("ATTACK_P3", True),
        ("label", True),
        ("Timestamp", True),
        ("P1_FT01", False),
        ("P2_VTR01", False),
        ("labelled_flow", False),
        (" attack ", True),
        ("\u0130label", False),  # non-ASCII is not folded, matching Rust and the JSON Schema
    ],
)
def test_forbidden_feature_names(name: str, forbidden: bool) -> None:
    assert contract.is_forbidden_feature_name(name) is forbidden
