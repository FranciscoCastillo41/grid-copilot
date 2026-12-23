import re
from dataclasses import replace

import pytest

from grid_business import evidence, render

EVIDENCE = evidence.committed()
TEMPLATES = sorted(render.TEMPLATES.glob("*.md"))


def test_committed_documents_match_the_model() -> None:
    assert render.stale(EVIDENCE) == [], "run `just business` and commit the result"


def test_a_changed_eval_report_makes_the_documents_stale() -> None:
    better = replace(EVIDENCE, exam_2305=replace(EVIDENCE.exam_2305, caught=14))
    assert set(render.stale(better)) == {"business-case.md", "appendix.md", "tornado.svg"}


def test_results_that_flip_the_story_stop_the_render() -> None:
    better = replace(EVIDENCE, exam_2305=replace(EVIDENCE.exam_2305, caught=45))
    with pytest.raises(ValueError, match="rewrite"):
        render.values(better)


def test_proof_on_real_faults_stops_the_render() -> None:
    proven = replace(EVIDENCE, turbine_faults=replace(EVIDENCE.turbine_faults, gap_low=0.1))
    with pytest.raises(ValueError, match="rewrite"):
        render.values(proven)


def test_a_report_with_another_champion_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(evidence, "CHAMPION", "cnn")
    with pytest.raises(ValueError, match="crowns pca"):
        evidence.committed()


def test_every_placeholder_is_known_and_every_value_is_used() -> None:
    used = {m for t in TEMPLATES for m in render.PLACEHOLDER.findall(t.read_text())}
    assert used == set(render.values(EVIDENCE))


def test_the_one_page_case_has_no_hand_typed_results() -> None:
    text = (render.TEMPLATES / "business-case.md").read_text()
    typed = re.findall(r"\$\d[\d,.]*\w*|\d+(?:\.\d+)?%", text)
    assert typed == ["95%"]  # the interval level


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (-315_417, "−$315k"),
        (999_600, "$1.00M"),
        (12_544_560, "$12.5M"),
        (1_509, "$1.5k"),
        (84, "$84"),
        (9_990, "$10.0k"),
    ],
)
def test_money(value: float, text: str) -> None:
    assert render.money(value) == text
