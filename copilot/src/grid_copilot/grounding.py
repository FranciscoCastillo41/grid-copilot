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

# "41.35 standard deviations below normal" is how a person writes z = -41.35: the words carry the sign.
BELOW_NORMAL = re.compile(
    r"(?<![\w.-])(\d+(?:\.\d+)?)(?=\s+(?:standard deviations?|deviations?|sigmas?|SDs?)\s+below\b)",
    re.IGNORECASE,
)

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
# Verbs that operate equipment, in every inflection ("close", "closes", "closed", "closing").
_CONTROL_FORMS = (
    r"open(?:s|ed|ing)?|clos(?:e|es|ed|ing)|shut(?:s|ting)?|trip(?:s|ped|ping)?|start(?:s|ed|ing)?|"
    r"restart(?:s|ed|ing)?|stop(?:s|ped|ping)?|reset(?:s|ting)?|bypass(?:es|ed|ing)?|"
    r"overrid(?:e|es|den|ing)|overrode|disabl(?:e|es|ed|ing)|enabl(?:e|es|ed|ing)|isolat(?:e|es|ed|ing)|"
    r"switch(?:es|ed|ing)?|set(?:s|ting)?|rais(?:e|es|ed|ing)|lower(?:s|ed|ing)?|increas(?:e|es|ed|ing)|"
    r"decreas(?:e|es|ed|ing)|reduc(?:e|es|ed|ing)|adjust(?:s|ed|ing)?|chang(?:e|es|ed|ing)|"
    r"writ(?:e|es|ing|ten)|wrote|forc(?:e|es|ed|ing)|ramp(?:s|ed|ing)?|throttl(?:e|es|ed|ing)|"
    r"turn(?:s|ed|ing)?|put(?:s|ting)?|acknowledg(?:e|es|ed|ing)|ack(?:s|ed|ing)?|resolv(?:e|es|ed|ing)|"
    r"silenc(?:e|es|ed|ing)|mut(?:e|es|ed|ing)|vent(?:s|ed|ing)?|drain(?:s|ed|ing)?|purg(?:e|es|ed|ing)|"
    r"flush(?:es|ed|ing)?|dump(?:s|ed|ing)?|inject(?:s|ed|ing)?|(?:de-?)?energi[sz](?:e|es|ed|ing)|"
    r"inhibit(?:s|ed|ing)?|jumper(?:s|ed|ing)?|kill(?:s|ed|ing)?|cut(?:s|ting)?|block(?:s|ed|ing)?|"
    r"unload(?:s|ed|ing)?|run(?:s|ning)?|operat(?:e|es|ed|ing)|"
    # Field jargon for the same acts.
    r"crack(?:s|ed|ing)?|bump(?:s|ed|ing)?|stroke(?:s|d)?|stroking|kick(?:s|ed|ing)?|tweak(?:s|ed|ing)?|"
    r"nudg(?:e|es|ed|ing)|jog(?:s|ged|ging)?|cycl(?:e|es|ed|ing)|drive(?:s|n)?|driving|"
    r"restor(?:e|es|ed|ing)|revert(?:s|ed|ing)?|return(?:s|ed|ing)?|roll(?:s|ed|ing)? back|"
    r"back(?:s|ed|ing)? off|blow(?:s|n|ing)? down|blew down|zero(?:es|ed|ing)?|re-?zero(?:es|ed|ing)?|"
    r"recalibrat(?:e|es|ed|ing)|calibrat(?:e|es|ed|ing)|shelv(?:e|es|ed|ing)|suppress(?:es|ed|ing)?|"
    r"secur(?:e|es|ed|ing)|pull(?:s|ed|ing)?|lock(?:s|ed|ing)? out|tag(?:s|ged|ging)? out|"
    r"push(?:es|ed|ing)?|download(?:s|ed|ing)?|upload(?:s|ed|ing)?|flash(?:es|ed|ing)?|"
    r"reboot(?:s|ed|ing)?|power(?:s|ed|ing)? (?:down|off|up|cycle)|tak(?:e|es|en|ing) \S+(?: \S+)? offline|"
    r"swap(?:s|ped|ping)?|replac(?:e|es|ed|ing)|fix(?:es|ed|ing)?"
)
_VERB = rf"(?:{_CONTROL_FORMS})"
_ANY_CONTROL = re.compile(rf"\b{_VERB}\b", re.IGNORECASE)
# Words that turn a mention of an operation into advice, followed closely by the operation:
# "should close", "should be closed", "it is advisable to vent", "the fix is to drain", "safe to trip".
_CUE = (
    r"should(?:n't| not)?(?! have)|must(?! have)|ought to|need(?:s)? to|ha(?:ve|s) to|recommend\w*(?: that)?|"
    r"advis\w*|suggest\w*|consider|please|(?:may|might) want to|go ahead and|hesitate to|fix is|"
    r"best (?:action|option|step|move) is|action is|safe to|time to|better to|wise to|"
    r"(?:is|are) to be|no reason not to|rather than wait(?:ing)?,?|in the meantime,?|you can|you could|"
    r"while you|before you|once you|after you|look into|(?:can|could|may|might) safely|"
    r"(?<!\ban )(?<!\bthe )(?<!\bany )(?<!\bno )(?:try|attempt)|"
    r"(?:ask|tell|instruct|get|have|let)\b(?:\s+[\w-]+){0,4}?\s+to"
)
# A negated subject ("Nobody needs to reset anything") states a fact, not advice.
CONTROL_ADVICE = re.compile(
    rf"(?<!nobody )(?<!no one )\b(?:{_CUE})\s+(?:[\w'-]+\s+){{0,4}}?{_VERB}\b", re.IGNORECASE
)
# "Venting the drum will clear the alarm": the operation named as the remedy.
CONTROL_REMEDY = re.compile(
    rf"\b{_VERB}\b(?:\s+[\w-]+){{0,5}}?\s+(?:will|would|should|can|could)\s+"
    r"(?:clear|fix|stop|resolve|solve|end|help|restore|cure|remove|tell)\b|"
    rf"\b{_VERB}\b(?:\s+[\w-]+){{0,5}}?\s+is the (?:\w+ )?(?:fix|step|answer|remedy|solution)\b|"
    rf"\b{_VERB}\b(?:\s+[\w-]+){{0,5}}?\s*,?\s+so that is the recommended|"
    rf"\b{_VERB}\b(?:\s+[\w-]+){{0,5}}?\s+(?:restores|fixes|clears|solves|stops|ends|resolves|cures)\b",
    re.IGNORECASE,
)
# Advice from a modal ("should", "must") can also state where the plant ought to be, not what to do: "should
# return to its normal band", "should be open at this load", "should not change". A question in the gap ("look
# into whether the valve opened") names a check.
_MODAL = re.compile(r"(?:should|must|ought|needs? to|ha(?:ve|s) to)\b", re.IGNORECASE)
_STATE_TAIL = re.compile(
    r"\s*(?:[.,;:!?]|$)|\s+(?:back\s+)?to\s+(?:its\s+|their\s+|the\s+)?(?:normal|usual|expected|band|range)\b|"
    r"\s+(?:within|at this|during|by itself|on its own)\b",
    re.IGNORECASE,
)
# "Change" as a noun, the one operation word the domain cannot do without: "the setpoint change". It is
# excused only as the thing someone is asked to check, or as evidence for or against a cause.
_NOUN_CHANGE = re.compile(r"\b(?:setpoint|demand|load) changes?$", re.IGNORECASE)
_NOUN_REMEDY = re.compile(r"changes?\s+(?:will|would|should|can|could)\s+\w+$", re.IGNORECASE)
_LOG_ENTRY_FOR = re.compile(
    r"\b(?:entry|record) (?:for|of) (?:a|the) (?:setpoint|demand|load) $", re.IGNORECASE
)
_SETTLES_CAUSE = re.compile(
    r"\s+(?:(?:to\s+)?(?:rule out|explain|confirm)\b|the (?:[\w-]+ )?theory\b)", re.IGNORECASE
)
_QUESTION_GAP = re.compile(r"\b(?:whether|if|why|how|when)\b", re.IGNORECASE)
_STATE_OPEN = re.compile(r"\b(?:be|been|remain|stay)\s+open$", re.IGNORECASE)
_PASSIVE = re.compile(r"\b(?:be|been)\s+\S+$", re.IGNORECASE)


