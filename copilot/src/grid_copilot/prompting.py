"""Prompts are versioned files in `copilot/prompts/`; untrusted data reaches a model only in data blocks."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "prompts"
ROLES = ("triage", "investigator", "explainer")


@dataclass(frozen=True)
class Prompts:
    system: str
    roles: dict[str, str]
    repair: str
    sha256: str

    def system_for(self, role: str) -> str:
        """The static, cacheable prefix of a role's request."""
        return f"{self.system}\n\n{self.roles[role]}"


def load_prompts(directory: Path = PROMPTS_DIR) -> Prompts:
    names = ["system", *ROLES, "repair"]
    texts = {n: (directory / f"{n}.md").read_text() for n in names}
    digest = hashlib.sha256()
    for n in names:
        digest.update(f"{n}\0{texts[n]}\0".encode())
    return Prompts(
        system=texts["system"].strip(),
        roles={r: texts[r].strip() for r in ROLES},
        repair=texts["repair"].strip(),
        sha256=digest.hexdigest(),
    )


def data_block(source: str, payload: object) -> str:
    """One untrusted value as JSON inside a delimited block. JSON escapes quotes and control characters, and
    every `<` becomes `\\u003c`, so nothing inside can close the block or open another one."""
    body = json.dumps(payload, sort_keys=True, ensure_ascii=False).replace("<", "\\u003c")
    return f'<data source="{source}">\n{body}\n</data>'
