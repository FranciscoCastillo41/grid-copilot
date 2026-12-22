"""The serving contracts of ADR 0011 and 0030 (`pca_scorer.v1`, `check_scorer.v1`, `alert.v1`): their golden
fixtures, written by the producers (`model/tests/test_export.py`, `model/tests/test_export_checks.py`,
`serve/alerts/internal/incident/golden_test.go`), satisfy the JSON Schemas, and the schemas reject what they
should."""

import copy
import json
from pathlib import Path
from typing import Any, cast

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


def test_check_scorer_golden_is_valid() -> None:
    art = _json(CONTRACTS / "fixtures" / "check_scorer" / "21.03" / "check_scorer.json")
    _validator("check_scorer").validate(art)
    assert len(art["normal"]) == len(art["input_tags"])
    for check in art["checks"]:
        assert {check["target"], *(i["tag"] for i in check["inputs"])} <= set(art["input_tags"])
        assert all(len(i["weights"]) == len(art["lags_s"]) for i in check["inputs"])


@pytest.mark.parametrize(
    ("field", "value"), [("limit", 0), ("meaning", ""), ("inputs", []), ("change_s", -1)]
)
def test_check_scorer_schema_rejects(field: str, value: object) -> None:
    art = _json(CONTRACTS / "fixtures" / "check_scorer" / "21.03" / "check_scorer.json")
    art["checks"][0][field] = value
    with pytest.raises(ValidationError):
        _validator("check_scorer").validate(art)


ALERT_KINDS = ["opened", "escalated", "cleared", "acknowledged", "verdict", "resolved", "explained"]


@pytest.mark.parametrize("kind", ALERT_KINDS)
def test_alert_goldens_are_valid(kind: str) -> None:
    event = _json(CONTRACTS / "fixtures" / "alert" / f"{kind}.json")
    _validator("alert").validate(event)
    assert event["kind"] == kind


def test_alert_schema_is_1_2_and_keeps_1_0_events_valid() -> None:
    """1.1 and 1.2 only add: a 1.0 event (no trace_id, no tag values, no checks) still validates."""
    schema = _json(CONTRACTS / "alert" / "alert.schema.json")
    assert schema["version"] == "1.2.0"
    old = _json(CONTRACTS / "fixtures" / "alert" / "opened.json")
    del old["trace_id"]
    del old["evidence"]["checks"]
    for tag in old["evidence"]["top_tags"]:
        for k in ("value", "normal_mean", "normal_std"):
            del tag[k]
    _validator("alert").validate(old)
    for bad in (
        {**old, "trace_id": "short"},
        {**old, "kind": "explained", "explanation": {"summary": "no schema"}},
    ):
        with pytest.raises(ValidationError):
            _validator("alert").validate(bad)


def test_alert_schema_rejects_unknown_fields_and_kinds() -> None:
    event = _json(CONTRACTS / "fixtures" / "alert" / "opened.json")
    v = _validator("alert")
    for bad in ({**event, "surprise": 1}, {**event, "kind": "deleted"}, {**event, "severity": "medium"}):
        with pytest.raises(ValidationError):
            v.validate(bad)


# alerts_api.v1: the OpenAPI 3.1 spec. Its schemas are JSON Schema 2020-12, so every example in it must
# validate against the schema it illustrates, and the alert goldens must satisfy its Alert component.


def _spec() -> dict[str, Any]:
    return _json(CONTRACTS / "alerts_api" / "openapi.json")


def _component_validator(spec: dict[str, Any], schema: dict[str, Any]) -> Draft202012Validator:
    # Resolve "#/components/schemas/X" refs against the spec itself.
    root = {**schema, "components": spec["components"]}
    Draft202012Validator.check_schema(root)
    return Draft202012Validator(root)


