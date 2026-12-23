"""One call shape for every model: `complete(system, user, schema)` returns JSON text and token usage.

Two adapters (ADR 0019): the Anthropic Messages API through the official SDK (structured outputs, prompt
caching on the system prompt) and the OpenAI-compatible chat-completions protocol over httpx2, which vLLM,
SGLang, Ollama, llama.cpp and the hosted DeepSeek API all serve. Tool use is asked for as JSON, so a model
without native tool calling works the same.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Coroutine
from dataclasses import dataclass
from typing import Any, Protocol, TypeVar

import anthropic
import httpx2
from anthropic.types import OutputConfigParam
from pydantic import BaseModel

from grid_copilot.config import ModelProfile, Prices


class Usage(BaseModel):
    """Tokens of one call. `input_tokens` excludes cached input, which is counted apart."""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0


class LLMError(Exception):
    """The model could not give a usable answer: transport error, timeout, refusal or truncation. `usage`
    holds the tokens the call was billed for all the same, when the server said."""

    def __init__(self, message: str, usage: Usage | None = None) -> None:
        super().__init__(message)
        self.usage = usage or Usage()


def cost_usd(usage: Usage, prices: Prices) -> float:
    per_token = 1e-6
    return per_token * (
        usage.input_tokens * prices.input
        + usage.output_tokens * prices.output
        + usage.cache_read_tokens * prices.cache_read
        + usage.cache_write_tokens * prices.cache_write
    )


@dataclass(frozen=True)
class Completion:
    text: str
    usage: Usage


class LLM(Protocol):
    @property
    def model(self) -> str: ...

    def complete(self, system: str, user: str, schema: dict[str, Any], timeout_s: float) -> Completion: ...


T = TypeVar("T")


class _Deadline:
    """Runs one request at a time under a wall-clock limit. An HTTP client's own timeout restarts at every
    read, so a server that trickles keep-alive bytes never trips it. Cancelling an async request is what stops
    one mid-read and closes its connection; the event loop is kept so connections are reused."""

    def __init__(self) -> None:
        self._runner = asyncio.Runner()

    def run(self, request: Coroutine[Any, Any, T], timeout_s: float) -> T:
        try:
            return self._runner.run(asyncio.wait_for(request, timeout_s))
        except TimeoutError as e:
            raise LLMError(f"no complete answer within {timeout_s:.1f} s") from e


class AnthropicLLM:
    def __init__(self, profile: ModelProfile, transport: httpx2.AsyncBaseTransport | None = None) -> None:
        self._p = profile
        self._deadline = _Deadline()
        # No SDK retries: a retry would reuse the full per-call timeout and overrun the incident's deadline.
        # A failed call ends in the fallback; the next alarm tries again.
        self._client = anthropic.AsyncAnthropic(
            api_key=profile.api_key(),
            base_url=profile.base_url,
            max_retries=0,
            http_client=anthropic.DefaultAsyncHttpxClient(transport=transport) if transport else None,
        )
        c = self._client
        if c.api_key is None and c.auth_token is None and c.credentials is None:
            raise ValueError(
                f"model {profile.model}: no Anthropic credentials; set "
                f"{profile.api_key_env or 'ANTHROPIC_API_KEY'} or sign in with `ant auth login`"
            )

    @property
    def model(self) -> str:
        return self._p.model

    def complete(self, system: str, user: str, schema: dict[str, Any], timeout_s: float) -> Completion:
        output_config: OutputConfigParam = {"format": {"type": "json_schema", "schema": schema}}
        if self._p.effort:
            output_config["effort"] = self._p.effort
        request = self._client.with_options(timeout=timeout_s).messages.create(
            model=self._p.model,
            max_tokens=self._p.max_output_tokens,
            # The static instructions are the cacheable prefix; the incident's data goes in the user turn.
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": user}],
            output_config=output_config,
        )
        try:
            resp = self._deadline.run(request, timeout_s)
        # Not only APIError: credentials that expire or vanish while running raise the SDK's base error or a
        # TypeError.
        except (anthropic.AnthropicError, TypeError) as e:
            raise LLMError(f"anthropic: {type(e).__name__}: {e}") from e
        u = resp.usage
        usage = Usage(
            input_tokens=u.input_tokens,
            output_tokens=u.output_tokens,
            cache_read_tokens=u.cache_read_input_tokens or 0,
            cache_write_tokens=u.cache_creation_input_tokens or 0,
        )
        if resp.stop_reason != "end_turn":
            raise LLMError(f"anthropic: stop_reason {resp.stop_reason}", usage)
        text = "".join(b.text for b in resp.content if b.type == "text")
        return Completion(text=text, usage=usage)


# Not every server enforces the response format. A model may write its reasoning first (DeepSeek-style models
# behind a server without a reasoning parser), and often wraps the whole answer in a Markdown code fence.
# Nothing else is taken off.
THINKING = re.compile(r"\s*<think>.*?</think>", re.DOTALL)
CODE_FENCE = re.compile(r"\s*```(?:json)?\s*(.*?)\s*```\s*", re.DOTALL | re.IGNORECASE)


class OpenAICompatibleLLM:
    def __init__(self, profile: ModelProfile, transport: httpx2.AsyncBaseTransport | None = None) -> None:
        if not profile.base_url:
            raise ValueError(f"model {profile.model}: an openai_compatible profile needs base_url")
        self._p = profile
        key = profile.api_key()
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        self._deadline = _Deadline()
        self._http = httpx2.AsyncClient(base_url=profile.base_url, headers=headers, transport=transport)

    @property
    def model(self) -> str:
        return self._p.model

    def complete(self, system: str, user: str, schema: dict[str, Any], timeout_s: float) -> Completion:
        if self._p.json_mode == "schema":
            response_format: dict[str, Any] = {
                "type": "json_schema",
                "json_schema": {"name": "output", "schema": schema, "strict": True},
            }
        else:
            response_format = {"type": "json_object"}
            system = (
                f"{system}\n\nReply with one JSON object that matches this JSON Schema:\n{json.dumps(schema)}"
            )
        body = {
            "model": self._p.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "max_tokens": self._p.max_output_tokens,
            "temperature": 0,
            "response_format": response_format,
        }
        try:
            r = self._deadline.run(
                self._http.post("/chat/completions", json=body, timeout=timeout_s), timeout_s
            )
            r.raise_for_status()
            data = r.json()
            usage = _openai_usage(data.get("usage") or {})
            choice = data["choices"][0]
            text = choice["message"]["content"]
            finish = choice.get("finish_reason")
        except (httpx2.HTTPError, ValueError, KeyError, IndexError, TypeError, AttributeError) as e:
            raise LLMError(f"openai_compatible: {type(e).__name__}: {e}") from e
        if finish != "stop" or not isinstance(text, str):
            raise LLMError(f"openai_compatible: finish_reason {finish}", usage)
        return Completion(text=_answer(text), usage=usage)


def _answer(text: str) -> str:
    if thinking := THINKING.match(text):
        text = text[thinking.end() :].strip()
    fenced = CODE_FENCE.fullmatch(text)
    return fenced.group(1) if fenced else text


def _openai_usage(u: dict[str, Any]) -> Usage:
    prompt = int(u.get("prompt_tokens") or 0)
    # Cached prompt tokens: prompt_tokens_details (OpenAI, vLLM) or prompt_cache_hit_tokens (DeepSeek).
    details: dict[str, Any] = u.get("prompt_tokens_details") or {}
    cached = int(details.get("cached_tokens") or u.get("prompt_cache_hit_tokens") or 0)
    return Usage(
        input_tokens=max(prompt - cached, 0),
        output_tokens=int(u.get("completion_tokens") or 0),
        cache_read_tokens=cached,
    )


def make_llm(profile: ModelProfile) -> LLM:
    if profile.provider == "anthropic":
        return AnthropicLLM(profile)
    return OpenAICompatibleLLM(profile)
