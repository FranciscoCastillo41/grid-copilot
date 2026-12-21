---
paths:
  - "**/*.py"
  - "**/pyproject.toml"
---
# Python

- Python 3.12+, managed with `uv` (never pip). One workspace (ADR 0022): deps in each package's `pyproject.toml`, one root `uv.lock` committed.
- `ruff format` + `ruff check` (rules: E, F, I, B, UP, SIM, RUF, N, PT, NPY, PD) and `pyright` in strict mode. No `# type: ignore` without a reason.
- Full type hints on public functions. Configs are `pydantic` models loaded from YAML, never dicts passed around.
- Dataframes: `polars` (lazy where possible). No pandas in new code unless a library requires it.
- No module-level side effects; entry points live in `__main__.py` or a `cli.py` using `typer`.
- Logging via `structlog`/`logging`, never `print` in library code.
- Tests: `pytest`, `hypothesis` for invariants, fixtures under `tests/fixtures/`. Any randomness takes an explicit seed.