def _examples() -> list[tuple[str, dict[str, Any], Any]]:
    spec = _spec()
    out: list[tuple[str, dict[str, Any], Any]] = []
    for path, ops in spec["paths"].items():
        for method, op in ops.items():
            if method == "parameters":
                continue
            for code, resp in op.get("responses", {}).items():
                for ctype, media in resp.get("content", {}).items():
                    if not ctype.endswith("json"):
                        continue
                    found = [media["example"]] if "example" in media else []
                    found += [e["value"] for e in media.get("examples", {}).values()]
                    out += [(f"{method.upper()} {path} {code}", media["schema"], ex) for ex in found]
    return out


def test_openapi_is_3_1_and_versioned() -> None:
    spec = _spec()
    assert spec["openapi"].startswith("3.1")
    assert spec["info"]["version"] == "1.3.0"
    assert "bearer" in spec["components"]["securitySchemes"]


def _example_id(v: object) -> str:
    return v if isinstance(v, str) else ""


@pytest.mark.parametrize(("where", "schema", "example"), _examples(), ids=_example_id)
def test_openapi_examples_match_their_schemas(where: str, schema: dict[str, Any], example: Any) -> None:
    _component_validator(_spec(), schema).validate(example)


def test_openapi_documents_every_field() -> None:
    missing: list[str] = []

    def walk(node: object, at: str) -> None:
        if isinstance(node, dict):
            obj = cast(dict[str, Any], node)
            props = cast(dict[str, dict[str, Any]], obj.get("properties", {}))
            missing.extend(
                f"{at}.{n}" for n, p in props.items() if "description" not in p and "$ref" not in p
            )
            for k, v in obj.items():
                walk(v, f"{at}.{k}")
        elif isinstance(node, list):
            for i, v in enumerate(cast(list[Any], node)):
                walk(v, f"{at}[{i}]")

    walk(_spec()["components"]["schemas"], "schemas")
    assert not missing, missing


def test_alert_goldens_match_the_api_alert_component() -> None:
    v = _component_validator(_spec(), {"$ref": "#/components/schemas/Alert"})
    for kind in ALERT_KINDS:
        v.validate(_json(CONTRACTS / "fixtures" / "alert" / f"{kind}.json"))


def test_problem_codes_are_closed() -> None:
    v = _component_validator(_spec(), {"$ref": "#/components/schemas/Problem"})
    bad = {"type": "about:blank", "title": "x", "status": 400, "code": "something_new"}
    with pytest.raises(ValidationError):
        v.validate(bad)


def test_problem_examples_match_their_response() -> None:
    for path, ops in _spec()["paths"].items():
        for method, op in ops.items():
            if method == "parameters":
                continue
            for code, resp in op.get("responses", {}).items():
                media = resp.get("content", {}).get("application/problem+json")
                if media:
                    ex = media["example"]
                    assert ex["status"] == int(code), f"{method} {path} {code}"
                    assert ex["type"].endswith(ex["code"]), f"{method} {path} {code}"


@pytest.mark.parametrize("name", ["llm", "fallback"])
def test_explanation_goldens_are_valid(name: str) -> None:
    """explanation.v1 (ADR 0019): the copilot's goldens, written by copilot/tests/test_agent.py, satisfy the
    schema, and each fits in an alert.v1 `explained` event."""
    exp = _json(CONTRACTS / "fixtures" / "explanation" / f"{name}.json")
    _validator("explanation").validate(exp)
    event = _json(CONTRACTS / "fixtures" / "alert" / "explained.json")
    _validator("alert").validate({**event, "explanation": exp})
    assert len(json.dumps(exp).encode()) <= 32 * 1024


def test_explanation_schema_rejects() -> None:
    exp = _json(CONTRACTS / "fixtures" / "explanation" / "llm.json")
    v = _validator("explanation")
    bad_cause = copy.deepcopy(exp)
    bad_cause["cause"]["class"] = "operator_error"
    bad_source = copy.deepcopy(exp)
    bad_source["evidence"][0]["sources"] = ["tool-1"]
    bads: list[dict[str, Any]] = [
        {**exp, "schema": "explanation.v2"},
        {**exp, "surprise": 1},
        {**exp, "checks": []},
        {**exp, "priority": "urgent"},
        bad_cause,
        bad_source,
    ]
    for bad in bads:
        with pytest.raises(ValidationError):
            v.validate(bad)
