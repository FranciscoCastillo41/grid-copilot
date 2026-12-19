"""The serving contracts of ADR 0011 (`pca_scorer.v1`, `alert.v1`): their golden fixtures, written by the
producers (`model/tests/test_export.py`, `serve/alerts/internal/incident/golden_test.go`), satisfy the
JSON Schemas, and the schemas reject what they should."""

import copy
import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError

CONTRACTS = Path(__file__).resolve().parents[2]


def _json(path: Path) -> Any:
    return json.loads(path.read_text())


def _validator(name: str) -> Draft202012Validator:
    schema = _json(CONTRACTS / name / f"{name}.schema.json")
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def test_pca_scorer_golden_is_valid() -> None:
    art = _json(CONTRACTS / "fixtures" / "pca_scorer" / "21.03" / "pca_scorer.json")
    _validator("pca_scorer").validate(art)
    n = len(art["tags"])
    assert set(art["tags"]) <= set(art["input_tags"])
    assert all(len(c) == n for c in art["pca"]["components"])
    assert len(art["residual_scale"]) == len(art["normaliser"]["mean"]) == n


@pytest.mark.parametrize(
    ("field", "value"),
    [("schema_version", "pca_scorer.v2"), ("detector", "cnn"), ("smooth_seconds", 0), ("anchor", -1.0)],
)
def test_pca_scorer_schema_rejects(field: str, value: object) -> None:
    art = _json(CONTRACTS / "fixtures" / "pca_scorer" / "21.03" / "pca_scorer.json")
    bad = copy.deepcopy(art)
    bad[field] = value
    with pytest.raises(ValidationError):
        _validator("pca_scorer").validate(bad)


@pytest.mark.parametrize("kind", ["opened", "escalated", "cleared", "acknowledged"])
def test_alert_goldens_are_valid(kind: str) -> None:
    event = _json(CONTRACTS / "fixtures" / "alert" / f"{kind}.json")
    _validator("alert").validate(event)
    assert event["kind"] == kind


def test_alert_schema_rejects_unknown_fields_and_kinds() -> None:
    event = _json(CONTRACTS / "fixtures" / "alert" / "opened.json")
    v = _validator("alert")
    for bad in ({**event, "surprise": 1}, {**event, "kind": "deleted"}, {**event, "severity": "medium"}):
        with pytest.raises(ValidationError):
            v.validate(bad)
