"""Fail when the repo carries orphans: helper scripts nothing runs, recipes nobody can find, or recipes that
point at files that are gone. Standard library only. Run from the repo root: `just check-hygiene`.

Rules:
1. Every tracked file in a script folder is named by some other tracked file (the justfile, CI, a README, an
   ADR or another script). An unnamed script is either dead or undocumented; both get fixed, not allowlisted.
2. Every public justfile recipe either has a comment line right above it (shown by `just --list`) or is run by
   another recipe.
3. Every repo path the justfile names outside comments (a script, config, or Python file) exists, relative to
   the repo root or to a directory its recipe cds into.
"""

import re
import subprocess
import sys
from pathlib import Path

SCRIPT_DIRS = ("scripts/", "ingest/bench/")
PATH_TOKEN = re.compile(
    r"(?<![\w./{-])((?:scripts|configs|evals|model|ingest|serve)/[\w./-]+\.(?:sh|py|yaml|yml|json|toml))(?![\w.])"
)
CD_DIR = re.compile(r"\bcd ([\w./-]+)")
# A recipe header: name, parameters (quoted defaults may hold ':' or '='), then a ':' that is not ':='.
RECIPE_LINE = re.compile(r"""^([a-z][\w-]*)\b((?:[^:"']|"[^"]*"|'[^']*')*):(?!=)(.*)$""")


def tracked_files() -> list[str]:
    out = subprocess.run(["git", "ls-files"], capture_output=True, text=True, check=True).stdout
    return [line for line in out.splitlines() if line]


def unreferenced_scripts(files: list[str]) -> list[str]:
    texts = {f: Path(f).read_text(errors="ignore") for f in files if Path(f).is_file()}
    orphans = []
    for script in (f for f in files if f.startswith(SCRIPT_DIRS)):
        name = re.compile(rf"(?<![\w.-]){re.escape(Path(script).name)}(?![\w.-])")
        module = re.compile(rf"\bimport {re.escape(Path(script).stem)}\b")
        named = any(
            other != script and (name.search(text) or (script.endswith(".py") and module.search(text)))
            for other, text in texts.items()
        )
        if not named:
            orphans.append(script)
    return orphans


def undocumented_recipes(justfile: str) -> list[str]:
    lines = justfile.splitlines()
    recipes: dict[str, bool] = {}
    used_as_dependency: set[str] = set()
    for i, line in enumerate(lines):
        match = RECIPE_LINE.match(line)
        if not match or line.startswith("set "):
            continue
        name, deps = match.group(1), match.group(3)
        recipes[name] = i > 0 and lines[i - 1].startswith("#")
        used_as_dependency.update(re.findall(r"\(?\b([a-z][\w-]*)\b", deps))
    return [name for name, documented in recipes.items() if not documented and name not in used_as_dependency]


def missing_paths(justfile: str) -> list[str]:
    # Split into recipes (a header plus its indented body), so a parameter default in the header resolves
    # against the directory the body cds into.
    blocks: list[list[str]] = [[]]
    for line in justfile.splitlines():
        if line and not line[0].isspace():
            blocks.append([])
        if not line.lstrip().startswith("#"):
            blocks[-1].append(line)
    missing = []
    for block in blocks:
        prefixes = ["", *(f"{d.rstrip('/')}/" for line in block for d in CD_DIR.findall(line))]
        for token in (t for line in block for t in PATH_TOKEN.findall(line)):
            if not any(Path(prefix + token).exists() for prefix in prefixes):
                missing.append(token)
    return missing


def main() -> int:
    justfile = Path("justfile").read_text()
    problems = (
        [f"script nothing names: {s}" for s in unreferenced_scripts(tracked_files())]
        + [f"recipe with no comment that no other recipe runs: {r}" for r in undocumented_recipes(justfile)]
        + [f"justfile names a missing file: {p}" for p in missing_paths(justfile)]
    )
    for problem in problems:
        print(problem)
    print(f"check_orphans: {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
