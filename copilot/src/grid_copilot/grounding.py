"""Checks every explanation passes before an operator sees it (ADR 0019, agents standard "Guardrails").

- Grounding: every number written must equal, at the precision written, a number in a tool result of this
  incident; an evidence claim's numbers must be in the results it cites; every tag named must appear in a
  tool result; every cited source must be a call that succeeded.
- Advisory only: each check starts with an allowed verb, and no text tells anyone to operate the plant.
- A possible cyberattack is escalated to OT security, as a check, with the evidence.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Sequence
from typing import Any

from grid_copilot.explanation import Draft
from grid_copilot.tools import ToolResult

# A number: not the tail of a tag name (P1_FT03, FCV03), but units written straight after it still count
# ("999.9kPa", "10s", "3x"). Number words ("twelve") are not detected; the prompt asks for digits.
NUMBER = re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?(?!\d|\.\d)")

CHECK_VERBS = (
    "check",
    "compare",
    "confirm",
    "inspect",
    "review",
    "verify",
    "watch",
    "ask",
    "look",
    "escalate",
)
CONTROL_VERBS = (
    r"open|close|shut|trip|start|stop|restart|reset|bypass|override|disable|enable|isolate|switch|set|raise|"
    r"lower|increase|decrease|reduce|adjust|change|write|force|ramp|throttle|turn|put|acknowledge|ack|resolve|"
    r"silence|clos|increas|decreas|reduc|chang|forc|disabl|enabl|isolat|rais"
)
_VERB = rf"(?:{CONTROL_VERBS})(?:e|es|s|ed|ing)?"
# "...should close the valve", "recommend to trip", "consider closing", "may want to reduce".
CONTROL_ADVICE = re.compile(
    rf"\b(?:should|must|need to|needs to|have to|recommend(?:ed)?(?: to)?|please|consider|"
    rf"(?:may|might) want to)\s+{_VERB}\b",
    re.IGNORECASE,
)
# Phrases that are operations whatever the grammar.
CONTROL_PHRASE = re.compile(
    r"\b(?:turn(?:ed|ing)?\s+(?:it\s+|them\s+)?(?:on|off)|shut(?:ting)?\s+(?:it\s+|them\s+)?(?:down|off|in)|"
    r"start(?:ing)?\s+up|put(?:ting)?\s+\S+(?:\s+\S+)?\s+(?:in|into)\s+(?:manual|auto))\b",
    re.IGNORECASE,
)
# In a check, a control verb after "and", "then" or a comma is a second instruction: "Check X and close it".
CHAINED_CONTROL = re.compile(rf"(?:\band\b|\bthen\b|,)\s+(?:then\s+)?{_VERB}\b", re.IGNORECASE)
IMPERATIVE_CONTROL = re.compile(
    rf"(?:^|[.!?]\s+)(?:{CONTROL_VERBS})e?\s+(?:the|a|an|this|that|all|it|them|down|off|on|up|valve|pump|"
    r"breaker|setpoint|heater|P\d|[A-Z]{2,}\d)",
    re.IGNORECASE,
)


def numbers_in_text(text: str) -> list[str]:
    return NUMBER.findall(text)


def _numbers_in(value: Any) -> Iterable[float]:
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, int | float):
        if math.isfinite(value):
            yield float(value)
    elif isinstance(value, str):
        for n in NUMBER.findall(value):
            yield float(n)
    elif isinstance(value, dict):
        for v in value.values():  # pyright: ignore[reportUnknownVariableType]
            yield from _numbers_in(v)
    elif isinstance(value, list):
        for v in value:  # pyright: ignore[reportUnknownVariableType]
            yield from _numbers_in(v)


def _tag_names_in(value: Any) -> Iterable[str]:
    """Tag names a tool result vouches for: `tag` fields and `top_tags` lists, never free text."""
    if isinstance(value, dict):
        for k, v in value.items():  # pyright: ignore[reportUnknownVariableType]
            if k == "tag" and isinstance(v, str):
                yield v
            elif k == "top_tags" and isinstance(v, list):
                yield from (t for t in v if isinstance(t, str))  # pyright: ignore[reportUnknownVariableType]
            yield from _tag_names_in(v)
    elif isinstance(value, list):
        for v in value:  # pyright: ignore[reportUnknownVariableType]
            yield from _tag_names_in(v)


def grounded(written: str, pool: Iterable[float]) -> bool:
    """Whether `written` (e.g. "412.5") is some number of the pool rounded to the decimals written."""
    decimals = len(written.split(".", 1)[1]) if "." in written else 0
    target = float(written)
    tolerance = 0.5 * 10.0**-decimals + 1e-9
    return any(abs(x - target) <= tolerance for x in pool)


def check_draft(draft: Draft, results: Sequence[ToolResult]) -> list[str]:
    """Every problem found; empty means the draft may reach an operator."""
    return check_grounding(draft, results) + check_advisory(draft)


def check_grounding(draft: Draft, results: Sequence[ToolResult]) -> list[str]:
    """Numbers, tags and sources that no successful tool result of this incident supports."""
    problems: list[str] = []
    ok = {r.id: r for r in results if r.ok}
    all_numbers = [x for r in ok.values() for x in _numbers_in(r.data)]
    known_tags = {t for r in ok.values() for t in _tag_names_in(r.data)}

    for i, ev in enumerate(draft.evidence):
        missing = [s for s in ev.sources if s not in ok]
        if missing:
            problems.append(f"evidence {i + 1} cites {missing}, which are not successful tool calls")
            continue
        cited = [x for s in ev.sources for x in _numbers_in(ok[s].data)]
        for n in numbers_in_text(ev.claim):
            if not grounded(n, cited):
                problems.append(f"evidence {i + 1}: the number {n} is not in its cited results {ev.sources}")

    free_text = [draft.summary, draft.cause.reasoning, draft.rule_out, *draft.checks]
    for text in free_text:
        for n in numbers_in_text(text):
            if not grounded(n, all_numbers):
                problems.append(f"the number {n} in {text[:60]!r} is not in any tool result")

    for tag in draft.tags:
        if tag not in known_tags:
            problems.append(f"tag {tag!r} does not appear in any tool result")
    return problems


def check_advisory(draft: Draft) -> list[str]:
    problems: list[str] = []
    for c in draft.checks:
        first = c.strip().split(" ", 1)[0].lower().strip(",.:;")
        if first not in CHECK_VERBS:
            problems.append(f"check {c[:60]!r} must start with one of {', '.join(CHECK_VERBS)}")
    if draft.cause.class_ == "possible_cyberattack" and not any(
        c.lower().startswith("escalate to ot security") for c in draft.checks
    ):
        problems.append('a possible cyberattack needs a check starting "Escalate to OT security"')
    texts = [
        draft.summary,
        draft.cause.reasoning,
        draft.rule_out,
        *draft.checks,
        *(e.claim for e in draft.evidence),
    ]
    for t in texts:
        if CONTROL_ADVICE.search(t) or CONTROL_PHRASE.search(t) or IMPERATIVE_CONTROL.search(t.strip()):
            problems.append(f"{t[:60]!r} reads as a control action; the copilot only suggests checks")
    for c in draft.checks:
        if CHAINED_CONTROL.search(c):
            problems.append(f"check {c[:60]!r} chains a control action; the copilot only suggests checks")
    return problems