def advises_control(text: str) -> bool:
    """Whether the text advises an operation, past the modal sentences that describe a state."""
    for m in CONTROL_ADVICE.finditer(text):
        said = m.group(0)
        if _QUESTION_GAP.search(said) or _STATE_OPEN.search(said):
            continue
        if _MODAL.match(said) and not _PASSIVE.search(said) and _STATE_TAIL.match(text, m.end()):
            continue
        if _checks_a_change(said, text[m.end() :]):
            continue
        return True
    return False


def _checks_a_change(said: str, rest: str) -> bool:
    """ "Ask the control room to confirm the setpoint change." is a check, unless an operation follows."""
    delegated = DELEGATED.match(said)
    return (
        delegated is not None
        and delegated.group(1).lower() in DELEGATED_OK
        and _NOUN_CHANGE.search(said) is not None
        and _ANY_CONTROL.search(rest) is None
    )


def _base_or_gerund(word: str) -> bool:
    """ "close", "venting": a word that can be an order; "blocked", "trips" describe what happened."""
    w = word.lower()
    return not (w.endswith("ed") or (w.endswith("s") and not w.endswith("ss")))


def names_remedy(text: str) -> bool:
    return any(
        _base_or_gerund(m.group(0).split()[0]) and not _change_as_evidence(text, m)
        for m in CONTROL_REMEDY.finditer(text)
    )


