import re
from dataclasses import replace

import pytest

from grid_business import evidence, render

EVIDENCE = evidence.committed()
TEMPLATES = sorted(render.TEMPLATES.glob("*.md"))


def test_committed_documents_match_the_model() -> None:
    assert render.stale(EVIDENCE) == [], "run `just business` and commit the result"


def test_a_changed_eval_report_makes_the_documents_stale() -> None:
    better = replace(EVIDENCE, exam_2305=replace(EVIDENCE.exam_2305, caught=40))
    assert set(render.stale(better)) == {"business-case.md", "appendix.md", "tornado.svg"}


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
