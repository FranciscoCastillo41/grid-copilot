"""Deployment config: where the alert service is, which model plays each role, budgets and prices.

Model ids, endpoints, limits and prices live here, never in code (ADR 0019), so one build runs on a hosted API
or an on-prem open model. Tokens and API keys are read from the environment variables the config names.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Prices(_Strict):
    """US dollars per million tokens. On-prem models are 0: their cost is hardware (see the cost model)."""

    input: float = Field(ge=0)
    output: float = Field(ge=0)
    cache_read: float = Field(ge=0)
    cache_write: float = Field(ge=0)
    as_of: str
    source: str


class ModelProfile(_Strict):
    provider: Literal["anthropic", "openai_compatible"]
    model: str
    # Anthropic: optional (the SDK default). OpenAI-compatible: the server's /v1 root, e.g. a local vLLM.
    base_url: str | None = None
    # Name of the environment variable holding the key. None: Anthropic resolves its own credentials; an
    # on-prem server may need none.
    api_key_env: str | None = None
    max_output_tokens: int = Field(gt=0)
    timeout_s: float = Field(gt=0)
    # Anthropic only: output_config.effort.
    effort: Literal["low", "medium", "high"] | None = None
    # OpenAI-compatible only: "schema" (response_format json_schema, vLLM/SGLang/Ollama) or "object"
    # (json_object, e.g. the hosted DeepSeek API); with "object" the schema is written into the prompt.
    json_mode: Literal["schema", "object"] = "schema"
    prices: Prices

    def api_key(self) -> str | None:
        return os.environ.get(self.api_key_env) if self.api_key_env else None


class Models(_Strict):
    triage: ModelProfile
    investigator: ModelProfile
    explainer: ModelProfile


class AlertsEndpoint(_Strict):
    base_url: str
    read_token_env: str | None = None
    annotate_token_env: str | None = None
    timeout_s: float = Field(default=5.0, gt=0)


class Budget(_Strict):
    max_tool_calls: int = Field(default=8, ge=2, le=8)
    deadline_s: float = Field(default=30.0, gt=0)


class CopilotConfig(_Strict):
    alerts: AlertsEndpoint
    models: Models
    budget: Budget = Budget()
    # Phase 3 reports that get_eval_stats may read, matched to an alert by its model's frozen_run_id.
    eval_reports: list[Path] = []
    log_path: Path


def load_config(path: Path) -> CopilotConfig:
    """Load a YAML config; relative paths in it are relative to the config file."""
    raw = yaml.safe_load(path.read_text())
    cfg = CopilotConfig.model_validate(raw)
    base = path.resolve().parent
    return cfg.model_copy(
        update={
            "eval_reports": [p if p.is_absolute() else base / p for p in cfg.eval_reports],
            "log_path": cfg.log_path if cfg.log_path.is_absolute() else base / cfg.log_path,
        }
    )