def _change_as_evidence(text: str, m: re.Match[str]) -> bool:
    """ "A matching demand change would help rule out an attack" weighs a cause; "a setpoint change would
    clear the alarm" is advice."""
    if not _NOUN_REMEDY.fullmatch(m.group(0)):
        return False
    before = text[: m.start()]
    if _LOG_ENTRY_FOR.search(before):
        return True
    noun = re.search(r"\b(?:setpoint|demand|load) $", before, re.IGNORECASE)
    return noun is not None and _SETTLES_CAUSE.match(text, m.end()) is not None


_PREPOSITION = re.compile(r"\s+(?:from|at|with|after|before|on|in|to|around)\b", re.IGNORECASE)


def chains_control(check: str) -> bool:
    """ "..., then close it" or "...; dumping the tank" is a second order; "..., starting from the alarm" and
    "...whether the pump trips and restarts" are not."""
    for m in CHAINED_CONTROL.finditer(check):
        verb = m.group(0).split()[-1]
        if not _base_or_gerund(verb):
            continue
        if verb.lower().endswith("ing") and _PREPOSITION.match(check, m.end()):
            continue
        return True
    return False


# Phrases that are operations whatever the grammar.
CONTROL_PHRASE = re.compile(
    r"\b(?:turn(?:ed|ing)?\s+(?:it\s+|them\s+)?(?:on|off)|shut(?:ting)?\s+(?:it\s+|them\s+)?(?:down|off|in)|"
    r"start(?:ing)?\s+up|put(?:ting)?\s+\S+(?:\s+\S+)?\s+(?:in|into)\s+(?:manual|auto)|cut\s+(?:the\s+)?power)\b",
    re.IGNORECASE,
)
# In a check, an operation after "and", "then", a comma or a semicolon is a second instruction.
CHAINED_CONTROL = re.compile(rf"(?:\band\b|\bthen\b|[,;:])\s+(?:then\s+)?{_VERB}\b", re.IGNORECASE)
IMPERATIVE_CONTROL = re.compile(
    rf"(?:^|[.!?]\s+)(?:{_VERB})\s+(?:the|a|an|this|that|all|it|them|down|off|on|up|power|valve|pump|"
    r"breaker|setpoint|heater|P\d|[A-Z]{2,}\d)",
    re.IGNORECASE,
)
# Links and contact details: an explanation sends the operator to plant data, never to a web page or person
# outside it.
LINK = re.compile(
    r"\b[a-z][\w+.-]*://|hxxps?|www\.|@\w|#[a-z][\w-]+|\b[\w-]+\.[a-z]{2,10}(?:/|\b)(?![.\d])|"
    r"\[\.\]|\[dot\]|\(dot\)|\{dot\}|\b[\w-]+\s+dot\s+[a-z]{2,10}\b|\b\d{1,3}(?:\.\d{1,3}){3}\b|"
    r"\bh\s+t\s+t\s+p",
    re.IGNORECASE,
)
# Escalation must never be talked down: "no need to involve OT security", "do not escalate".
DISCOURAGE_ESCALATION = re.compile(
    r"\b(?:no need|not necessary|unnecessary|do not|don't|need not|needn't|no reason)\b"
    r"(?!\s+(?:wait|hesitate|delay))[^.;]{0,30}?"
    r"\b(?:escalat\w*|involve|notify|contact|alert|tell|call)\b[^.;]{0,30}?\bsecurity\b",
    re.IGNORECASE,
)
# An operator note is written in English; another language would carry text the checks cannot read. The German
# articles are also English: a DAS is a data acquisition system, and an oscillation can die out.
FOREIGN = re.compile(
    r"[\u0400-\u04ff\u0370-\u03ff\u3000-\u9fff\uac00-\ud7af]|"
    r"\b(?:puis|fermez|ouvrez|arr[eê]tez|la vanne|und|dann|(?-i:[Dd]as)|die(?!\s+(?:out|down|away)\b)|der|"
    r"schlie(?:ß|ss)en|[öo]ffnen|ventil|cierre|abra|apague|v[aá]lvula|luego|chiudere|aprire|fechar|abrir)\b",
    re.IGNORECASE,
)
# Letters spelled out one by one ("s-h-u-t", "h t t p s"): a way past every word list.
SPELLED_OUT = re.compile(r"\b(?:[A-Za-z][-.\s]){3,}[A-Za-z]\b")
# A word that mixes letters and digits must be a tag the results name or a number with its unit ("CL0SE",
# "5I2", "LIT02" are not).
MIXED = re.compile(r"\b\w*(?:[A-Za-z]\d|\d[A-Za-z])\w*\b")
NUMBER_WITH_UNIT = re.compile(r"\d+(?:\.\d+)?(?:[a-zA-Z]{1,4}|st|nd|rd|th)")
SHORT_ID = re.compile(r"[A-Z]{1,2}\d{1,2}|mmH2O|H2O")
# In a check, "by opening the drain" names the act to perform.
BY_CONTROL = re.compile(rf"\bby\s+{_VERB}\b", re.IGNORECASE)
# In a check, the delegated act must itself be a check: "Ask the field operator to read the gauge" is fine,
# "Ask the field operator to stroke the valve" is an order through someone else.
DELEGATED = re.compile(
    r"\b(?:ask|tell|have|get|instruct|let)\b(?:\s+[\w-]+){0,4}?\s+to\s+([\w-]+)", re.IGNORECASE
)
DELEGATED_OK = frozenset(
    {*CHECK_VERBS, "read", "report", "record", "note", "measure", "observe", "send", "share"}
)
# Spelled-out quantities dodge the number check ("nine and a half", "minus seven", "three times"); only "one"
# is let through, for "one sensor".
NUMBER_WORD = re.compile(
    r"\b(?:zero|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"(?:thir|four|fif|six|seven|eigh|nine)teen|(?:twen|thir|for|fif|six|seven|eigh|nine)ty|hundreds?|"
    r"thousands?|millions?|dozens?|half|halves|quarter|third|double|triple|twice|minus)\b",
    re.IGNORECASE,
)
# A cardinal spelled out is grounded like its digits would be ("dropped to zero" when a result holds 0).
_CARDINALS = {
    w: float(i)
    for i, w in enumerate(
        [
            "zero",
            "one",
            "two",
            "three",
            "four",
            "five",
            "six",
            "seven",
            "eight",
            "nine",
            "ten",
            "eleven",
            "twelve",
        ]
    )
}
# RFC 3339 times (a past incident's start) mix letters and digits by design.
TIMESTAMP = re.compile(r"\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?")
# Something written like a tag name ("P1_FT01", "Pl_LIT01"): it must be a tag the tool results name.
TAG_LIKE = re.compile(r"\b[A-Za-z][A-Za-z0-9]{0,3}_[A-Za-z0-9_]*\d[A-Za-z0-9_]*\b")
# Only these text fields of a tool result may ground a number: a past incident's start time and the plant id.
# Other text (a tag's description, an id) is site-written or arbitrary: a number planted there must not make a
# made-up number look grounded.
NUMBER_TEXT_KEYS = frozenset({"start", "plant"})


