"""A small in-memory TTL cache for successful read-only tool results."""

import copy
import json
import logging
from threading import RLock
from time import monotonic

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import ToolMessage

logger = logging.getLogger(__name__)

CACHEABLE_TOOLS = {"get_weather_context", "get_satellite_analysis", "search_knowledge"}


class ToolResultCache(AgentMiddleware):
    """Caches successful tool messages by tool name and canonical arguments."""

    def __init__(self, ttl_s: float, max_entries: int = 1024):
        super().__init__()
        self.ttl_s = ttl_s
        self.max_entries = max_entries
        self._entries: dict[str, tuple[float, ToolMessage]] = {}
        self._lock = RLock()

    def wrap_tool_call(self, request, handler):
        key = self._key(request)
        if key is None:
            return handler(request)

        cached = self._get(key)
        if cached is not None:
            logger.info("tool cache hit: %s", request.tool_call["name"])
            return self._with_call_id(cached, request.tool_call["id"])

        result = handler(request)
        self._store(key, result)
        return result

    async def awrap_tool_call(self, request, handler):
        key = self._key(request)
        if key is None:
            return await handler(request)

        cached = self._get(key)
        if cached is not None:
            logger.info("tool cache hit: %s", request.tool_call["name"])
            return self._with_call_id(cached, request.tool_call["id"])

        result = await handler(request)
        self._store(key, result)
        return result

    def _key(self, request) -> str | None:
        name = request.tool_call["name"]
        if self.ttl_s == 0 or name not in CACHEABLE_TOOLS:
            return None

        args = dict(request.tool_call.get("args") or {})
        context = getattr(getattr(request, "runtime", None), "context", None)
        field_id = getattr(context, "field_id", None)
        if name in {"get_weather_context", "get_satellite_analysis"} and field_id:
            args["field_id"] = field_id
        return json.dumps([name, args], sort_keys=True, separators=(",", ":"))

    def _get(self, key: str) -> ToolMessage | None:
        now = monotonic()
        with self._lock:
            self._remove_expired(now)
            cached = self._entries.get(key)
            return copy.deepcopy(cached[1]) if cached is not None else None

    @staticmethod
    def _with_call_id(message: ToolMessage, call_id: str) -> ToolMessage:
        return ToolMessage(
            content=copy.deepcopy(message.content),
            tool_call_id=call_id,
            name=message.name,
            status=message.status,
            artifact=copy.deepcopy(message.artifact),
        )

    def _store(self, key: str, result: object) -> None:
        if isinstance(result, ToolMessage) and result.status != "error":
            with self._lock:
                self._remove_expired(monotonic())
                if len(self._entries) >= self.max_entries:
                    oldest_key = min(self._entries, key=lambda entry: self._entries[entry][0])
                    del self._entries[oldest_key]
                self._entries[key] = (monotonic() + self.ttl_s, copy.deepcopy(result))

    def _remove_expired(self, now: float) -> None:
        expired = [key for key, (expires_at, _) in self._entries.items() if expires_at <= now]
        for key in expired:
            del self._entries[key]
