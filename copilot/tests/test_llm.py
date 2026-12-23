"""The two model adapters, against recorded wire shapes (no network)."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import anthropic
import httpx2
import pytest

from grid_copilot.config import ModelProfile
from grid_copilot.explanation import Draft, Plan, Triage, wire_schema
from grid_copilot.llm import AnthropicLLM, LLMError, OpenAICompatibleLLM, Usage, cost_usd
from tests.conftest import PRICES

Handler = Callable[[httpx2.Request], httpx2.Response]
SCHEMA = wire_schema(Triage)
UNSUPPORTED = {
    "minLength",
    "maxLength",
    "minItems",
    "maxItems",
    "pattern",
    "uniqueItems",
    "minimum",
    "maximum",
}


def _walk(node: Any) -> list[dict[str, Any]]:
    if isinstance(node, dict):
        return [node, *(x for v in node.values() for x in _walk(v))]  # pyright: ignore[reportUnknownVariableType]
    if isinstance(node, list):
        return [x for v in node for x in _walk(v)]  # pyright: ignore[reportUnknownVariableType]
    return []


@pytest.mark.parametrize("model", [Draft, Triage, Plan])
def test_wire_schemas_are_closed_and_fully_required(model: type[Draft | Triage | Plan]) -> None:
    for node in _walk(wire_schema(model)):
        assert not UNSUPPORTED & node.keys()
        if node.get("type") == "object" and "properties" in node:
            assert node["additionalProperties"] is False
            assert node["required"] == sorted(node["properties"])


def test_wire_schemas_say_the_limits_the_answer_is_checked_against() -> None:
    draft = wire_schema(Draft)["properties"]
    assert "at most 600 characters" in draft["summary"]["description"]
    assert "at most 5 items" in draft["checks"]["description"]
    assert "at most 200 characters" in draft["checks"]["items"]["description"]
    assert "at most 300 characters" in wire_schema(Triage)["properties"]["reason"]["description"]


def _profile(**kw: Any) -> ModelProfile:
    base: dict[str, Any] = {
        "provider": "openai_compatible",
        "model": "m",
        "base_url": "http://model.test/v1",
        "max_output_tokens": 100,
        "timeout_s": 5,
        "prices": PRICES,
    }
    return ModelProfile.model_validate(base | kw)


def _openai(handler: Handler, **kw: Any) -> OpenAICompatibleLLM:
    return OpenAICompatibleLLM(_profile(**kw), transport=httpx2.MockTransport(handler))


def _chat(content: str, finish: str = "stop", usage: dict[str, Any] | None = None) -> httpx2.Response:
    return httpx2.Response(
        200,
        json={"choices": [{"message": {"content": content}, "finish_reason": finish}], "usage": usage or {}},
    )


def test_openai_compatible_sends_a_json_schema_and_reads_usage() -> None:
    sent: list[dict[str, Any]] = []

    def handler(req: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(req.content))
        usage = {
            "prompt_tokens": 1200,
            "completion_tokens": 80,
            "prompt_tokens_details": {"cached_tokens": 1000},
        }
        return _chat('{"ok": true}', usage=usage)

    out = _openai(handler).complete("sys", "user", SCHEMA, 5)
    assert out.text == '{"ok": true}'
    assert out.usage == Usage(input_tokens=200, output_tokens=80, cache_read_tokens=1000)
    body = sent[0]
    assert body["response_format"]["json_schema"]["schema"] == SCHEMA
    assert body["messages"] == [{"role": "system", "content": "sys"}, {"role": "user", "content": "user"}]
    assert body["temperature"] == 0


def test_json_object_mode_puts_the_schema_in_the_prompt_and_reads_deepseek_cache() -> None:
    sent: list[dict[str, Any]] = []

    def handler(req: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(req.content))
        return _chat("{}", usage={"prompt_tokens": 50, "completion_tokens": 5, "prompt_cache_hit_tokens": 40})

    out = _openai(handler, json_mode="object").complete("sys", "user", SCHEMA, 5)
    assert sent[0]["response_format"] == {"type": "json_object"}
    assert json.dumps(SCHEMA) in sent[0]["messages"][0]["content"]
    assert out.usage.cache_read_tokens == 40
    assert out.usage.input_tokens == 10


@pytest.mark.parametrize(
    "response",
    [
        httpx2.Response(500, text="boom"),
        _chat("{}", finish="length"),
        httpx2.Response(200, text="not json"),
        httpx2.Response(200, json={"choices": []}),
    ],
)
def test_openai_compatible_failures_are_llm_errors(response: httpx2.Response) -> None:
    with pytest.raises(LLMError):
        _openai(lambda _: response).complete("s", "u", SCHEMA, 5)


def test_openai_compatible_needs_a_base_url() -> None:
    with pytest.raises(ValueError, match="base_url"):
        OpenAICompatibleLLM(_profile(base_url=None))


def _anthropic(handler: Handler) -> AnthropicLLM:
    llm = AnthropicLLM(_profile(provider="anthropic", base_url=None, model="claude-haiku-5-5", effort="low"))
    llm._client = anthropic.Anthropic(  # pyright: ignore[reportPrivateUsage]
        api_key="test",
        max_retries=0,
        http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler)),
    )
    return llm


def _message(stop: str = "end_turn") -> httpx2.Response:
    return httpx2.Response(
        200,
        json={
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": "claude-haiku-5-5",
            "content": [{"type": "text", "text": '{"ok": true}'}],
            "stop_reason": stop,
            "stop_sequence": None,
            "usage": {
                "input_tokens": 30,
                "output_tokens": 12,
                "cache_read_input_tokens": 900,
                "cache_creation_input_tokens": 0,
            },
        },
    )


def test_anthropic_caches_the_system_prompt_and_asks_for_structured_output() -> None:
    sent: list[dict[str, Any]] = []

    def handler(req: httpx2.Request) -> httpx2.Response:
        sent.append(json.loads(req.content))
        return _message()

    out = _anthropic(handler).complete("sys", "user", SCHEMA, 5)
    body = sent[0]
    assert body["system"] == [{"type": "text", "text": "sys", "cache_control": {"type": "ephemeral"}}]
    assert body["output_config"] == {"format": {"type": "json_schema", "schema": SCHEMA}, "effort": "low"}
    assert body["model"] == "claude-haiku-5-5"
    assert out.text == '{"ok": true}'
    assert out.usage == Usage(input_tokens=30, output_tokens=12, cache_read_tokens=900)


@pytest.mark.parametrize(
    "response", [_message(stop="max_tokens"), _message(stop="refusal"), httpx2.Response(529)]
)
def test_anthropic_failures_are_llm_errors(response: httpx2.Response) -> None:
    with pytest.raises(LLMError):
        _anthropic(lambda _: response).complete("s", "u", SCHEMA, 5)


def test_cost_uses_every_token_kind() -> None:
    u = Usage(
        input_tokens=1_000_000, output_tokens=1_000_000, cache_read_tokens=1_000_000, cache_write_tokens=0
    )
    assert cost_usd(u, PRICES) == pytest.approx(1.0 + 5.0 + 0.1)