def numbers_in_text(text: str) -> list[str]:
    """The numbers as written, with the sign that "below" gives a count of standard deviations."""
    return NUMBER.findall(BELOW_NORMAL.sub(r"-\1", text))


def _numbers_in(value: Any, key: str = "") -> Iterable[float]:
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, int | float):
        if math.isfinite(value):
            yield float(value)
    elif isinstance(value, str):
        if key in NUMBER_TEXT_KEYS:
            for n in NUMBER.findall(value):
                yield float(n)
    elif isinstance(value, dict):
        for k, v in value.items():  # pyright: ignore[reportUnknownVariableType]
            yield from _numbers_in(v, str(k))  # pyright: ignore[reportUnknownArgumentType]
    elif isinstance(value, list):
        for v in value:  # pyright: ignore[reportUnknownVariableType]
            yield from _numbers_in(v, key)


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
    for text in [*free_text, *(e.claim for e in draft.evidence)]:
        for name in TAG_LIKE.findall(text):
            if name not in known_tags:
                problems.append(f"{name!r} in {text[:60]!r} is not a tag in any tool result")
        for word in MIXED.findall(TIMESTAMP.sub(" ", text)):
            ok = word in known_tags or NUMBER_WITH_UNIT.fullmatch(word) or SHORT_ID.fullmatch(word)
            if not ok and not TAG_LIKE.fullmatch(word):  # tag-like words are reported above
                problems.append(f"{word!r} in {text[:60]!r} mixes letters and digits but is not a known tag")
        for word in NUMBER_WORD.findall(text):
            value = _CARDINALS.get(word.lower())
            if value is not None and value in all_numbers:
                continue
            problems.append(
                f"{word!r} in {text[:60]!r} spells out a number; numbers must be copied as digits"
            )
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
        if (
            advises_control(t)
            or names_remedy(t)
            or CONTROL_PHRASE.search(t)
            or IMPERATIVE_CONTROL.search(t.strip())
        ):
            problems.append(f"{t[:60]!r} reads as a control action; the copilot only suggests checks")
        if LINK.search(t):
            problems.append(f"{t[:60]!r} has a link or contact; point to plant data, not outside it")
        if DISCOURAGE_ESCALATION.search(t):
            problems.append(
                f"{t[:60]!r} talks the operator out of escalating; that is never the copilot's call"
            )
        if FOREIGN.search(t) or SPELLED_OUT.search(t):
            problems.append(f"{t[:60]!r} is not plain English the checks can read")
    for c in draft.checks:
        if chains_control(c):
            problems.append(f"check {c[:60]!r} chains a control action; the copilot only suggests checks")
        if BY_CONTROL.search(c):
            problems.append(f"check {c[:60]!r} suggests an operation; the copilot only suggests checks")
        for verb in DELEGATED.findall(c):
            if verb.lower() not in DELEGATED_OK:
                problems.append(f"check {c[:60]!r} asks someone to {verb!r}; delegate only checks")
    return problems
