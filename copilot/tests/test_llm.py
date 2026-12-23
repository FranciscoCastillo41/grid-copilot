"""The two model adapters, against recorded wire shapes (no network)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import anthropic
import httpx2
import pytest

from grid_copilot.config import ModelProfile
from grid_copilot.explanation import Draft, Plan, Triage, wire_schema
from grid_copilot.llm import LLM, AnthropicLLM, LLMError, OpenAICompatibleLLM, Usage, cost_usd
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


@pytest.fixture(autouse=True)
def anthropic_key(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A test key, and no credentials of the machine the tests run on."""
    for name in ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE", "ANTHROPIC_CONFIG_DIR", "ANTHROPIC_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")


def _anthropic(handler: Handler) -> AnthropicLLM:
    profile = _profile(provider="anthropic", base_url=None, model="claude-haiku-5-5", effort="low")
    return AnthropicLLM(profile, transport=httpx2.MockTransport(handler))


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
        input_tokens=1_000_000,
        output_tokens=1_000_000,
        cache_read_tokens=1_000_000,
        cache_write_tokens=1_000_000,
    )
    assert cost_usd(u, PRICES) == pytest.approx(1.0 + 5.0 + 0.1 + 1.25)


def test_anthropic_counts_cache_writes() -> None:
    body = json.loads(_message().content)
    body["usage"]["cache_creation_input_tokens"] = 700
    out = _anthropic(lambda _: httpx2.Response(200, json=body)).complete("s", "u", SCHEMA, 5)
    assert out.usage.cache_write_tokens == 700


@pytest.mark.parametrize(
    ("make", "response"),
    [
        (_openai, _chat("{}", finish="length", usage={"prompt_tokens": 30, "completion_tokens": 12})),
        (_openai, _chat("", finish="content_filter", usage={"prompt_tokens": 30, "completion_tokens": 12})),
        (_anthropic, _message(stop="max_tokens")),
        (_anthropic, _message(stop="refusal")),
    ],
)
def test_a_truncated_or_refused_answer_reports_the_tokens_it_cost(
    make: Callable[[Handler], LLM], response: httpx2.Response
) -> None:
    with pytest.raises(LLMError) as e:
        make(lambda _: response).complete("s", "u", SCHEMA, 5)
    assert (e.value.usage.input_tokens, e.value.usage.output_tokens) == (30, 12)


@pytest.mark.parametrize(("make", "reply"), [(_openai, _chat("{}")), (_anthropic, _message())])
def test_the_calls_timeout_reaches_the_http_client(
    make: Callable[[Handler], LLM], reply: httpx2.Response
) -> None:
    seen: list[float] = []

    def handler(req: httpx2.Request) -> httpx2.Response:
        seen.append(req.extensions["timeout"]["read"])
        return reply

    make(handler).complete("s", "u", SCHEMA, 3.5)
    assert seen == [3.5]


class Trickle(httpx2.AsyncByteStream):
    """Keep-alive newlines every 10 ms for 2 s, then the answer: no single read is ever slow."""

    def __init__(self, answer: bytes) -> None:
        self._answer = answer

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for _ in range(200):
            await asyncio.sleep(0.01)
            yield b"\n"
        yield self._answer


@pytest.mark.parametrize(("make", "reply"), [(_openai, _chat("{}")), (_anthropic, _message())])
def test_a_trickling_server_cannot_outlast_the_deadline(
    make: Callable[[Handler], LLM], reply: httpx2.Response
) -> None:
    def handler(_: httpx2.Request) -> httpx2.Response:
        headers = {"content-type": "application/json"}
        return httpx2.Response(200, headers=headers, stream=Trickle(reply.content))

    with pytest.raises(LLMError, match="no complete answer within"):
        make(handler).complete("s", "u", SCHEMA, 0.1)


def test_a_failed_anthropic_call_is_not_retried() -> None:
    calls: list[str] = []

    def handler(req: httpx2.Request) -> httpx2.Response:
        calls.append(req.url.path)
        return httpx2.Response(529)

    with pytest.raises(LLMError):
        _anthropic(handler).complete("s", "u", SCHEMA, 5)
    assert len(calls) == 1


def test_missing_anthropic_credentials_stop_the_start_with_a_clear_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    with pytest.raises(ValueError, match="no Anthropic credentials; set ANTHROPIC_API_KEY"):
        AnthropicLLM(_profile(provider="anthropic", base_url=None))


def test_credentials_that_fail_while_running_are_an_llm_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def expired(**_: object) -> Any:
        raise anthropic.CredentialsError("login expired")

    llm = _anthropic(lambda _: _message())
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    clients = {
        "login expired": anthropic.AsyncAnthropic(credentials=expired, max_retries=0),
        "Could not resolve authentication": anthropic.AsyncAnthropic(max_retries=0),
    }
    for message, client in clients.items():
        llm._client = client  # pyright: ignore[reportPrivateUsage]
        with pytest.raises(LLMError, match=message):
            llm.complete("s", "u", SCHEMA, 5)


@pytest.mark.parametrize("json_mode", ["object", "schema"])
@pytest.mark.parametrize(
    "text",
    [
        '```json\n{"a": 1}\n```',
        '```\n{"a": 1}```\n',
        '{"a": 1}',
        '<think>\nIs it {"a": 2}?\n</think>\n\n{"a": 1}',
        '<think></think>```json\n{"a": 1}\n```',
    ],
)
def test_the_answer_is_taken_out_of_a_code_fence_and_after_the_reasoning(text: str, json_mode: str) -> None:
    out = _openai(lambda _: _chat(text), json_mode=json_mode).complete("s", "u", SCHEMA, 5)
    assert out.text == '{"a": 1}'


@pytest.mark.parametrize(
    "text",
    [
        'Here it is: {"a": 1}',
        'Here it is:\n```json\n{"a": 1}\n```',
        '<think>never closed {"a": 1}',
        '{"a": "<think>x</think>"}',
    ],
)
def test_any_other_wrapping_is_left_for_the_validator_to_refuse(text: str) -> None:
    assert _openai(lambda _: _chat(text)).complete("s", "u", SCHEMA, 5).text == text
