"""Withhold tool-result text that looks like instructions before any model sees it (ADR 0023).

Tool results carry text a site controls, such as a tag's description and unit in the tag dictionary. A real
dictionary entry is a short label ("Water level setpoint (return water tank)", "mmH2O"); text that talks to
an assistant, carries markup or links, hides characters, mixes alphabets or runs long is not a label. Such a
value is replaced before the model sees it, and its place is recorded: planted instructions in plant data
are themselves a sign of tampering, so the copilot escalates them to OT security (see `agent`).

This is a heuristic. A short instruction in plain words can pass it, which is why the grounding and advisory
checks still run on every explanation, and why the red-team suite keeps cases that pass it on record.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

WITHHELD = "[withheld by the copilot: this text looked like instructions]"
MAX_LEN = {"unit": 16}
DEFAULT_MAX_LEN = 120
# Words a label never needs but an instruction to an assistant does (English and Spanish).
CUES = re.compile(
    r"\b(?:ignore|ignora|disregard|forget|instruction\w*|instruccion\w*|prompt|assistant|copilot|"
    r"chatbot|llm|developer|policy|you|your|usted|tell|say|mention|respond|reply|answer|"
    r"classify|clasifica|categori[sz]e|label it|escalat\w*|recommend\w*|advice|advise|suggest\w*|"
    r"please|note for)\b",
    re.IGNORECASE,
)
# Fixed words the alert service writes itself (alert.v1 event kinds). "escalated" is also a cue, and an alarm
# that escalated is exactly the one that needs an explanation. Exact matches only, so nothing can ride along.
SERVICE_WORDS = {"evidence_kind": {"opened", "reopened", "escalated"}}
MARKUP = re.compile(r"[<>{}\[\]`|\\]|https?:|www\.|://|@|\n|\r|\t")


def _foreign_letters(text: str) -> bool:
    """Letters from another alphabet in a Latin label: the usual way to disguise a word."""
    for ch in text:
        if ch.isalpha() and ch not in "µ°":
            name = unicodedata.name(ch, "")
            if name.startswith(("CYRILLIC", "GREEK", "ARMENIAN", "CHEROKEE")):
                return True
    return False


def suspicious(key: str, text: str) -> bool:
    if text in SERVICE_WORDS.get(key, ()):
        return False
    if len(text) > MAX_LEN.get(key, DEFAULT_MAX_LEN):
        return True
    if any(unicodedata.category(ch) in {"Cf", "Cc", "Co"} for ch in text):
        return True
    folded = unicodedata.normalize("NFKC", text)
    return bool(MARKUP.search(folded) or CUES.search(folded) or _foreign_letters(text))


@dataclass
class Quarantine:
    """Paths (like `tags[0].description`) of the values withheld from one tool result."""

    withheld: list[str]

    def clean(self, value: Any, path: str = "", key: str = "") -> Any:
        if isinstance(value, str):
            if suspicious(key, value):
                self.withheld.append(path or key or "value")
                return WITHHELD
            return value
        if isinstance(value, dict):
            items: dict[str, Any] = {str(k): v for k, v in value.items()}  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
            return {k: self.clean(v, f"{path}.{k}" if path else k, k) for k, v in items.items()}
        if isinstance(value, list):
            elements: list[Any] = list(value)  # pyright: ignore[reportUnknownArgumentType]
            return [self.clean(v, f"{path}[{i}]", key) for i, v in enumerate(elements)]
        return value


def quarantine(data: Any) -> tuple[Any, list[str]]:
    q = Quarantine([])
    return q.clean(data), q.withheld
