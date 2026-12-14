import asyncio
from types import SimpleNamespace

import pytest
from langchain_core.messages import ToolMessage
from pydantic import ValidationError

from agrivibe.config import Settings
from agrivibe.core import tool_cache as tool_cache_module
from agrivibe.core.tool_cache import ToolResultCache


def request(name, arguments=None, call_id="call-1", field_id=None):
    return SimpleNamespace(
        tool_call={"name": name, "args": arguments or {}, "id": call_id},
        runtime=SimpleNamespace(context=SimpleNamespace(field_id=field_id)),
    )


def run_cached(cache, tool_request, handler):
    return asyncio.run(cache.awrap_tool_call(tool_request, handler))


def test_cache_reuses_success_and_updates_tool_call_id():
    cache = ToolResultCache(ttl_s=30)
    calls = []

    async def handler(tool_request):
        calls.append(tool_request.tool_call["id"])
        return ToolMessage(content="Rain data", tool_call_id=tool_request.tool_call["id"])

    first = run_cached(cache, request("get_weather_context"), handler)
    second = run_cached(cache, request("get_weather_context", call_id="call-2"), handler)

    assert calls == ["call-1"]
    assert first.content == second.content == "Rain data"
    assert second.tool_call_id == "call-2"


def test_cache_key_uses_field_context_and_tool_name():
    cache = ToolResultCache(ttl_s=30)
    calls = []

    async def handler(tool_request):
        calls.append(tool_request.tool_call["name"])
        return ToolMessage(
            content=tool_request.runtime.context.field_id,
            tool_call_id=tool_request.tool_call["id"],
        )

    first = run_cached(cache, request("get_weather_context", field_id="field-a"), handler)
    other_field = run_cached(cache, request("get_weather_context", field_id="field-b"), handler)
    other_tool = run_cached(cache, request("get_satellite_analysis", field_id="field-a"), handler)

    assert first.content == "field-a"
    assert other_field.content == "field-b"
    assert other_tool.content == "field-a"
    assert calls == ["get_weather_context", "get_weather_context", "get_satellite_analysis"]


def test_cache_does_not_store_tool_errors():
    cache = ToolResultCache(ttl_s=30)
    calls = []

    async def handler(tool_request):
        calls.append(tool_request.tool_call["id"])
        return ToolMessage(
            content="unavailable",
            tool_call_id=tool_request.tool_call["id"],
            status="error",
        )

    run_cached(cache, request("get_weather_context"), handler)
    run_cached(cache, request("get_weather_context", call_id="call-2"), handler)

    assert calls == ["call-1", "call-2"]


def test_expired_result_is_fetched_again(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(tool_cache_module, "monotonic", lambda: now[0])
    cache = ToolResultCache(ttl_s=5)
    calls = []

    async def handler(tool_request):
        calls.append(tool_request.tool_call["id"])
        return ToolMessage(content="fresh", tool_call_id=tool_request.tool_call["id"])

    run_cached(cache, request("search_knowledge"), handler)
    now[0] += 6
    run_cached(cache, request("search_knowledge", call_id="call-2"), handler)

    assert calls == ["call-1", "call-2"]


@pytest.mark.parametrize(
    ("field", "value"),
    [("specialist_timeout_s", 0), ("tool_cache_ttl_s", -1)],
)
def test_case2_settings_reject_invalid_values(field, value):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, openai_api_key="test-key", pinecone_api_key="test-key", **{field: value})


def test_case2_settings_accept_defaults(monkeypatch):
    monkeypatch.delenv("SPECIALIST_TIMEOUT_S", raising=False)
    monkeypatch.delenv("TOOL_CACHE_TTL_S", raising=False)
    settings = Settings(_env_file=None, openai_api_key="test-key", pinecone_api_key="test-key")

    assert settings.specialist_timeout_s == 20
    assert settings.tool_cache_ttl_s == 60
